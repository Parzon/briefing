"""Databases of earlier versions go on working, and an upgrade happens in full or not at all."""

import multiprocessing
import sqlite3

import pytest

from briefing import schema
from briefing.store import Store
from briefing.votes import Vote

FIRST_RELEASE = """
CREATE TABLE items (id INTEGER PRIMARY KEY, source TEXT NOT NULL, url TEXT NOT NULL, title TEXT NOT NULL,
  summary TEXT NOT NULL DEFAULT '', published TEXT, external_id TEXT NOT NULL DEFAULT '',
  points INTEGER NOT NULL DEFAULT 0, tags TEXT NOT NULL DEFAULT '[]', UNIQUE (source, url));
CREATE TABLE votes (update_id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, item_id INTEGER NOT NULL,
  action TEXT NOT NULL);
CREATE TABLE story_assignments (item_id INTEGER PRIMARY KEY, story_id INTEGER NOT NULL);
CREATE TABLE story_meta (key TEXT PRIMARY KEY, value INTEGER NOT NULL);
INSERT INTO items (id, source, url, title, published) VALUES
  (7, 'arxiv', 'https://arxiv.org/abs/1', 'Seven', '2026-12-28T00:00:00+00:00'),
  (9, 'rss', 'https://b.example/', 'Neun – नौ', NULL);
INSERT INTO votes VALUES (100, 1, 7, 'up');
INSERT INTO story_assignments VALUES (7, 4);
INSERT INTO story_meta VALUES ('next_story_id', 12);
"""


def old_file(path):
    connection = sqlite3.connect(path)
    connection.executescript(FIRST_RELEASE)
    connection.close()
    return path


def dump(path):
    connection = sqlite3.connect(path)
    rows = {
        table: connection.execute(f"SELECT * FROM {table} ORDER BY 1").fetchall()
        for table in ("items", "votes", "story_assignments", "story_meta")
    }
    version = connection.execute("PRAGMA user_version").fetchone()[0]
    connection.close()
    return rows, version


def test_upgrade_keeps_every_row_and_runs_once(tmp_path):
    path = old_file(tmp_path / "db")
    before, version = dump(path)
    assert version == 0
    for _ in range(2):
        store = Store(str(path))
        assert store.vote_counts(7)["up"] == 1
        assert store.next_story_id() == 12
        store.close()
        assert dump(path) == (before, len(schema.STEPS))


def test_an_upgrade_that_fails_halfway_changes_nothing(tmp_path, monkeypatch):
    path = old_file(tmp_path / "db")
    before = dump(path)

    def broken(connection):
        connection.execute("CREATE TABLE half (x)")
        raise sqlite3.OperationalError("disk full")

    monkeypatch.setattr(schema, "STEPS", (*schema.STEPS, broken))
    with pytest.raises(sqlite3.OperationalError, match="disk full"):
        Store(str(path))
    assert dump(path) == before
    tables = {row[0] for row in sqlite3.connect(path).execute("SELECT name FROM sqlite_master")}
    assert not tables & {"half", "replies", "collections"}

    monkeypatch.undo()
    Store(str(path)).close()
    assert dump(path)[0] == before[0]


def _open(path, barrier, results):
    barrier.wait()
    try:
        Store(path).close()
        results.put("ok")
    except sqlite3.Error as error:
        results.put(repr(error))


def test_two_processes_open_an_old_file_together(tmp_path):
    path = old_file(tmp_path / "db")
    context = multiprocessing.get_context("spawn")
    barrier, results = context.Barrier(2), context.Queue()
    processes = [context.Process(target=_open, args=(str(path), barrier, results)) for _ in range(2)]
    for process in processes:
        process.start()
    assert [results.get(timeout=20) for _ in processes] == ["ok", "ok"]
    for process in processes:
        process.join()
    assert dump(path)[1] == len(schema.STEPS)


def test_a_file_of_a_newer_release_is_left_alone(tmp_path):
    path = tmp_path / "db"
    Store(str(path)).close()
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA user_version = 99")
    connection.close()
    store = Store(str(path))
    assert store.count() == 0
    store.close()
    assert dump(path)[1] == 99


def test_votes_still_need_a_stored_item(tmp_path):
    store = Store(str(old_file(tmp_path / "db")))
    assert store.add_vote(Vote(101, 1, 9, "down"))
    with pytest.raises(ValueError, match="unknown item"):
        store.add_vote(Vote(102, 1, 8, "up"))
    store.close()
