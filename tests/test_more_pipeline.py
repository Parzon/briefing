import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

from briefing.models import Item
from briefing.pipeline import build_digest
from briefing.store import Store

ROOT = Path(__file__).resolve().parent.parent
W = {"rust": 1, "networking": 1, "voice": 2}


def utc(*a):
    return datetime(*a, tzinfo=UTC)


def reply(r, n, v, summary="S", reason="R"):
    return json.dumps(
        {"scores": {"rust": r, "networking": n, "voice": v}, "summary": summary, "reason": reason}
    )


def items():
    return [
        Item(
            source="rss",
            url=f"https://s{n}.example/x",
            title=f"Item number {n} with a long title",
            published=utc(2027, 1, 5, n),
        )
        for n in range(1, 7)
    ] + [Item(source="rss", url="https://s9.example/undated", title="Undated thing with a long title")]


def test_order_caps_and_fill():
    replies = {
        "https://s1.example/x": reply(10, 10, 10),
        "https://s2.example/x": reply(0, 0, 4),
        "https://s3.example/x": reply(8, 8, 8, summary="see https://bad.example"),  # link in summary: invalid
        "https://s4.example/x": json.dumps({"scores": {"rust": 1}, "summary": "s", "reason": "r"}),
    }  # wrong topics: invalid
    out = build_digest(items(), W, replies)
    # rank() allows at most 3 scored items per source; unscored fill newest first, undated last
    assert [(e["item"].url, e["score"]) for e in out] == [
        ("https://s1.example/x", 10.0),
        ("https://s2.example/x", 2.0),
        ("https://s6.example/x", 0.0),
        ("https://s5.example/x", 0.0),
        ("https://s4.example/x", 0.0),
        ("https://s3.example/x", 0.0),
        ("https://s9.example/undated", 0.0),
    ]
    assert all(e["reason"] == "not scored" and e["summary"] == "(no summary)" for e in out[2:])
    assert len(build_digest(items(), W, replies, limit=4)) == 4


def test_topics_follow_the_weights_order_and_content():
    # a reply that scores a topic missing from the weights is invalid for these weights
    r = json.dumps({"scores": {"rust": 5, "networking": 5}, "summary": "s", "reason": "r"})
    out = build_digest(items()[:1], W, {"https://s1.example/x": r})
    assert out[0]["reason"] == "not scored"
    out = build_digest(items()[:1], {"rust": 1, "networking": 1}, {"https://s1.example/x": r})
    assert out[0]["score"] == 5.0


def test_command_line_window_is_utc_days(tmp_path):
    db = tmp_path / "x.sqlite"
    s = Store(str(db))
    s.add(
        Item(
            source="rss",
            url="https://a.example/in-first-second",
            title="First second of the day",
            published=utc(2027, 1, 5, 0, 0, 0),
        )
    )
    s.add(
        Item(
            source="rss",
            url="https://a.example/in-last-second",
            title="Last second of the day",
            published=utc(2027, 1, 5, 23, 59, 59),
        )
    )
    s.add(
        Item(
            source="rss",
            url="https://a.example/out-before",
            title="Just before the day",
            published=utc(2027, 1, 4, 23, 59, 59),
        )
    )
    s.add(
        Item(
            source="rss",
            url="https://a.example/out-after",
            title="Just after the day",
            published=utc(2027, 1, 6, 0, 0, 0),
        )
    )
    s.close()
    (tmp_path / "w.json").write_text(json.dumps(W))
    (tmp_path / "r.json").write_text("{}")
    base = [
        sys.executable,
        "-m",
        "briefing",
        "digest",
        "--db",
        str(db),
        "--weights",
        str(tmp_path / "w.json"),
        "--replies",
        str(tmp_path / "r.json"),
    ]
    r = subprocess.run(base + ["--date", "2027-01-05"], cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert r.stdout.startswith("Briefing 2027-01-05\n\n1. Last second of the day (rss, score 0.0)\n")
    assert (
        "First second of the day" in r.stdout
        and "Just before" not in r.stdout
        and "Just after" not in r.stdout
    )
    r = subprocess.run(
        base + ["--date", "2027-01-06", "--days", "3"], cwd=ROOT, capture_output=True, text=True, timeout=60
    )
    assert r.stdout.count("\n   Why: not scored\n") == 4
    r = subprocess.run(base + ["--date", "2027-02-01"], cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and r.stdout == "Briefing 2027-02-01\n\nNo items today.\n"
    r = subprocess.run(
        [sys.executable, "-m", "briefing", "nonsense"], cwd=ROOT, capture_output=True, text=True, timeout=60
    )
    assert r.returncode == 2
