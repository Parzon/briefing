"""Known votes give known numbers."""

import json
from datetime import date, timedelta

import pytest

from briefing.__main__ import main
from briefing.models import Item
from briefing.scorecard import ShownEntry, Tally, score_week, shown_in_week
from briefing.store import Store
from briefing.votes import Vote

MONDAY = date(2026, 12, 28)


def digest(outbox, day, *entries, **more):
    folder = outbox / day.isoformat()
    folder.mkdir(parents=True)
    items = [{"source": source, "url": url} for source, url in entries]
    (folder / "meta.json").write_text(json.dumps({"items": items, **more}))


def test_known_votes_give_known_numbers():
    shown = [ShownEntry("arxiv", str(number)) for number in range(4)] + [ShownEntry("hn", "h")]
    votes = {
        ("arxiv", "0"): {"up": 1, "down": 0, "paper": 0},
        ("arxiv", "1"): {"up": 0, "down": 0, "paper": 1},
        ("arxiv", "2"): {"up": 0, "down": 1, "paper": 0},
        ("arxiv", "elsewhere"): {"up": 9, "down": 0, "paper": 0},
    }
    card = score_week(MONDAY, 1, shown, votes)
    assert card.total == Tally(shown=5, wanted=2, unwanted=1)
    assert card.total.precision == pytest.approx(2 / 3)
    assert card.by_source["arxiv"] == Tally(4, 2, 1)
    assert card.by_source["hn"].precision is None


def test_as_many_for_as_against_is_no_vote():
    assert Tally().plus({"up": 1, "down": 1}) == Tally(1, 0, 0)


def test_a_week_goes_from_monday_to_sunday_and_skips_unfinished_days(tmp_path):
    digest(tmp_path, MONDAY - timedelta(days=1), ("rss", "before"))
    digest(tmp_path, MONDAY, ("rss", "first"), reading_list=[{"id": "x", "url": "mine"}])
    digest(tmp_path, MONDAY + timedelta(days=6), ("hn", "last"))
    digest(tmp_path, MONDAY + timedelta(days=7), ("rss", "after"))
    (tmp_path / (MONDAY + timedelta(days=2)).isoformat()).mkdir()
    assert shown_in_week(tmp_path, MONDAY) == (2, [ShownEntry("rss", "first"), ShownEntry("hn", "last")])


def test_the_command(tmp_path, capsys):
    store = Store(str(tmp_path / "db"))
    first = store.add(Item(source="rss", url="https://a.example/", title="A"))
    second = store.add(Item(source="hn", url="https://b.example/", title="B"))
    store.add_vote(Vote(1, 5, first, "down"))
    store.add_vote(Vote(2, 5, first, "up"))  # the owner changed their mind
    store.add_vote(Vote(3, 5, second, "down"))
    store.close()
    digest(tmp_path / "out", MONDAY, ("rss", "https://a.example/"), ("hn", "https://b.example/"))
    options = ["scorecard", "--db", str(tmp_path / "db"), "--outbox", str(tmp_path / "out")]

    assert main([*options, "--date", "2026-12-31"]) == 0
    assert capsys.readouterr().out == (
        "Week of 2026-12-28: 1 digests, 2 entries shown, 2 with a vote\n"
        "Precision: 0.50 (1 wanted, 1 not)\n"
        "hn: 0.00 (0 wanted, 1 not, 1 shown)\n"
        "rss: 1.00 (1 wanted, 0 not, 1 shown)\n"
    )
    assert main([*options, "--date", "2027-02-01"]) == 0
    assert "there are no votes yet" in capsys.readouterr().out


def test_a_missing_database_is_not_created(tmp_path, capsys):
    code = main(
        ["scorecard", "--db", str(tmp_path / "no"), "--outbox", str(tmp_path), "--date", "2026-12-31"]
    )
    assert code == 2
    assert "database not found" in capsys.readouterr().err
    assert not (tmp_path / "no").exists()
