"""SQLite archive of items."""
import json
import sqlite3
from datetime import datetime, timezone
from typing import Optional

from briefing.models import Item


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

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None
