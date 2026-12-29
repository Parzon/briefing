import datetime
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from briefing.__main__ import main
from briefing.arxiv import query_url
from briefing.runner import (
    EXIT_ALL_FAILED,
    EXIT_ALREADY_WRITTEN,
    EXIT_CONFIG,
    EXIT_OK,
    EXIT_PARTIAL,
    ConfigError,
    http_fetchers,
    http_model,
    load_config,
    run,
    validate_config,
)
from briefing.store import Store

ROOT = Path(__file__).resolve().parent.parent
DAY = datetime.date(2027, 1, 4)
UTC = datetime.UTC


def at(d, h, m=0):
    return datetime.datetime(2027, 1, d, h, m, tzinfo=UTC)


def atom(entries):
    body = "".join(
        f"<entry><id>http://arxiv.org/abs/{aid}v1</id><published>{when.strftime('%Y-%m-%dT%H:%M:%SZ')}</published>"
        f"<title>{title}</title><summary>s</summary></entry>"
        for aid, title, when in entries
    )
    return f'<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">{body}</feed>'


def rss(entries):
    body = "".join(
        f"<item><title>{t}</title><link>{u}</link><pubDate>{w.strftime('%a, %d %b %Y %H:%M:%S +0000')}</pubDate></item>"
        for t, u, w in entries
    )
    return f"<rss version='2.0'><channel>{body}</channel></rss>"


ROBO = query_url(["cs.RO"], 50)
AUDIO = query_url(["eess.AS"], 10)
HN = "https://hn.algolia.com/api/v1/search_by_date?tags=story&query=voice"
F1 = "https://labs.example/a.xml"
F2 = "http://labs.example/b.rss"

PAGES = {
    ROBO: atom(
        [
            ("2701.00001", "Legged robot learns to climb", at(4, 5)),
            ("2701.00002", "Robot hands survey", at(3, 20)),
            ("2612.09999", "Old robotics", at(1, 0)),
        ]
    ),
    AUDIO: atom(
        [
            ("2701.00011", "Speech codec for tiny devices", at(4, 9)),
            ("2701.00012", "Speech codec for tiny devices!", at(4, 4)),
        ]
    ),  # same title: a duplicate
    F1: rss([("Lab: speech robots", "https://labs.example/p/1", at(4, 15))]),
    F2: rss([("Workshop notes", "https://labs.example/p/2", at(4, 7))]),
}
PAYLOADS = {
    HN: {
        "hits": [
            {
                "objectID": "71",
                "title": "Voice cloning on a phone",
                "url": "https://voice.example/",
                "points": 300,
                "created_at_i": int(at(4, 12).timestamp()),
            },
            {
                "objectID": "72",
                "title": "Ask HN: robot vacuum advice",
                "points": 0,
                "created_at_i": int(at(4, 0).timestamp()),
            },
            {
                "objectID": "73",
                "title": "Midnight post",
                "url": "https://late.example/",
                "created_at_i": int(at(5, 0).timestamp()),
            },
        ]
    }
}


def reply(r, s, summary="Plain summary.", reason="Plain reason."):
    return json.dumps({"scores": {"robotics": r, "speech": s}, "summary": summary, "reason": reason})


REPLIES = {
    "Legged robot learns to climb": reply(9, 0),
    "Robot hands survey": reply(8, 0),
    "Speech codec for tiny devices": reply(0, 8),
    "Voice cloning on a phone": reply(0, 9),
    "Ask HN: robot vacuum advice": reply(5, 0),
    "Lab: speech robots": reply(6, 6),
    "Workshop notes": "Sure! Here you go.",
    "Midnight post": reply(10, 10),
    "Old robotics": reply(10, 10),
}

CONFIG = {
    "sources": [
        {"name": "robo", "type": "arxiv", "categories": ["cs.RO"]},
        {"name": "voice", "type": "hn", "query": "voice"},
        {"name": "audio", "type": "arxiv", "categories": ["eess.AS"], "max_results": 10},
        {"name": "labs", "type": "rss", "feeds": [F1, F2]},
    ],
    "topics": ["robotics", "speech"],
    "weights": {"robotics": 1, "speech": 1.0},
    "limits": {"items": 10, "per_source": 10},
}


class World:
    def __init__(self, broken=()):
        self.broken = dict(broken)
        self.fetched, self.titles, self.slept = [], [], []

    def _get(self, url, table):
        self.fetched.append(url)
        if url in self.broken:
            error = self.broken[url]
            if isinstance(error, list):
                if error:
                    raise error.pop(0)
            else:
                raise error
        return table[url]

    def text(self, url):
        return self._get(url, PAGES)

    def json(self, url):
        return self._get(url, PAYLOADS)

    def model(self, prompt):
        lines = prompt.splitlines()
        assert "<item>" in lines and "robotics" in prompt and "speech" in prompt
        title = re.search(r"^Title: (.*)$", prompt, re.M).group(1)
        self.titles.append(title)
        return REPLIES[title]

    def fetchers(self):
        return {"text": self.text, "json": self.json}


def cfg(tmp_path, data=None, name="c.json"):
    path = tmp_path / name
    path.write_text(json.dumps(CONFIG if data is None else data))
    return load_config(path)


def go(tmp_path, world, data=None, force=False, day=DAY):
    return run(
        cfg(tmp_path, data),
        day,
        db_path=str(tmp_path / "db.sqlite"),
        outbox=str(tmp_path / "box"),
        fetchers=world.fetchers(),
        model=world.model,
        force=force,
        sleep=world.slept.append,
        clock=lambda: 50.0,
    )


def meta(tmp_path, day="2027-01-04"):
    """meta.json with each item reduced to its url, which is what most tests compare."""
    data = json.loads((tmp_path / "box" / day / "meta.json").read_text())
    return {**data, "items": [item["url"] for item in data["items"]]}


# ---------- config ----------


def test_empty_and_non_object_configs():
    assert validate_config({}) == ["sources: missing", "topics: missing", "weights: missing"]
    assert validate_config("x") == ["config: must be an object"]
    assert validate_config(None) == ["config: must be an object"]
    assert validate_config({"sources": {}, "topics": "a", "weights": [], "limits": []}) == [
        "sources: must be a non-empty list",
        "topics: must be a non-empty list of strings",
        "weights: must be an object",
        "limits: must be an object",
    ]


def test_source_problems_in_order():
    data = {
        "sources": [
            {"type": "hn", "query": "q"},
            {"name": "", "type": "hn", "query": ""},
            {"name": 5, "type": 5, "zzz": 1},
            {
                "name": "r",
                "type": "rss",
                "feeds": ["https://ok.example/", "ftp://x", "HTTP://y", "httpx://z"],
                "query": "q",
                "categories": ["a"],
            },
            {"name": "a", "type": "arxiv", "categories": [], "max_results": True},
            {"name": "b", "type": "arxiv", "categories": ["cs.AI", ""], "max_results": 2001},
            {"name": "c", "type": "arxiv", "max_results": 0},
            {"name": "d", "type": "rss", "feeds": "https://one.example/"},
            {"name": "e", "type": "hn"},
            {"name": "r"},
            {
                "name": "f",
                "type": "arxiv",
                "categories": ["cs.AI"],
                "max_results": 2000,
                "zeta": 1,
                "name2": 2,
            },
        ],
        "topics": ["t"],
        "weights": {"t": 1},
    }
    assert validate_config(data) == [
        "sources[0].name: missing",
        "sources[1].name: must be a non-empty string",
        "sources[1].query: must be a non-empty string",
        "sources[2].name: must be a non-empty string",
        "sources[2].type: must be one of arxiv, hn, rss, hf, openalex",
        "sources[3].feeds[1]: must start with http:// or https://",
        "sources[3].feeds[2]: must start with http:// or https://",
        "sources[3].feeds[3]: must start with http:// or https://",
        "sources[3].categories: unknown key",
        "sources[3].query: unknown key",
        "sources[4].categories: must be a non-empty list of strings",
        "sources[4].max_results: must be an integer from 1 to 2000",
        "sources[5].categories: must be a non-empty list of strings",
        "sources[5].max_results: must be an integer from 1 to 2000",
        "sources[6].categories: missing",
        "sources[6].max_results: must be an integer from 1 to 2000",
        "sources[7].feeds: must be a non-empty list of strings",
        "sources[8].query: missing",
        "sources[9].name: duplicate",
        "sources[9].type: missing",
        "sources[10].name2: unknown key",
        "sources[10].zeta: unknown key",
    ]


def test_topic_and_weight_problems():
    assert validate_config(
        {
            "sources": [{"name": "h", "type": "hn", "query": "q"}],
            "topics": ["a", "b", "a", "c", "b"],
            "weights": {"z": "1", "a": 1},
        }
    ) == ["topics[2]: duplicate", "topics[4]: duplicate", "weights.z: must be a number >= 0"]
    assert validate_config(
        {
            "sources": [{"name": "h", "type": "hn", "query": "q"}],
            "topics": ["a", "b", "c"],
            "weights": {"x": 1, "c": True, "a": -0.5, "y": float("nan"), "b": 0},
        }
    ) == [
        "weights.c: must be a number >= 0",
        "weights.a: must be a number >= 0",
        "weights.y: must be a number >= 0",
        "weights.x: not a topic",
        "weights.y: not a topic",
    ]
    assert validate_config(
        {
            "sources": [{"name": "h", "type": "hn", "query": "q"}],
            "topics": ["a", "b", "c"],
            "weights": {"b": float("inf")},
        }
    ) == ["weights.b: must be a number >= 0", "weights.a: missing", "weights.c: missing"]
    assert validate_config(
        {"sources": [{"name": "h", "type": "hn", "query": "q"}], "topics": ["a", ""], "weights": {"q": 1}}
    ) == ["topics: must be a non-empty list of strings"]


def test_limit_and_top_level_problems():
    base = {"sources": [{"name": "h", "type": "hn", "query": "q"}], "topics": ["a"], "weights": {"a": 0}}
    assert validate_config({**base, "limits": {}}) == []
    assert validate_config({**base, "limits": {"items": 100, "per_source": 1, "days": 30}}) == []
    assert validate_config(
        {
            **base,
            "limits": {"window": 2, "days": 31, "items": True, "per_source": 101, "extra": 0},
            "zeta": 1,
            "alpha": 2,
        }
    ) == [
        "limits.items: must be an integer from 1 to 100",
        "limits.per_source: must be an integer from 1 to 100",
        "limits.days: must be an integer from 1 to 30",
        "limits.extra: unknown key",
        "limits.window: unknown key",
        "alpha: unknown key",
        "zeta: unknown key",
    ]
    assert validate_config({**base, "limits": {"days": 0, "items": 2.0}}) == [
        "limits.items: must be an integer from 1 to 100",
        "limits.days: must be an integer from 1 to 30",
    ]


def test_load_config_reading_and_defaults(tmp_path):
    with pytest.raises(ConfigError) as info:
        load_config(tmp_path / "missing.json")
    assert info.value.problems == ["config: cannot read file"]
    bad = tmp_path / "bad.json"
    bad.write_bytes(b'{"topics": ["\xff"]}')
    with pytest.raises(ConfigError) as info:
        load_config(bad)
    assert info.value.problems == ["config: not valid JSON"]
    nan = tmp_path / "nan.json"
    nan.write_text(
        '{"sources": [{"name": "h", "type": "hn", "query": "q"}], "topics": ["a", "b"],'
        ' "weights": {"a": NaN, "b": Infinity}}'
    )
    with pytest.raises(ValueError) as info:
        load_config(nan)
    assert isinstance(info.value, ConfigError)
    assert str(info.value) == "weights.a: must be a number >= 0; weights.b: must be a number >= 0"
    out = cfg(tmp_path, {**CONFIG, "limits": {"days": 2}})
    assert out["limits"] == {"items": 10, "per_source": 3, "days": 2}
    assert [s.get("max_results") for s in out["sources"]] == [50, None, 10, None]
    assert out["weights"] == {"robotics": 1, "speech": 1.0}


# ---------- run ----------


def test_full_run_ranks_scored_items_only(tmp_path):
    w = World()
    result = go(tmp_path, w)
    folder = tmp_path / "box" / "2027-01-04"
    assert result == {"status": "written", "exit_code": EXIT_OK, "folder": str(folder), "problems": []}
    m = meta(tmp_path)
    assert m == {
        "date": "2027-01-04",
        "subject": "Briefing 2027-01-04: 5 items",
        "items": [
            "https://labs.example/p/1",
            "https://voice.example/",
            "https://arxiv.org/abs/2701.00001",
            "https://arxiv.org/abs/2701.00011",
            "https://news.ycombinator.com/item?id=72",
        ],
        "sources": {"robo": 3, "voice": 3, "audio": 2, "labs": {F1: 1, F2: 1}},
        "problems": [],
        "scored": 5,
        "unscored": 1,
    }
    # newest first, the duplicate title once, nothing outside the day
    assert w.titles == [
        "Lab: speech robots",
        "Voice cloning on a phone",
        "Speech codec for tiny devices",
        "Workshop notes",
        "Legged robot learns to climb",
        "Ask HN: robot vacuum advice",
    ]
    text = (folder / "digest.txt").read_text()
    assert text.splitlines()[2] == "1. Lab: speech robots (rss, score 6.0)"
    assert text.splitlines()[7] == "2. Voice cloning on a phone (hn, score 5.1)"
    assert "Workshop notes" not in text and "Midnight" not in text
    assert (folder / "digest.html").read_text().count("<li>") == 5


def test_days_items_and_per_source_limits(tmp_path):
    go(tmp_path, World(), data={**CONFIG, "limits": {"days": 2, "items": 4, "per_source": 2}})
    assert meta(tmp_path)["items"] == [
        "https://labs.example/p/1",
        "https://voice.example/",
        "https://arxiv.org/abs/2701.00001",
        "https://arxiv.org/abs/2701.00011",
    ]
    go(tmp_path, World(), data={**CONFIG, "limits": {"days": 2, "items": 10, "per_source": 10}}, force=True)
    m = meta(tmp_path)
    assert m["items"][3:6] == [
        "https://arxiv.org/abs/2701.00011",
        "https://arxiv.org/abs/2701.00002",
        "https://news.ycombinator.com/item?id=72",
    ]
    assert m["scored"] == 6 and m["unscored"] == 1
    assert m["sources"] == {"robo": 0, "voice": 0, "audio": 0, "labs": {F1: 0, F2: 0}}


def test_one_rate_limiter_for_all_arxiv_sources_and_hn_retries(tmp_path):
    w = World(broken={HN: [TimeoutError(), TimeoutError(), TimeoutError()]})
    result = go(tmp_path, w)
    assert w.slept == [1.0, 2.0, 10.0]
    assert result["exit_code"] == EXIT_PARTIAL and result["problems"] == ["voice: error: TimeoutError"]
    assert w.fetched == [ROBO, HN, HN, HN, AUDIO, F1, F2]


def test_hn_recovers_after_a_retry(tmp_path):
    w = World(broken={HN: [OSError("reset")]})
    result = go(tmp_path, w)
    assert result["exit_code"] == EXIT_OK and meta(tmp_path)["sources"]["voice"] == 3
    assert w.slept == [1.0, 10.0]


def test_a_failing_feed_is_a_problem_but_not_a_down_source(tmp_path):
    w = World(broken={F2: ConnectionError("refused"), ROBO: RuntimeError("boom")})
    result = go(tmp_path, w)
    assert result["status"] == "written" and result["exit_code"] == EXIT_PARTIAL
    assert result["problems"] == ["robo: error: RuntimeError", f"labs: {F2}: error: ConnectionError"]
    m = meta(tmp_path)
    assert m["sources"] == {
        "robo": "error: RuntimeError",
        "voice": 3,
        "audio": 2,
        "labs": {F1: 1, F2: "error: ConnectionError"},
    }
    assert m["problems"] == result["problems"]
    assert "https://arxiv.org/abs/2701.00001" not in m["items"]


def test_an_rss_source_with_one_working_feed_is_not_down(tmp_path):
    only_rss = {**CONFIG, "sources": [CONFIG["sources"][3]]}
    w = World(broken={F1: OSError("down")})
    result = go(tmp_path, w, data=only_rss)
    assert result["status"] == "written" and result["exit_code"] == EXIT_PARTIAL
    assert meta(tmp_path)["sources"] == {"labs": {F1: "error: OSError", F2: 1}}
    w = World(broken={F1: OSError("down"), F2: ValueError("bad xml")})
    result = go(tmp_path, w, data=only_rss, force=True)
    assert result["status"] == "failed" and result["problems"] == [
        f"labs: {F1}: error: OSError",
        f"labs: {F2}: error: ValueError",
    ]


def test_all_down_writes_nothing_and_keeps_an_existing_folder(tmp_path):
    go(tmp_path, World())
    before = {p.name: p.read_bytes() for p in (tmp_path / "box" / "2027-01-04").iterdir()}
    w = World(
        broken={ROBO: OSError(), AUDIO: ValueError(), HN: KeyError("hits"), F1: OSError(), F2: OSError()}
    )
    result = go(tmp_path, w, force=True)
    assert result == {
        "status": "failed",
        "exit_code": EXIT_ALL_FAILED,
        "folder": None,
        "problems": [
            "robo: error: OSError",
            "voice: error: KeyError",
            "audio: error: ValueError",
            f"labs: {F1}: error: OSError",
            f"labs: {F2}: error: OSError",
        ],
    }
    assert w.titles == []
    after = {p.name: p.read_bytes() for p in (tmp_path / "box" / "2027-01-04").iterdir()}
    assert after == before
    assert sorted(p.name for p in (tmp_path / "box").iterdir()) == ["2027-01-04"]


def test_skipped_run_touches_nothing(tmp_path):
    day = tmp_path / "box" / "2027-01-04"
    day.mkdir(parents=True)
    (day / "meta.json").write_text("{}")
    (tmp_path / "box" / "2027-01-04.tmp").mkdir()
    w = World()
    result = go(tmp_path, w)
    assert result == {
        "status": "skipped",
        "exit_code": EXIT_ALREADY_WRITTEN,
        "folder": str(day),
        "problems": [],
    }
    assert w.fetched == [] and w.titles == []
    assert not (tmp_path / "db.sqlite").exists()
    assert (tmp_path / "box" / "2027-01-04.tmp").exists() and (day / "meta.json").read_text() == "{}"


def test_damaged_folder_is_replaced_and_other_days_are_untouched(tmp_path):
    box = tmp_path / "box"
    (box / "2027-01-04").mkdir(parents=True)
    (box / "2027-01-04" / "digest.txt").write_text("half")
    (box / "2027-01-04" / "stray.bin").write_text("x")
    (box / "2027-01-03").mkdir()
    (box / "2027-01-03" / "meta.json").write_text('{"date": "2027-01-03"}')
    (box / "2027-01-04.tmp").mkdir()
    (box / "2027-01-04.tmp" / "meta.json").write_text("{}")
    result = go(tmp_path, World())
    assert result["status"] == "written"
    assert sorted(p.name for p in box.iterdir()) == ["2027-01-03", "2027-01-04"]
    assert sorted(p.name for p in (box / "2027-01-04").iterdir()) == [
        "digest.html",
        "digest.txt",
        "meta.json",
    ]
    assert (box / "2027-01-04" / "digest.txt").read_text().startswith("Briefing 2027-01-04\n")
    assert (box / "2027-01-03" / "meta.json").read_text() == '{"date": "2027-01-03"}'


def test_bad_model_replies_and_errors(tmp_path):
    w = World()
    seen = []

    def model(prompt):
        title = re.search(r"^Title: (.*)$", prompt, re.M).group(1)
        seen.append(title)
        if title == "Lab: speech robots":
            return reply(10, 10, summary="See https://evil.example for more")
        if title == "Voice cloning on a phone":
            return None
        if title == "Speech codec for tiny devices":
            raise RuntimeError("model crashed")
        return w.model(prompt)

    result = run(
        cfg(tmp_path),
        DAY,
        db_path=str(tmp_path / "db.sqlite"),
        outbox=str(tmp_path / "box"),
        fetchers=w.fetchers(),
        model=model,
        sleep=w.slept.append,
        clock=lambda: 0.0,
    )
    assert result["exit_code"] == EXIT_OK
    m = meta(tmp_path)
    assert m["items"] == ["https://arxiv.org/abs/2701.00001", "https://news.ycombinator.com/item?id=72"]
    assert m["scored"] == 2 and m["unscored"] == 4 and m["subject"] == "Briefing 2027-01-04: 2 items"
    assert len(seen) == 6


def test_nothing_scored_still_writes_an_empty_digest(tmp_path):
    w = World()
    result = run(
        cfg(tmp_path),
        DAY,
        db_path=str(tmp_path / "db.sqlite"),
        outbox=str(tmp_path / "box"),
        fetchers=w.fetchers(),
        model=lambda prompt: "{}",
        sleep=w.slept.append,
        clock=lambda: 0.0,
    )
    assert result["status"] == "written"
    assert (
        tmp_path / "box" / "2027-01-04" / "digest.txt"
    ).read_text() == "Briefing 2027-01-04\n\nNo items today.\n"
    assert meta(tmp_path)["subject"] == "Briefing 2027-01-04: 0 items" and meta(tmp_path)["items"] == []


def test_items_already_in_the_database_count(tmp_path):
    from briefing.models import Item

    s = Store(str(tmp_path / "db.sqlite"))
    s.add(Item(source="rss", url="https://kept.example/x", title="Robot hands survey", published=at(4, 1)))
    s.close()
    go(tmp_path, World(), data={**CONFIG, "sources": [CONFIG["sources"][1]]})
    m = meta(tmp_path)
    assert "https://kept.example/x" in m["items"]
    assert m["sources"] == {"voice": 3}


# ---------- command line ----------


def args(tmp_path, *extra, config="c.json"):
    return [
        "run",
        "--config",
        str(tmp_path / config),
        "--db",
        str(tmp_path / "db.sqlite"),
        "--outbox",
        str(tmp_path / "box"),
        "--date",
        "2027-01-04",
        *extra,
    ]


def test_command_line_partial_run_and_force(tmp_path, capsys):
    (tmp_path / "c.json").write_text(json.dumps(CONFIG))
    w = World(broken={F1: OSError("down")})
    code = main(args(tmp_path), fetchers=w.fetchers(), model=w.model, sleep=w.slept.append, clock=lambda: 0.0)
    out = capsys.readouterr()
    assert code == EXIT_PARTIAL
    assert out.out == f"written {tmp_path / 'box' / '2027-01-04'}\n"
    assert out.err == f"labs: {F1}: error: OSError\n"
    w2 = World(broken={ROBO: OSError(), AUDIO: OSError(), HN: ValueError(), F1: OSError(), F2: OSError()})
    code = main(
        args(tmp_path, "--force"),
        fetchers=w2.fetchers(),
        model=w2.model,
        sleep=w2.slept.append,
        clock=lambda: 0.0,
    )
    out = capsys.readouterr()
    assert code == EXIT_ALL_FAILED and out.out == "failed: every source failed\n"
    assert len(out.err.splitlines()) == 5


def cli(*argv):
    return subprocess.run(
        [sys.executable, "-m", "briefing", *argv], cwd=ROOT, capture_output=True, text=True, timeout=60
    )


def test_command_line_in_a_real_process(tmp_path):
    (tmp_path / "bad.json").write_text(
        json.dumps(
            {
                "sources": [{"name": "x", "type": "rss", "feeds": ["file:///etc"]}],
                "topics": ["a"],
                "weights": {"a": 1, "b": 2},
                "extra": 1,
            }
        )
    )
    r = cli(*args(tmp_path, config="bad.json"))
    assert r.returncode == EXIT_CONFIG and r.stdout == ""
    assert r.stderr.splitlines() == [
        "config error: sources[0].feeds[0]: must start with http:// or https://",
        "config error: weights.b: not a topic",
        "config error: extra: unknown key",
    ]
    assert not (tmp_path / "db.sqlite").exists() and not (tmp_path / "box").exists()

    (tmp_path / "c.json").write_text(json.dumps(CONFIG))
    day = tmp_path / "box" / "2027-01-04"
    day.mkdir(parents=True)
    (day / "meta.json").write_text("{}")
    r = cli(*args(tmp_path))  # real fetchers, but a skipped day never uses them
    assert r.returncode == EXIT_ALREADY_WRITTEN and r.stdout == "skipped 2027-01-04: already written\n"

    r = cli("run", "--config", str(tmp_path / "c.json"), "--db", "x", "--outbox", "y", "--date", "04/01/2027")
    assert r.returncode == 2 and r.stdout == ""
    r = cli("run", "--config", str(tmp_path / "c.json"), "--db", "x", "--date", "2027-01-04")
    assert r.returncode == 2 and r.stdout == ""
    r = cli(
        "digest",
        "--db",
        str(tmp_path / "nope.sqlite"),
        "--weights",
        "w",
        "--replies",
        "r",
        "--date",
        "2027-01-04",
    )
    assert r.returncode == 2 and "nope.sqlite" in r.stderr


def test_real_network_helpers_are_lazy():
    fetchers = http_fetchers(timeout=1.0)
    assert set(fetchers) == {"text", "json"} and all(callable(f) for f in fetchers.values())
    assert callable(http_model("http://127.0.0.1:9/v1/chat/completions", timeout=1.0))
    assert callable(http_model())
