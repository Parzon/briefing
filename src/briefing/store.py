"""SQLite archive of items, and what the program remembers from one run to the next."""

import json
import sqlite3
from collections.abc import Iterable, Mapping
from datetime import UTC, date, datetime, timedelta

from briefing import schema
from briefing.models import Collection, Item, PaperFacts, PaperPages
from briefing.votes import ACTIONS, Vote


def _encode(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(UTC)
    return dt.isoformat()


def _decode(value: str | None) -> datetime | None:
    if value is None:
        return None
    return datetime.fromisoformat(value)


def _encode_tags(tags: Iterable[str]) -> str:
    return json.dumps(list(tags))


def _decode_tags(value: str | None) -> tuple[str, ...]:
    if not value:
        return ()
    return tuple(json.loads(value))


OWNER_WITHOUT_TELEGRAM = 0  # no Telegram user has this id
FIRST_OWN_VOTE = -(2**62)
SLOT_HORIZON = 20  # how many waiting requests are believable


class Store:
    """Archive of items in SQLite.

    An item is identified by (source, url). Adding the same (source, url) again
    must not create a second row: it returns the existing row id and keeps the
    highest `points` seen. The same url under a different source is a separate row.
    """

    _COLUMNS = "id, source, url, title, summary, published, external_id, points, tags"

    def __init__(self, path: str = ":memory:"):
        # Another process may hold the file for a moment: wait for it instead of failing.
        self._conn: sqlite3.Connection = sqlite3.connect(path, timeout=30.0)
        try:
            schema.upgrade(self._conn)
        except BaseException:
            self._conn.close()
            raise

    def _stored_next_story_id(self) -> int | None:
        row = self._conn.execute("SELECT value FROM story_meta WHERE key = 'next_story_id'").fetchone()
        return row[0] if row is not None else None

    def _computed_next_story_id(self) -> int:
        return self._conn.execute("SELECT COALESCE(MAX(story_id), 0) + 1 FROM story_assignments").fetchone()[
            0
        ]

    def _to_item(self, row: tuple[int, str, str, str, str, str | None, str, int, str]) -> Item:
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

    def _to_items(
        self, rows: Iterable[tuple[int, str, str, str, str, str | None, str, int, str]]
    ) -> list[Item]:
        return [self._to_item(row) for row in rows]

    def _existing_item(self, item: Item) -> tuple[int, int] | None:
        row = self._conn.execute(
            "SELECT id, points FROM items WHERE source = ? AND url = ?",
            (item.source, item.url),
        ).fetchone()
        if row is None:
            return None
        return (row[0], row[1])

    def _update_points_if_higher(self, item: Item, existing_id: int, existing_points: int) -> None:
        if item.points > existing_points:
            self._conn.execute(
                "UPDATE items SET points = ? WHERE id = ?",
                (item.points, existing_id),
            )
            self._conn.commit()

    def _insert_item(self, item: Item) -> int:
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
        if cur.lastrowid is None:
            raise sqlite3.ProgrammingError("insert into items did not return a row id")
        return cur.lastrowid

    def _fill_missing_summary(self, item: Item, existing_id: int) -> None:
        if item.summary:
            self._conn.execute(
                "UPDATE items SET summary = ? WHERE id = ? AND summary = ''", (item.summary, existing_id)
            )
            self._conn.commit()

    def add(self, item: Item) -> int:
        """Store the item and return its row id. An item that was stored without a text gets the one it has now; a
        text that is there is never replaced."""
        existing = self._existing_item(item)
        if existing is not None:
            self._update_points_if_higher(item, existing[0], existing[1])
            self._fill_missing_summary(item, existing[0])
            return existing[0]
        return self._insert_item(item)

    def get(self, item_id: int) -> Item | None:
        """Return the item with this row id (with `id` set), or None."""
        row = self._conn.execute(f"SELECT {self._COLUMNS} FROM items WHERE id = ?", (item_id,)).fetchone()  # noqa: S608 -- _COLUMNS is a fixed class constant, not user input
        if row is None:
            return None
        return self._to_item(row)

    def find(self, source: str, url: str) -> Item | None:
        """Return the item that this source has at this url, or None."""
        existing = self._existing_item(Item(source=source, url=url, title=""))
        return self.get(existing[0]) if existing is not None else None

    def all(self) -> list[Item]:
        """All items, newest `published` first; items with no date come last; ties by row id ascending."""
        rows = self._conn.execute(
            f"SELECT {self._COLUMNS} FROM items ORDER BY (published IS NULL) ASC, published DESC, id ASC"  # noqa: S608 -- _COLUMNS is a fixed class constant, not user input
        ).fetchall()
        return self._to_items(rows)

    def since(self, when: datetime) -> list[Item]:
        """Items with `published` >= `when`, newest first. Items with no date are left out."""
        rows = self._conn.execute(
            f"SELECT {self._COLUMNS} FROM items WHERE published >= ? ORDER BY published DESC, id ASC",  # noqa: S608 -- _COLUMNS is a fixed class constant, not user input
            (_encode(when),),
        ).fetchall()
        return self._to_items(rows)

    def count(self) -> int:
        return self._conn.execute("SELECT COUNT(*) FROM items").fetchone()[0]

    def _require_known_item(self, vote: Vote) -> None:
        if self._conn.execute("SELECT 1 FROM items WHERE id = ?", (vote.item_id,)).fetchone() is None:
            raise ValueError(f"unknown item id: {vote.item_id!r}")

    def _insert_vote(self, vote: Vote) -> bool:
        try:
            self._conn.execute(
                "INSERT INTO votes (update_id, user_id, item_id, action) VALUES (?, ?, ?, ?)",
                (vote.update_id, vote.user_id, vote.item_id, vote.action),
            )
        except sqlite3.IntegrityError:
            self._conn.rollback()
            return False
        self._conn.commit()
        return True

    def add_vote(self, vote: Vote) -> bool:
        """Store the vote and return True; return False if update_id is already stored.

        Raises ValueError if vote.item_id is not a stored item (checked first).
        """
        self._require_known_item(vote)
        return self._insert_vote(vote)

    def add_own_vote(self, item_id: int, action: str) -> bool:
        """Store a vote that came without Telegram, by voice for example. False when the last such vote said the same.

        Telegram numbers its votes from 1, and the latest vote of a user is the one with the highest number. These votes
        belong to user OWNER_WITHOUT_TELEGRAM and are numbered up from a very low number, so the two never meet.
        """
        own = [vote for vote in self.votes_for(item_id) if vote.user_id == OWNER_WITHOUT_TELEGRAM]
        if own and own[-1].action == action:
            return False
        highest = self._conn.execute("SELECT MAX(update_id) FROM votes WHERE update_id < 0").fetchone()[0]
        number = FIRST_OWN_VOTE if highest is None else highest + 1
        return self.add_vote(Vote(number, OWNER_WITHOUT_TELEGRAM, item_id, action))

    def votes_for(self, item_id: int) -> list[Vote]:
        """Every stored vote on the item, ordered by update_id ascending."""
        rows = self._conn.execute(
            "SELECT update_id, user_id, item_id, action FROM votes WHERE item_id = ? ORDER BY update_id ASC",
            (item_id,),
        ).fetchall()
        return [Vote(update_id=row[0], user_id=row[1], item_id=row[2], action=row[3]) for row in rows]

    def _latest_votes_by_user(self, item_id: int) -> dict[int, Vote]:
        latest: dict[int, Vote] = {}
        for vote in self.votes_for(item_id):
            current = latest.get(vote.user_id)
            if current is None or vote.update_id > current.update_id:
                latest[vote.user_id] = vote
        return latest

    def vote_counts(self, item_id: int) -> dict[str, int]:
        """Counts per action, each user counted once by their latest vote."""
        counts = {action: 0 for action in ACTIONS}
        for vote in self._latest_votes_by_user(item_id).values():
            if vote.action in counts:
                counts[vote.action] += 1
        return counts

    def vote_totals(self) -> dict[int, dict[str, int]]:
        """{item_id: vote_counts(item_id)} for every item with at least one vote."""
        rows = self._conn.execute("SELECT DISTINCT item_id FROM votes ORDER BY item_id ASC").fetchall()
        return {row[0]: self.vote_counts(row[0]) for row in rows}

    def vote_counts_by_entry(self) -> dict[tuple[str, str], dict[str, int]]:
        """{(source, url): vote_counts(id)} for every item with at least one vote."""
        rows = self._conn.execute(
            "SELECT DISTINCT items.id, source, url FROM items JOIN votes ON votes.item_id = items.id"
        ).fetchall()
        return {(source, url): self.vote_counts(item_id) for item_id, source, url in rows}

    def story_of(self, item_id: int) -> int | None:
        """The id of the story the item belongs to, or None."""
        row = self._conn.execute(
            "SELECT story_id FROM story_assignments WHERE item_id = ?", (item_id,)
        ).fetchone()
        return row[0] if row is not None else None

    def stories(self) -> dict[int, list[int]]:
        """{story id: [member item ids, ascending]} for every non-empty story."""
        rows = self._conn.execute(
            "SELECT story_id, item_id FROM story_assignments ORDER BY story_id ASC, item_id ASC"
        ).fetchall()
        result: dict[int, list[int]] = {}
        for story_id, item_id in rows:
            result.setdefault(story_id, []).append(item_id)
        return result

    def story_items(self, story_id: int) -> list[Item]:
        """Member items, oldest `published` first, ties by id ascending."""
        rows = self._conn.execute(
            f"SELECT {self._COLUMNS} FROM items"  # noqa: S608 -- _COLUMNS is a fixed class constant, not user input
            " JOIN story_assignments ON story_assignments.item_id = items.id"
            " WHERE story_assignments.story_id = ?"
            " ORDER BY (items.published IS NULL) ASC, items.published ASC, items.id ASC",
            (story_id,),
        ).fetchall()
        return self._to_items(rows)

    def story_assignments(self) -> dict[int, int]:
        """{item id: story id} for every assigned item."""
        rows = self._conn.execute(
            "SELECT item_id, story_id FROM story_assignments ORDER BY item_id ASC"
        ).fetchall()
        return {row[0]: row[1] for row in rows}

    def next_story_id(self) -> int:
        """The next story id to use; ids are never reused."""
        stored = self._stored_next_story_id()
        return stored if stored is not None else self._computed_next_story_id()

    def _store_assignments(self, assignments: Mapping[int, int]) -> None:
        self._conn.executemany(
            "INSERT OR REPLACE INTO story_assignments (item_id, story_id) VALUES (?, ?)",
            list(assignments.items()),
        )

    def _store_next_story_id(self, next_story_id: int) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO story_meta (key, value) VALUES ('next_story_id', ?)",
            (next_story_id,),
        )

    def set_story_assignments(self, assignments: Mapping[int, int], next_story_id: int | None = None) -> None:
        """Store item->story assignments in one transaction, optionally the next id."""
        if not assignments and next_story_id is None:
            return
        try:
            if assignments:
                self._store_assignments(assignments)
            if next_story_id is not None:
                self._store_next_story_id(next_story_id)
            self._conn.commit()
        except sqlite3.Error:
            self._conn.rollback()
            raise

    def reply(self, item_id: int, prompt_hash: str, model: str | None = None) -> str | None:
        """What this model answered about this item to the prompt with this hash, or None. Without a model, the last
        answer that any of them gave."""
        row = self._conn.execute(
            "SELECT reply FROM replies WHERE item_id = ? AND prompt_hash = ? AND (? IS NULL OR model = ?)"
            " ORDER BY rowid DESC LIMIT 1",
            (item_id, prompt_hash, model, model),
        ).fetchone()
        return row[0] if row is not None else None

    def keep_reply(self, item_id: int, prompt_hash: str, model: str, reply: str) -> None:
        """Remember an answer of a model. A later answer of the same model to the same prompt replaces it."""
        self._conn.execute(
            "INSERT OR REPLACE INTO replies (item_id, prompt_hash, model, reply) VALUES (?, ?, ?, ?)",
            (item_id, prompt_hash, model, reply),
        )
        self._conn.commit()

    def collection(self, day: date, source: str) -> Collection | None:
        """What the source brought on this day, or None when it was not asked."""
        rows = self._collections("day = ? AND source = ?", (day.isoformat(), source))
        return rows[0] if rows else None

    def collections_until(self, day: date, source: str, days: int) -> list[Collection]:
        """What the source brought on `day` and the `days` days before it, oldest first. Days without a run are absent."""
        first = day - timedelta(days=days)
        return self._collections(
            "day >= ? AND day <= ? AND source = ?", (first.isoformat(), day.isoformat(), source)
        )

    def _collections(self, where: str, values: tuple[str, ...]) -> list[Collection]:
        rows = self._conn.execute(
            "SELECT day, source, outcome, new_items, is_down, is_complete FROM collections"  # noqa: S608 -- `where` is one of the two fixed texts above
            f" WHERE {where} ORDER BY day ASC",
            values,
        ).fetchall()
        return [
            Collection(
                day=date.fromisoformat(row[0]),
                source=row[1],
                outcome=json.loads(row[2]),
                new_items=row[3],
                is_down=bool(row[4]),
                is_complete=bool(row[5]),
            )
            for row in rows
        ]

    def keep_collection(self, collection: Collection) -> None:
        """Mark a source as asked on a day. Asked again, the new items of both times add up: a second look that finds
        nothing new does not make it a quiet day."""
        self._conn.execute(
            "INSERT INTO collections (day, source, outcome, new_items, is_down, is_complete)"
            " VALUES (?, ?, ?, ?, ?, ?)"
            " ON CONFLICT (day, source) DO UPDATE SET outcome = excluded.outcome,"
            " new_items = new_items + excluded.new_items,"
            " is_down = excluded.is_down, is_complete = excluded.is_complete",
            (
                collection.day.isoformat(),
                collection.source,
                json.dumps(collection.outcome),
                collection.new_items,
                int(collection.is_down),
                int(collection.is_complete),
            ),
        )
        self._conn.commit()

    def keep_paper(self, facts: PaperFacts) -> None:
        """Store what is known about a paper now, in place of what was known before."""
        self._conn.execute(
            "INSERT OR REPLACE INTO papers"
            " (arxiv_id, listed_on, votes, code_url, code_stars, page_url, media_url) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                facts.arxiv_id,
                facts.listed_on.isoformat(),
                facts.votes,
                facts.code_url,
                facts.code_stars,
                facts.page_url,
                facts.media_url,
            ),
        )
        self._conn.commit()

    def papers(self) -> dict[str, PaperFacts]:
        """Everything known about papers, by arXiv id."""
        rows = self._conn.execute(
            "SELECT arxiv_id, listed_on, votes, code_url, code_stars, page_url, media_url FROM papers"
        ).fetchall()
        return {row[0]: PaperFacts(row[0], date.fromisoformat(row[1]), *row[2:]) for row in rows}

    def keep_pages(self, pages: PaperPages) -> None:
        """Store what stands on the pages of a paper, in place of what was read before."""
        self._conn.execute(
            "INSERT OR REPLACE INTO paper_pages (arxiv_id, read_on, licence_url, code_licence, readme)"
            " VALUES (?, ?, ?, ?, ?)",
            (pages.arxiv_id, pages.read_on.isoformat(), pages.licence_url, pages.code_licence, pages.readme),
        )
        self._conn.commit()

    def pages(self, arxiv_id: str) -> PaperPages | None:
        """What was read last on the pages of a paper, or None."""
        row = self._conn.execute(
            "SELECT read_on, licence_url, code_licence, readme FROM paper_pages WHERE arxiv_id = ?",
            (arxiv_id,),
        ).fetchone()
        return PaperPages(arxiv_id, date.fromisoformat(row[0]), *row[1:]) if row is not None else None

    def take_slot(self, service: str, now: float, interval_seconds: float) -> float:
        """Give out the next free moment for a request to `service`, at least `interval_seconds` after the last one,
        and return it: `now` or later. The caller waits until then.

        Taken inside a write transaction, so two processes never get the same slot. A last slot further ahead than
        SLOT_HORIZON intervals was written by a clock that was wrong, and is ignored.
        """
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            row = self._conn.execute(
                "SELECT taken_at FROM request_slots WHERE service = ?", (service,)
            ).fetchone()
            slot = now
            if row is not None and row[0] - now <= SLOT_HORIZON * interval_seconds:
                slot = max(now, row[0] + interval_seconds)
            self._conn.execute(
                "INSERT OR REPLACE INTO request_slots (service, taken_at) VALUES (?, ?)", (service, slot)
            )
        except BaseException:
            self._conn.rollback()
            raise
        self._conn.commit()
        return slot

    def close(self) -> None:
        # sqlite3 close is idempotent, so a second close needs no guard.
        self._conn.close()
