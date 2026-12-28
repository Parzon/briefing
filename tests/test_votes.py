import shutil
import sqlite3
from pathlib import Path

import pytest

from briefing.models import Item
from briefing.store import Store
from briefing.votes import Vote, VoteError, parse_update, process_updates

FIX = Path(__file__).parent / "fixtures"
ME = 111


def press(update_id, data, user=ME, **extra):
    query = {"id": f"q{update_id}", "from": {"id": user, "is_bot": False, "first_name": "Asha"}, "data": data}
    query.update(extra)
    return {"update_id": update_id, "callback_query": query}


def store_with_items(n=3):
    s = Store()
    for k in range(1, n + 1):
        s.add(Item(source="rss", url=f"https://lab.example/{k}", title=f"Post {k}"))
    return s


def reason(update, allowed=(ME,)):
    with pytest.raises(VoteError) as info:
        parse_update(update, set(allowed))
    return info.value.reason


def test_a_button_press_becomes_a_vote():
    assert parse_update(press(900001, "br:42:up"), {ME}) == Vote(
        update_id=900001, user_id=ME, item_id=42, action="up"
    )
    assert parse_update(press(900002, "br:7:paper"), {ME}).action == "paper"


def test_other_kinds_of_update_are_not_votes():
    assert parse_update({"update_id": 5, "message": {"text": "hello"}}, {ME}) is None


def test_foreign_and_malformed_updates_are_rejected():
    assert reason(press(1, "br:42:up", user=999)) == "foreign_user"
    assert reason(press(1, "poll:42:up")) == "foreign_data"
    assert reason({"callback_query": {}}) == "malformed"
    assert reason({"update_id": 1, "callback_query": {"from": {"id": ME}}}) == "malformed"


def test_bad_callback_data():
    assert reason(press(1, "br:42")) == "bad_data"
    assert reason(press(1, "br:42:up:now")) == "bad_data"
    assert reason(press(1, "br:abc:up")) == "bad_item"
    assert reason(press(1, "br:42:like")) == "bad_action"


def test_add_vote_is_idempotent_by_update_id():
    s = store_with_items()
    assert s.add_vote(Vote(10, ME, 1, "up")) is True
    assert s.add_vote(Vote(10, ME, 1, "up")) is False
    assert s.votes_for(1) == [Vote(10, ME, 1, "up")]


def test_latest_vote_counts_but_history_is_kept():
    s = store_with_items()
    s.add_vote(Vote(10, ME, 1, "up"))
    s.add_vote(Vote(11, 222, 1, "up"))
    s.add_vote(Vote(12, ME, 1, "down"))
    assert s.vote_counts(1) == {"up": 1, "down": 1, "paper": 0}
    assert [v.update_id for v in s.votes_for(1)] == [10, 11, 12]
    assert s.vote_counts(2) == {"up": 0, "down": 0, "paper": 0}
    assert s.vote_totals() == {1: {"up": 1, "down": 1, "paper": 0}}


def test_vote_on_unknown_item_is_refused():
    s = store_with_items()
    with pytest.raises(ValueError):
        s.add_vote(Vote(10, ME, 99, "up"))
    assert s.votes_for(99) == []


def test_process_updates_reports_every_outcome():
    s = store_with_items()
    updates = [
        press(100, "br:1:up"),
        press(101, "br:2:paper"),
        press(100, "br:1:up"),  # delivered twice
        {"update_id": 102, "message": {"text": "hi"}},
        press(103, "br:1:up", user=999),
        press(104, "br:77:down"),  # no such item
    ]
    assert process_updates(s, updates, {ME}) == {
        "stored": 2,
        "duplicate": 1,
        "ignored": 1,
        "rejected": {"foreign_user": 1, "unknown_item": 1},
        "next_offset": 105,
    }
    assert s.vote_totals() == {1: {"up": 1, "down": 0, "paper": 0}, 2: {"up": 0, "down": 0, "paper": 1}}


def test_votes_survive_reopening(tmp_path):
    p = str(tmp_path / "b.sqlite")
    s = Store(p)
    s.add(Item(source="rss", url="https://lab.example/1", title="Post 1"))
    s.add_vote(Vote(10, ME, 1, "paper"))
    s.close()
    again = Store(p)
    assert again.votes_for(1) == [Vote(10, ME, 1, "paper")]
    assert again.vote_counts(1)["paper"] == 1


def test_database_from_before_votes_is_upgraded(tmp_path):
    db = tmp_path / "old.sqlite"
    shutil.copy(FIX / "old_schema.sqlite", db)
    s = Store(str(db))
    assert sorted(x.title for x in s.all()) == ["Old paper", "Old post"]
    assert s.add_vote(Vote(5, ME, 1, "up")) is True
    s.close()
    again = Store(str(db))
    assert again.count() == 2 and again.vote_counts(1)["up"] == 1
    again.close()
    conn = sqlite3.connect(str(db))
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    conn.close()
    assert "items" in tables and "votes" in tables
