import datetime
import json
import re

import pytest

from briefing.__main__ import main
from briefing.runner import ConfigError, load_config, run, validate_config

DAY = datetime.date(2026, 12, 28)
ARXIV_URL = (
    "http://export.arxiv.org/api/query?search_query=cat:cs.CL"
    "&sortBy=submittedDate&sortOrder=descending&max_results=25"
)
HN_URL = "https://hn.algolia.com/api/v1/search_by_date?tags=story&query=small+models"
FEED = "https://lab.example/feed.xml"

ARXIV_XML = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry><id>http://arxiv.org/abs/2612.11111v1</id><published>2026-12-28T03:00:00Z</published>
    <title>Tiny Tutors</title><summary>A paper.</summary></entry>
  <entry><id>http://arxiv.org/abs/2612.22222v1</id><published>2026-12-26T03:00:00Z</published>
    <title>Older Paper</title><summary>Two days ago.</summary></entry>
</feed>"""
HN_JSON = {
    "hits": [
        {
            "objectID": "1",
            "title": "Show HN: small model tutor",
            "url": "https://tutor.example/",
            "points": 120,
            "created_at_i": 1798444800,
        },  # 2026-12-28 08:00 UTC
        {
            "objectID": "2",
            "title": "Tiny Tutors on HN",
            "url": "https://arxiv.org/abs/2612.11111",
            "points": 50,
            "created_at_i": 1798423200,
        },  # 02:00, the same paper as the arXiv entry
    ]
}
RSS = """<rss version="2.0"><channel>
<item><title>Lab note</title><link>https://lab.example/note</link><pubDate>Mon, 28 Dec 2026 10:00:00 +0000</pubDate></item>
</channel></rss>"""

CONFIG = {
    "sources": [
        {"name": "papers", "type": "arxiv", "categories": ["cs.CL"], "max_results": 25},
        {"name": "hn", "type": "hn", "query": "small models"},
        {"name": "blogs", "type": "rss", "feeds": [FEED]},
    ],
    "topics": ["small models", "tutoring"],
    "weights": {"small models": 2, "tutoring": 1},
}


def answer(a, b, summary="A summary.", reason="A reason."):
    return json.dumps({"scores": {"small models": a, "tutoring": b}, "summary": summary, "reason": reason})


REPLIES = {"Tiny Tutors": answer(9, 9), "Show HN: small model tutor": answer(6, 9), "Lab note": "no idea"}


class World:
    def __init__(self, pages=None, payloads=None):
        self.pages = dict({ARXIV_URL: ARXIV_XML, FEED: RSS}, **(pages or {}))
        self.payloads = dict({HN_URL: HN_JSON}, **(payloads or {}))
        self.fetched, self.prompts, self.slept = [], [], []

    def text(self, url):
        self.fetched.append(url)
        page = self.pages[url]
        if isinstance(page, Exception):
            raise page
        return page

    def json(self, url):
        self.fetched.append(url)
        payload = self.payloads[url]
        if isinstance(payload, Exception):
            raise payload
        return payload

    def model(self, prompt):
        self.prompts.append(prompt)
        title = re.search(r"^Title: (.*)$", prompt, re.M).group(1)
        return REPLIES[title]

    def go(self, tmp_path, config=None, force=False):
        cfg = load_config(write_config(tmp_path, config or CONFIG))
        return run(
            cfg,
            DAY,
            db_path=tmp_path / "b.sqlite",
            outbox=tmp_path / "outbox",
            fetchers={"text": self.text, "json": self.json},
            model=self.model,
            force=force,
            sleep=self.slept.append,
            clock=lambda: 0.0,
        )


def write_config(tmp_path, data):
    path = tmp_path / "config.json"
    path.write_text(json.dumps(data) if not isinstance(data, str) else data)
    return path


def test_load_config_fills_in_defaults(tmp_path):
    cfg = load_config(
        write_config(
            tmp_path, {**CONFIG, "sources": [{"name": "a", "type": "arxiv", "categories": ["cs.LG"]}]}
        )
    )
    assert cfg["limits"] == {"items": 10, "per_source": 3, "days": 1}
    assert cfg["sources"][0]["max_results"] == 50
    assert cfg["topics"] == CONFIG["topics"] and cfg["weights"] == CONFIG["weights"]


def test_validate_config_lists_every_problem_in_order():
    bad = {
        "sources": [{"name": "a", "type": "hn"}, {"name": "a", "type": "web", "url": "x"}, "x"],
        "topics": ["small models"],
        "weights": {"small models": -1, "cooking": 1},
        "limits": {"items": 0},
        "colour": "blue",
    }
    assert validate_config(bad) == [
        "sources[0].query: missing",
        "sources[1].name: duplicate",
        "sources[1].type: must be one of arxiv, hn, rss, hf, openalex",
        "sources[2]: must be an object",
        "weights.small models: must be a number >= 0",
        "weights.cooking: not a topic",
        "limits.items: must be an integer from 1 to 100",
        "colour: unknown key",
    ]
    assert validate_config(CONFIG) == []
    assert validate_config([CONFIG]) == ["config: must be an object"]


def test_load_config_errors(tmp_path):
    with pytest.raises(ConfigError) as info:
        load_config(write_config(tmp_path, "{not json"))
    assert info.value.problems == ["config: not valid JSON"]
    with pytest.raises(ConfigError) as info:
        load_config(write_config(tmp_path, {"sources": [], "topics": ["a"], "weights": {"a": 1}}))
    assert str(info.value) == "sources: must be a non-empty list"


def test_a_full_run_writes_the_day_folder(tmp_path):
    w = World()
    result = w.go(tmp_path)
    folder = tmp_path / "outbox" / "2026-12-28"
    assert result == {"status": "written", "exit_code": 0, "folder": str(folder), "problems": []}
    assert sorted(p.name for p in folder.iterdir()) == ["digest.html", "digest.txt", "meta.json"]
    meta = json.loads((folder / "meta.json").read_text())
    first = meta["items"][0]
    assert sorted(first) == ["reason", "score", "source", "summary", "title", "url"]
    assert (first["title"], first["source"], first["score"]) == (
        "Tiny Tutors",
        "arxiv",
        9.1,
    )  # 9.0 plus a little for its popularity
    assert {**meta, "items": [item["url"] for item in meta["items"]]} == {
        "date": "2026-12-28",
        "subject": "Briefing 2026-12-28: 2 items",
        "items": ["https://arxiv.org/abs/2612.11111", "https://tutor.example/"],
        "sources": {"papers": 2, "hn": 2, "blogs": {FEED: 1}},
        "problems": [],
        "scored": 2,
        "unscored": 1,
    }
    text = (folder / "digest.txt").read_text()
    assert text.startswith("Briefing 2026-12-28\n\n1. Tiny Tutors (arxiv, score 9.1)\n")  # 9.0 + HN points 50
    assert "Lab note" not in text and "Older Paper" not in text
    assert '<a href="https://tutor.example/">' in (folder / "digest.html").read_text()
    assert len(w.prompts) == 3  # the duplicate HN post is not sent to the model


def test_a_second_run_for_the_same_day_does_nothing(tmp_path):
    World().go(tmp_path)
    w = World()
    result = w.go(tmp_path)
    assert result["status"] == "skipped" and result["exit_code"] == 4
    assert w.fetched == [] and w.prompts == []
    forced = World().go(tmp_path, force=True)
    assert forced["status"] == "written" and forced["exit_code"] == 0


def test_one_failing_source_does_not_stop_the_others(tmp_path):
    w = World(payloads={HN_URL: ValueError("bad json")})
    result = w.go(tmp_path)
    assert result["status"] == "written" and result["exit_code"] == 3
    assert result["problems"] == ["hn: error: ValueError"]
    meta = json.loads((tmp_path / "outbox" / "2026-12-28" / "meta.json").read_text())
    assert meta["sources"] == {"papers": 2, "hn": "error: ValueError", "blogs": {FEED: 1}}
    assert [item["url"] for item in meta["items"]] == ["https://arxiv.org/abs/2612.11111"]


def test_when_every_source_is_down_nothing_is_written(tmp_path):
    w = World(pages={ARXIV_URL: OSError("down"), FEED: OSError("down")}, payloads={HN_URL: KeyError("x")})
    result = w.go(tmp_path)
    assert result["status"] == "failed" and result["exit_code"] == 1 and result["folder"] is None
    assert result["problems"] == [
        "papers: error: OSError",
        "hn: error: KeyError",
        f"blogs: {FEED}: error: OSError",
    ]
    assert not (tmp_path / "outbox" / "2026-12-28").exists()


def test_model_errors_leave_items_unscored(tmp_path):
    w = World()
    plain = w.model

    def flaky(prompt):
        if "Tiny Tutors" in prompt:
            raise TimeoutError("model is slow")
        return plain(prompt)

    w.model = flaky
    w.go(tmp_path)
    meta = json.loads((tmp_path / "outbox" / "2026-12-28" / "meta.json").read_text())
    assert (
        [item["url"] for item in meta["items"]] == ["https://tutor.example/"]
        and meta["scored"] == 1
        and meta["unscored"] == 2
    )


def test_a_folder_left_by_a_crashed_run_is_cleaned_up(tmp_path):
    tmp = tmp_path / "outbox" / "2026-12-28.tmp"
    tmp.mkdir(parents=True)
    (tmp / "junk.txt").write_text("half written")
    World().go(tmp_path)
    assert not tmp.exists()
    assert sorted(p.name for p in (tmp_path / "outbox").iterdir()) == ["2026-12-28"]


def test_command_line_run(tmp_path, capsys):
    path = write_config(tmp_path, CONFIG)
    w = World()
    args = [
        "run",
        "--config",
        str(path),
        "--db",
        str(tmp_path / "b.sqlite"),
        "--outbox",
        str(tmp_path / "out"),
        "--date",
        "2026-12-28",
    ]
    code = main(
        args,
        fetchers={"text": w.text, "json": w.json},
        model=w.model,
        sleep=w.slept.append,
        clock=lambda: 0.0,
    )
    assert code == 0
    assert capsys.readouterr().out == f"written {tmp_path / 'out' / '2026-12-28'}\n"
    code = main(args, fetchers={"text": w.text, "json": w.json}, model=w.model)
    assert code == 4 and capsys.readouterr().out == "skipped 2026-12-28: already written\n"


def test_command_line_config_error(tmp_path, capsys):
    path = write_config(
        tmp_path, {"sources": [{"name": "x", "type": "hn"}], "topics": ["a"], "weights": {"a": 1}}
    )
    code = main(
        [
            "run",
            "--config",
            str(path),
            "--db",
            str(tmp_path / "b.sqlite"),
            "--outbox",
            str(tmp_path / "out"),
            "--date",
            "2026-12-28",
        ],
        fetchers={},
        model=lambda p: "",
    )
    out = capsys.readouterr()
    assert code == 2 and out.out == ""
    assert out.err == "config error: sources[0].query: missing\n"
    assert not (tmp_path / "b.sqlite").exists() and not (tmp_path / "out").exists()


def test_an_entry_of_an_earlier_digest_is_not_shown_or_scored_again(tmp_path):
    earlier = tmp_path / "outbox" / "2026-12-27"
    earlier.mkdir(parents=True)
    (earlier / "meta.json").write_text('{"items": [{"url": "https://tutor.example/"}]}')
    world = World()
    world.go(tmp_path)
    meta = json.loads((tmp_path / "outbox" / "2026-12-28" / "meta.json").read_text())
    assert [item["url"] for item in meta["items"]] == ["https://arxiv.org/abs/2612.11111"]
    assert len(world.prompts) == 2
