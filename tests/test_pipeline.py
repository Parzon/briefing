import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

from briefing.models import Item
from briefing.pipeline import build_digest
from briefing.store import Store

ROOT = Path(__file__).resolve().parent.parent
WEIGHTS = {"small models": 2, "tutoring": 1}


def utc(*a):
    return datetime(*a, tzinfo=UTC)


def reply(a, b, summary, reason):
    return json.dumps({"scores": {"small models": a, "tutoring": b}, "summary": summary, "reason": reason})


ITEMS = [
    Item(
        source="rss",
        url="https://lab.example/post",
        title="Lab note: wake words",
        published=utc(2026, 12, 28, 9),
    ),
    Item(
        source="rss", url="https://lab.example/bad", title="Broken reply item", published=utc(2026, 12, 28, 8)
    ),
    Item(
        source="hn",
        url="https://example.com/tutor",
        title="Show HN: A tiny tutor model",
        published=utc(2026, 12, 28, 7),
        points=250,
    ),
    Item(
        source="hn",
        url="https://arxiv.org/pdf/2612.01234v2",
        title="Small models paper on HN",
        published=utc(2026, 12, 28, 6),
        points=100,
    ),
    Item(
        source="arxiv",
        url="https://arxiv.org/abs/2612.01234",
        title="Small Models, Strict Rules",
        published=utc(2026, 12, 28, 5),
        external_id="2612.01234",
    ),
]
REPLIES = {
    "https://example.com/tutor": reply(
        6, 9, "A hobby project that distils a tutor.", "Tutoring and small models."
    ),
    "https://arxiv.org/pdf/2612.01234v2": reply(
        9, 3, "A study of tool calling in small models.", "Direct match for small models."
    ),
    "https://lab.example/bad": "I think this one is great! Score: 10/10",
}
EXPECTED_TEXT = """Briefing 2026-12-28

1. Show HN: A tiny tutor model (hn, score 7.5)
   A hobby project that distils a tutor.
   Why: Tutoring and small models.
   https://example.com/tutor

2. Small models paper on HN (hn, score 7.2)
   A study of tool calling in small models.
   Why: Direct match for small models.
   https://arxiv.org/pdf/2612.01234v2

3. Lab note: wake words (rss, score 0.0)
   (no summary)
   Why: not scored
   https://lab.example/post

4. Broken reply item (rss, score 0.0)
   (no summary)
   Why: not scored
   https://lab.example/bad
"""


def fresh():
    return [Item(**vars(i)) for i in ITEMS]


def test_scored_items_first_then_unscored_newest_first():
    out = build_digest(fresh(), WEIGHTS, REPLIES)
    assert [e["item"].url for e in out] == [
        "https://example.com/tutor",
        "https://arxiv.org/pdf/2612.01234v2",
        "https://lab.example/post",
        "https://lab.example/bad",
    ]
    assert [e["score"] for e in out] == [7.5, 7.2, 0.0, 0.0]
    assert set(out[0]) == {"item", "summary", "reason", "score"}
    assert (out[2]["summary"], out[2]["reason"]) == ("(no summary)", "not scored")
    assert out[1]["summary"] == "A study of tool calling in small models."


def test_duplicates_are_removed_before_scoring():
    out = build_digest(fresh(), WEIGHTS, REPLIES)
    assert "https://arxiv.org/abs/2612.01234" not in [e["item"].url for e in out]


def test_limit_counts_scored_and_unscored_together():
    assert [e["item"].url for e in build_digest(fresh(), WEIGHTS, REPLIES, limit=3)] == [
        "https://example.com/tutor",
        "https://arxiv.org/pdf/2612.01234v2",
        "https://lab.example/post",
    ]
    assert len(build_digest(fresh(), WEIGHTS, REPLIES, limit=1)) == 1


def test_no_items():
    assert build_digest([], WEIGHTS, {}) == []


def make_files(tmp_path):
    db = tmp_path / "b.sqlite"
    s = Store(str(db))
    for it in fresh():
        s.add(it)
    s.add(
        Item(
            source="arxiv",
            url="https://arxiv.org/abs/2612.00001",
            title="Yesterday's paper",
            published=utc(2026, 12, 27, 12),
        )
    )
    s.add(
        Item(
            source="rss",
            url="https://lab.example/tomorrow",
            title="Tomorrow's post",
            published=utc(2026, 12, 29, 0),
        )
    )
    s.add(Item(source="rss", url="https://lab.example/undated", title="Undated post"))
    s.close()
    (tmp_path / "w.json").write_text(json.dumps(WEIGHTS))
    (tmp_path / "r.json").write_text(json.dumps(REPLIES))
    return db


def cli(tmp_path, *extra, db=None):
    args = [
        sys.executable,
        "-m",
        "briefing",
        "digest",
        "--db",
        str(db or tmp_path / "b.sqlite"),
        "--weights",
        str(tmp_path / "w.json"),
        "--replies",
        str(tmp_path / "r.json"),
        "--date",
        "2026-12-28",
        *extra,
    ]
    return subprocess.run(args, cwd=ROOT, capture_output=True, text=True, timeout=60)


def test_command_line_prints_the_text_digest(tmp_path):
    make_files(tmp_path)
    r = cli(tmp_path)
    assert r.returncode == 0, r.stderr
    assert r.stdout == EXPECTED_TEXT


def test_command_line_days_and_limit(tmp_path):
    make_files(tmp_path)
    r = cli(tmp_path, "--days", "2")
    assert r.returncode == 0, r.stderr
    assert (
        "Yesterday's paper" in r.stdout
        and "Tomorrow's post" not in r.stdout
        and "Undated post" not in r.stdout
    )
    r = cli(tmp_path, "--limit", "2")
    assert r.stdout.count("\n   Why: ") == 2


def test_command_line_html(tmp_path):
    make_files(tmp_path)
    r = cli(tmp_path, "--format", "html")
    assert r.returncode == 0, r.stderr
    assert "<h1>Briefing 2026-12-28</h1>" in r.stdout and r.stdout.count("<li>") == 4


def test_command_line_errors(tmp_path):
    make_files(tmp_path)
    r = cli(tmp_path, db=tmp_path / "missing.sqlite")
    assert r.returncode == 2 and "missing.sqlite" in r.stderr
    assert not (tmp_path / "missing.sqlite").exists()
    r = subprocess.run(
        [sys.executable, "-m", "briefing"], cwd=ROOT, capture_output=True, text=True, timeout=60
    )
    assert r.returncode == 2 and r.stdout == ""
