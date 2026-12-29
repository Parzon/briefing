"""Answers of real, badly behaved servers. The servers run in the test, on this machine only."""

import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from world import FEED, PAPERS, World, meta

from briefing.runner import EXIT_PARTIAL
from briefing.web import BodyTooLargeError, BodyTooSlowError, http_fetchers


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 - the name is fixed by the library
        self.send_response(200)
        if self.path == "/exact":
            self.send_header("Content-Length", "1000")
        self.end_headers()
        try:
            if self.path in ("/exact", "/small"):
                self.wfile.write(b"x" * 1000)
            elif self.path == "/one-more":
                self.wfile.write(b"x" * 1001)
            elif self.path == "/endless":
                while True:
                    self.wfile.write(b"x" * 65536)
            elif self.path == "/drip":
                while not self.server.stop.wait(0.05):
                    self.wfile.write(b"x")
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass

    def log_message(self, *args):
        pass


@pytest.fixture
def server():
    http = HTTPServer(("127.0.0.1", 0), Handler)
    http.stop = threading.Event()
    thread = threading.Thread(target=http.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{http.server_port}"
    http.stop.set()
    http.shutdown()
    http.server_close()


def test_the_limit_itself_is_allowed_and_one_byte_more_is_not(server):
    text = http_fetchers(5, max_bytes=1000)["text"]
    assert len(text(f"{server}/exact")) == 1000
    assert len(text(f"{server}/small")) == 1000
    with pytest.raises(BodyTooLargeError):
        text(f"{server}/one-more")


def test_an_endless_answer_ends(server):
    with pytest.raises(BodyTooLargeError):
        http_fetchers(5, max_bytes=300_000)["text"](f"{server}/endless")


def test_a_dripping_answer_ends(server):
    # one small piece after the other never reaches the timeout of a single read
    with pytest.raises(BodyTooSlowError):
        http_fetchers(5, max_seconds=0.3)["text"](f"{server}/drip")


def test_an_oversize_source_costs_only_itself(server, tmp_path):
    world = World()
    big = f"{server}/endless"
    world.config["sources"].append({"name": "big", "type": "rss", "feeds": [big]})
    real = http_fetchers(5, max_bytes=300_000)["text"]
    invented = world.text
    world.text = lambda url: real(url) if url == big else invented(url)

    result = world.run(tmp_path)

    assert result["exit_code"] == EXIT_PARTIAL
    assert result["problems"] == [f"big: {big}: error: BodyTooLargeError"]
    assert world.fetched == [PAPERS, FEED]
    assert len(meta(tmp_path)["items"]) == 3
