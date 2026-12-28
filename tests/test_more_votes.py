import sqlite3

import pytest

from briefing.models import Item
from briefing.store import Store
from briefing.votes import Vote, VoteError, parse_update, process_updates

U = 7_123_456_789  # Telegram ids can be larger than 32 bits
FRIEND = 4242


def press(update_id, data, user=U, is_bot=False):
    sender = {"id": user, "first_name": "Ravi"}
    if is_bot is not None:
        sender["is_bot"] = is_bot
    return {
        "update_id": update_id,
        "callback_query": {
            "id": "cb",
            "chat_instance": "-55",
            "from": sender,
            "data": data,
            "message": {"message_id": 3, "chat": {"id": user, "type": "private"}},
        },
    }


def reason(update, allowed=(U, FRIEND)):
    with pytest.raises(VoteError) as info:
        parse_update(update, set(allowed))
    assert isinstance(info.value, ValueError)
    return info.value.reason


def items_store(n=5, path=":memory:"):
    s = Store(path)
    for k in range(1, n + 1):
        s.add(Item(source="hn", url=f"https://news.example/{k}", title=f"Story {k}", points=k))
    return s


def test_valid_presses_and_large_ids():
    assert parse_update(press(0, "br:3:down"), {U}) == Vote(0, U, 3, "down")
    assert parse_update(press(77, "br:123456789012:paper"), [U]) == Vote(77, U, 123456789012, "paper")
    assert parse_update(press(78, "br:9:up", is_bot=None), (U,)) == Vote(78, U, 9, "up")


def test_update_id_must_be_a_non_negative_int():
    assert reason(press(True, "br:1:up")) == "malformed"
    assert reason(press(-1, "br:1:up")) == "malformed"
    assert reason(press(5.0, "br:1:up")) == "malformed"
    assert reason(press("5", "br:1:up")) == "malformed"
    assert reason(["update_id", 5]) == "malformed"
    assert reason(None) == "malformed"


def test_missing_update_id_is_malformed_even_for_non_votes():
    assert reason({"message": {"text": "hi"}}) == "malformed"
    assert parse_update({"update_id": 0, "edited_message": {"text": "hi"}}, {U}) is None


def test_structure_of_the_callback_query():
    assert reason({"update_id": 1, "callback_query": "br:1:up"}) == "malformed"
    assert (
        reason({"update_id": 1, "callback_query": {"from": {"id": True}, "data": "br:1:up"}}) == "malformed"
    )
    assert (
        reason({"update_id": 1, "callback_query": {"from": {"id": "4242"}, "data": "br:1:up"}}) == "malformed"
    )
    assert reason({"update_id": 1, "callback_query": {"from": [U], "data": "br:1:up"}}) == "malformed"
    assert reason({"update_id": 1, "callback_query": {"from": {"id": U}}}) == "malformed"
    assert reason({"update_id": 1, "callback_query": {"from": {"id": U}, "data": 5}}) == "malformed"


def test_bots_and_strangers_are_foreign():
    assert reason(press(1, "br:1:up", is_bot=True)) == "foreign_user"
    assert reason(press(1, "br:1:up", user=FRIEND), allowed=()) == "foreign_user"
    assert parse_update(press(1, "br:1:up", user=FRIEND), {U, FRIEND}).user_id == FRIEND


def test_checks_run_in_the_stated_order():
    # malformed beats foreign, foreign user beats bad data, length beats prefix, prefix beats shape
    assert reason({"update_id": 1, "callback_query": {"from": {"id": 999}, "data": None}}) == "malformed"
    assert reason(press(1, "br:x:y:z", user=999)) == "foreign_user"
    assert reason(press(1, "zz:" + "a" * 70)) == "bad_data"
    assert reason(press(1, "zz:1:up:extra")) == "foreign_data"
    assert reason(press(1, "br:0:sideways")) == "bad_item"


def test_length_limit_is_in_utf8_bytes():
    assert reason(press(1, "br:1:" + "é" * 30)) == "bad_data"  # 35 characters, 65 bytes
    assert reason(press(1, "br:1:" + "x" * 59)) == "bad_action"  # exactly 64 bytes passes the length check


def test_prefix_is_exact_and_case_sensitive():
    assert reason(press(1, "BR:1:up")) == "foreign_data"
    assert reason(press(1, "br1:up")) == "foreign_data"
    assert reason(press(1, " br:1:up")) == "foreign_data"
    assert reason(press(1, "")) == "foreign_data"


def test_item_id_rules():
    for bad in ("0", "007", "+5", " 5", "5 ", "", "٤٢", "²", "1_000", "1e3", "-3", "1234567890123"):
        assert reason(press(1, f"br:{bad}:up")) == "bad_item", bad
    assert parse_update(press(1, "br:100:up"), {U}).item_id == 100


def test_action_rules():
    for bad in ("", "Up", "UP", "up ", "like", "papers"):
        assert reason(press(1, f"br:4:{bad}")) == "bad_action", bad


def test_duplicate_update_id_keeps_the_first_version():
    s = items_store()
    assert s.add_vote(Vote(50, U, 2, "up")) is True
    assert s.add_vote(Vote(50, FRIEND, 3, "down")) is False
    assert s.votes_for(2) == [Vote(50, U, 2, "up")]
    assert s.votes_for(3) == []
    assert s.vote_totals() == {2: {"up": 1, "down": 0, "paper": 0}}


def test_unknown_item_is_checked_before_duplicates():
    s = items_store(2)
    s.add_vote(Vote(50, U, 2, "up"))
    with pytest.raises(ValueError):
        s.add_vote(Vote(50, U, 6, "up"))
    with pytest.raises(ValueError):
        s.add_vote(Vote(51, U, 0, "up"))
    assert s.vote_totals() == {2: {"up": 1, "down": 0, "paper": 0}}


def test_latest_means_highest_update_id_not_storage_order():
    s = items_store()
    s.add_vote(Vote(20, U, 1, "down"))
    s.add_vote(Vote(15, U, 1, "up"))  # arrived late, but it is older
    s.add_vote(Vote(18, U, 1, "paper"))
    assert s.vote_counts(1) == {"up": 0, "down": 1, "paper": 0}
    assert [v.update_id for v in s.votes_for(1)] == [15, 18, 20]
    assert [v.action for v in s.votes_for(1)] == ["up", "paper", "down"]


def test_counts_are_per_user_and_per_item():
    s = items_store()
    s.add_vote(Vote(1, U, 1, "up"))
    s.add_vote(Vote(2, U, 2, "up"))
    s.add_vote(Vote(3, FRIEND, 1, "paper"))
    s.add_vote(Vote(4, U, 1, "paper"))  # U changes the vote on item 1 only
    s.add_vote(Vote(5, 31, 4, "down"))
    s.add_vote(Vote(6, 32, 4, "down"))
    s.add_vote(Vote(7, 33, 4, "up"))
    assert s.vote_counts(1) == {"up": 0, "down": 0, "paper": 2}
    assert s.vote_counts(2) == {"up": 1, "down": 0, "paper": 0}
    assert s.vote_totals() == {
        1: {"up": 0, "down": 0, "paper": 2},
        2: {"up": 1, "down": 0, "paper": 0},
        4: {"up": 1, "down": 2, "paper": 0},
    }
    assert len(s.votes_for(1)) == 3
    assert s.votes_for(2)[0].user_id == U


def test_process_updates_offset_counts_every_valid_update_id():
    s = items_store()
    updates = [
        press(500, "br:1:up"),
        {"update_id": 509, "callback_query": {"from": {"id": U}}},  # malformed, but its id is valid
        press(503, "nope:1:up"),
        press(True, "br:2:up"),  # no valid id
        "garbage",
        press(-4, "br:2:up"),
        press(501, "br:1:down"),
        press(500, "br:1:up"),
        press(502, "br:1:up", is_bot=True),
        press(504, "br:3:up"),
    ]
    assert process_updates(s, updates, {U}) == {
        "stored": 3,
        "duplicate": 1,
        "ignored": 0,
        "rejected": {"malformed": 4, "foreign_data": 1, "foreign_user": 1},
        "next_offset": 510,
    }
    assert s.vote_counts(1) == {"up": 0, "down": 1, "paper": 0}
    assert s.vote_counts(3) == {"up": 1, "down": 0, "paper": 0}


def test_process_updates_with_nothing_valid():
    s = items_store()
    assert process_updates(s, [], {U}) == {
        "stored": 0,
        "duplicate": 0,
        "ignored": 0,
        "rejected": {},
        "next_offset": None,
    }
    assert process_updates(s, [press(-1, "br:1:up"), {"no": "id"}], {U}) == {
        "stored": 0,
        "duplicate": 0,
        "ignored": 0,
        "rejected": {"malformed": 2},
        "next_offset": None,
    }


def test_process_updates_unknown_items_and_non_votes():
    s = items_store(2)
    updates = [
        {"update_id": 9, "message": {"text": "/start"}},
        press(10, "br:3:up"),
        press(11, "br:2:paper"),
        press(10, "br:2:paper"),
    ]
    out = process_updates(s, updates, {U})
    assert out == {
        "stored": 2,
        "duplicate": 0,
        "ignored": 1,
        "rejected": {"unknown_item": 1},
        "next_offset": 12,
    }
    assert s.votes_for(2) == [Vote(10, U, 2, "paper"), Vote(11, U, 2, "paper")]
    assert s.vote_counts(2) == {"up": 0, "down": 0, "paper": 1}


CURRENT_SCHEMA = """
CREATE TABLE items (
    id INTEGER PRIMARY KEY,
    source TEXT NOT NULL,
    url TEXT NOT NULL,
    title TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    published TEXT,
    external_id TEXT NOT NULL DEFAULT '',
    points INTEGER NOT NULL DEFAULT 0,
    tags TEXT NOT NULL DEFAULT '[]',
    UNIQUE (source, url)
)"""


def make_db(path, with_tags):
    conn = sqlite3.connect(str(path))
    schema = (
        CURRENT_SCHEMA if with_tags else CURRENT_SCHEMA.replace("    tags TEXT NOT NULL DEFAULT '[]',\n", "")
    )
    conn.execute(schema)
    cols = "id, source, url, title, summary, published, external_id, points" + (", tags" if with_tags else "")
    rows = [
        (
            5,
            "arxiv",
            "https://arxiv.org/abs/2612.00005",
            "Five",
            "s5",
            "2026-12-20T10:00:00+00:00",
            "2612.00005",
            3,
        ),
        (9, "rss", "https://blog.example/nine", "Nine", "", None, "", 0),
    ]
    for row in rows:
        values = row + (('["cs.CL"]' if row[0] == 5 else "[]",) if with_tags else ())
        conn.execute(f"INSERT INTO items ({cols}) VALUES ({', '.join('?' * len(values))})", values)
    conn.commit()
    conn.close()


@pytest.mark.parametrize("with_tags", [True, False])
def test_upgrade_keeps_rows_ids_and_fields(tmp_path, with_tags):
    db = tmp_path / "existing.sqlite"
    make_db(db, with_tags)
    s = Store(str(db))
    five, nine = s.get(5), s.get(9)
    assert (five.title, five.summary, five.points, five.external_id) == ("Five", "s5", 3, "2612.00005")
    assert five.tags == (("cs.CL",) if with_tags else ())
    assert nine.title == "Nine" and nine.published is None
    assert s.add_vote(Vote(1, U, 9, "down")) is True
    with pytest.raises(ValueError):
        s.add_vote(Vote(2, U, 6, "down"))
    new_id = s.add(Item(source="hn", url="https://news.example/new", title="New"))
    assert new_id > 9
    s.add_vote(Vote(3, U, new_id, "up"))
    s.close()
    again = Store(str(db))
    assert again.count() == 3
    assert again.vote_totals() == {
        9: {"up": 0, "down": 1, "paper": 0},
        new_id: {"up": 1, "down": 0, "paper": 0},
    }
    again.close()
    third = Store(str(db))
    assert third.votes_for(9) == [Vote(1, U, 9, "down")]
    assert third.add_vote(Vote(1, U, 9, "down")) is False


def test_store_behaviour_is_unchanged():
    s = items_store(3)
    assert s.count() == 3
    assert s.add(Item(source="hn", url="https://news.example/2", title="Story 2", points=10)) == 2
    assert s.get(2).points == 10
    assert s.vote_totals() == {}
