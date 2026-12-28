"""SQLite archive of items."""
import json
import sqlite3
from datetime import datetime, timezone
from typing import Optional

from briefing.models import Item
from briefing.votes import ACTIONS, Vote


def _encode(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc)
    return dt.isoformat()


def _decode(value: Optional[str]) -> Optional[datetime]:
    if value is None:
        return None
    return datetime.fromisoformat(value)


def _encode_tags(tags) -> str:
    return json.dumps(list(tags))


def _decode_tags(value: Optional[str]) -> tuple:
    if not value:
        return ()
    return tuple(json.loads(value))


class Store:
    """Archive of items in SQLite.

    An item is identified by (source, url). Adding the same (source, url) again
    must not create a second row: it returns the existing row id and keeps the
    highest `points` seen. The same url under a different source is a separate row.
    """

    _COLUMNS = "id, source, url, title, summary, published, external_id, points, tags"

    def __init__(self, path: str = ":memory:"):
        self._conn = sqlite3.connect(path)
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS items (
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
            )
            """
        )
        columns = {row[1] for row in self._conn.execute("PRAGMA table_info(items)")}
        if "tags" not in columns:
            self._conn.execute(
                "ALTER TABLE items ADD COLUMN tags TEXT NOT NULL DEFAULT '[]'"
            )
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS votes (
                update_id INTEGER PRIMARY KEY,
                user_id INTEGER NOT NULL,
                item_id INTEGER NOT NULL,
                action TEXT NOT NULL
            )
            """
        )
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS story_assignments (
                item_id INTEGER PRIMARY KEY,
                story_id INTEGER NOT NULL
            )
            """
        )
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS story_meta (
                key TEXT PRIMARY KEY,
                value INTEGER NOT NULL
            )
            """
        )
        if (
            self._conn.execute(
                "SELECT value FROM story_meta WHERE key = 'next_story_id'"
            ).fetchone()
            is None
        ):
            max_id = self._conn.execute(
                "SELECT COALESCE(MAX(story_id), 0) FROM story_assignments"
            ).fetchone()[0]
            self._conn.execute(
                "INSERT INTO story_meta (key, value) VALUES ('next_story_id', ?)",
                (max_id + 1,),
            )
        self._conn.commit()

    def _to_item(self, row) -> Item:
        return Item(
            id=row[0],
            source=row[1],
            url=row[2],
            title=row[3],
            summary=row[4],
            published=_decode(row[5]),
            external_id=row[6],
            points=row[7],
            tags=_decode_tags(row[8]),
        )

    def add(self, item: Item) -> int:
        """Store the item and return its row id."""
        existing = self._conn.execute(
            "SELECT id, points FROM items WHERE source = ? AND url = ?",
            (item.source, item.url),
        ).fetchone()
        if existing is not None:
            if item.points > existing[1]:
                self._conn.execute(
                    "UPDATE items SET points = ? WHERE id = ?",
                    (item.points, existing[0]),
                )
                self._conn.commit()
            return existing[0]
        cur = self._conn.execute(
            "INSERT INTO items (source, url, title, summary, published, external_id, points, tags)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                item.source,
                item.url,
                item.title,
                item.summary,
                _encode(item.published),
                item.external_id,
                item.points,
                _encode_tags(item.tags),
            ),
        )
        self._conn.commit()
        return cur.lastrowid

    def get(self, item_id: int) -> Optional[Item]:
        """Return the item with this row id (with `id` set), or None."""
        row = self._conn.execute(
            f"SELECT {self._COLUMNS} FROM items WHERE id = ?", (item_id,)
        ).fetchone()
        if row is None:
            return None
        return self._to_item(row)

    def all(self) -> list[Item]:
        """All items, newest `published` first; items with no date come last; ties by row id ascending."""
        rows = self._conn.execute(
            f"SELECT {self._COLUMNS} FROM items"
            " ORDER BY (published IS NULL) ASC, published DESC, id ASC"
        ).fetchall()
        return [self._to_item(row) for row in rows]

    def since(self, when: datetime) -> list[Item]:
        """Items with `published` >= `when`, newest first. Items with no date are left out."""
        rows = self._conn.execute(
            f"SELECT {self._COLUMNS} FROM items WHERE published >= ?"
            " ORDER BY published DESC, id ASC",
            (_encode(when),),
        ).fetchall()
        return [self._to_item(row) for row in rows]

    def count(self) -> int:
        return self._conn.execute("SELECT COUNT(*) FROM items").fetchone()[0]

    def add_vote(self, vote: Vote) -> bool:
        """Store the vote and return True; return False if update_id is already stored.

        Raises ValueError if vote.item_id is not a stored item (checked first).
        """
        if self._conn.execute(
            "SELECT 1 FROM items WHERE id = ?", (vote.item_id,)
        ).fetchone() is None:
            raise ValueError(f"unknown item id: {vote.item_id!r}")
        try:
            self._conn.execute(
                "INSERT INTO votes (update_id, user_id, item_id, action)"
                " VALUES (?, ?, ?, ?)",
                (vote.update_id, vote.user_id, vote.item_id, vote.action),
            )
        except sqlite3.IntegrityError:
            self._conn.rollback()
            return False
        self._conn.commit()
        return True

    def votes_for(self, item_id: int) -> list[Vote]:
        """Every stored vote on the item, ordered by update_id ascending."""
        rows = self._conn.execute(
            "SELECT update_id, user_id, item_id, action FROM votes"
            " WHERE item_id = ? ORDER BY update_id ASC",
            (item_id,),
        ).fetchall()
        return [
            Vote(update_id=row[0], user_id=row[1], item_id=row[2], action=row[3])
            for row in rows
        ]

    def vote_counts(self, item_id: int) -> dict:
        """Counts per action, each user counted once by their latest vote."""
        counts = {action: 0 for action in ACTIONS}
        latest: dict[int, Vote] = {}
        for vote in self.votes_for(item_id):
            current = latest.get(vote.user_id)
            if current is None or vote.update_id > current.update_id:
                latest[vote.user_id] = vote
        for vote in latest.values():
            if vote.action in counts:
                counts[vote.action] += 1
        return counts

    def vote_totals(self) -> dict:
        """{item_id: vote_counts(item_id)} for every item with at least one vote."""
        rows = self._conn.execute(
            "SELECT DISTINCT item_id FROM votes ORDER BY item_id ASC"
        ).fetchall()
        return {row[0]: self.vote_counts(row[0]) for row in rows}

    def story_of(self, item_id: int) -> Optional[int]:
        """The id of the story the item belongs to, or None."""
        row = self._conn.execute(
            "SELECT story_id FROM story_assignments WHERE item_id = ?", (item_id,)
        ).fetchone()
        return row[0] if row is not None else None

    def stories(self) -> dict:
        """{story id: [member item ids, ascending]} for every non-empty story."""
        rows = self._conn.execute(
            "SELECT story_id, item_id FROM story_assignments"
            " ORDER BY story_id ASC, item_id ASC"
        ).fetchall()
        result: dict[int, list[int]] = {}
        for story_id, item_id in rows:
            result.setdefault(story_id, []).append(item_id)
        return result

    def story_items(self, story_id: int) -> list[Item]:
        """Member items, oldest `published` first, ties by id ascending."""
        rows = self._conn.execute(
            f"SELECT {self._COLUMNS} FROM items"
            " JOIN story_assignments ON story_assignments.item_id = items.id"
            " WHERE story_assignments.story_id = ?"
            " ORDER BY (items.published IS NULL) ASC, items.published ASC, items.id ASC",
            (story_id,),
        ).fetchall()
        return [self._to_item(row) for row in rows]

    def story_assignments(self) -> dict:
        """{item id: story id} for every assigned item."""
        rows = self._conn.execute(
            "SELECT item_id, story_id FROM story_assignments ORDER BY item_id ASC"
        ).fetchall()
        return {row[0]: row[1] for row in rows}

    def next_story_id(self) -> int:
        """The next story id to use; ids are never reused."""
        row = self._conn.execute(
            "SELECT value FROM story_meta WHERE key = 'next_story_id'"
        ).fetchone()
        if row is not None:
            return row[0]
        return self._conn.execute(
            "SELECT COALESCE(MAX(story_id), 0) + 1 FROM story_assignments"
        ).fetchone()[0]

    def set_story_assignments(self, assignments, next_story_id=None) -> None:
        """Store item->story assignments in one transaction, optionally the next id."""
        if not assignments and next_story_id is None:
            return
        try:
            if assignments:
                self._conn.executemany(
                    "INSERT OR REPLACE INTO story_assignments (item_id, story_id)"
                    " VALUES (?, ?)",
                    list(assignments.items()),
                )
            if next_story_id is not None:
                self._conn.execute(
                    "INSERT OR REPLACE INTO story_meta (key, value)"
                    " VALUES ('next_story_id', ?)",
                    (next_story_id,),
                )
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None
