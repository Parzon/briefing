"""Answers of real, badly behaved servers. The servers run in the test, on this machine only."""

import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.error import HTTPError, URLError

import pytest
from world import FEED, PAPERS, World, meta

from briefing.ratelimit import SlowDownError
from briefing.runner import EXIT_PARTIAL
from briefing.web import RETRY_SECONDS, BodyTooLargeError, BodyTooSlowError, ModelServer, http_fetchers


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 - the name is fixed by the library
        if self.path == "/busy":
            self.send_response(429)
            self.send_header("Retry-After", "45")
            self.end_headers()
            return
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


class ModelHandler(BaseHTTPRequestHandler):
    """Answers with the codes in `server.codes`, one after the other, then with 200."""

    def do_POST(self):  # noqa: N802 - the name is fixed by the library
        self.rfile.read(int(self.headers["Content-Length"]))
        code = self.server.codes.pop(0) if self.server.codes else 200
        body = b'{"choices": [{"message": {"content": "hello"}}]}'
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802 - the name is fixed by the library
        self.send_response(200 if self.path == "/v1/models" else 404)
        self.end_headers()
        self.wfile.write(b'{"data": [{"id": "tiny"}]}')

    def log_message(self, *args):
        pass


@pytest.fixture
def model_server():
    http = HTTPServer(("127.0.0.1", 0), ModelHandler)
    http.codes = []
    threading.Thread(target=http.serve_forever, daemon=True).start()
    yield http
    http.shutdown()
    http.server_close()


def test_a_model_that_is_away_for_a_while_is_waited_for(model_server):
    model_server.codes = [503, 503]
    slept = []
    model = ModelServer(f"http://127.0.0.1:{model_server.server_port}/", timeout=5, sleep=slept.append).answer
    assert model("x") == "hello"
    assert slept == [RETRY_SECONDS] * 2


def test_the_patience_is_for_all_questions_together(model_server):
    model_server.codes = [503] * 50
    slept = []
    url = f"http://127.0.0.1:{model_server.server_port}/"
    model = ModelServer(url, timeout=5, patience_seconds=3 * RETRY_SECONDS, sleep=slept.append).answer
    for _ in range(4):
        with pytest.raises(HTTPError):
            model("x")
    assert len(slept) == 3


def test_a_model_that_is_not_there_ends_the_wait(model_server):
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    url = f"http://127.0.0.1:{port}/"
    model = ModelServer(url, patience_seconds=RETRY_SECONDS, sleep=lambda seconds: None).answer
    with pytest.raises(URLError):
        model("x")


def test_an_error_of_the_model_itself_is_not_repeated(model_server):
    model_server.codes = [500]
    with pytest.raises(HTTPError):
        ModelServer(f"http://127.0.0.1:{model_server.server_port}/", timeout=5, sleep=pytest.fail).answer("x")


def test_the_server_is_asked_for_the_name_of_its_model(model_server):
    server = ModelServer(f"http://127.0.0.1:{model_server.server_port}/v1/chat/completions")
    assert server.name() == "tiny"


def test_a_server_that_asks_for_a_pause(server):
    text = http_fetchers(5)["text"]
    with pytest.raises(SlowDownError) as caught:
        text(f"{server}/busy")
    assert caught.value.retry_after_seconds == 45.0
