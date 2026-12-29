"""The shape of the database, as numbered steps that each run once.

`PRAGMA user_version` holds the number of steps a file has been through. Files written before December 2026 say 0 and
may lack the newer tables, so step 1 creates only what is missing. Later steps only add tables: an older release can
still open an upgraded file, which is what makes going back safe.
"""

import sqlite3
from collections.abc import Callable


def _december_2026(connection: sqlite3.Connection) -> None:
    connection.execute(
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
    if "tags" not in {row[1] for row in connection.execute("PRAGMA table_info(items)")}:
        connection.execute("ALTER TABLE items ADD COLUMN tags TEXT NOT NULL DEFAULT '[]'")
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS votes (
            update_id INTEGER PRIMARY KEY,
            user_id INTEGER NOT NULL,
            item_id INTEGER NOT NULL,
            action TEXT NOT NULL
        )
        """
    )
    connection.execute(
        "CREATE TABLE IF NOT EXISTS story_assignments (item_id INTEGER PRIMARY KEY, story_id INTEGER NOT NULL)"
    )
    connection.execute("CREATE TABLE IF NOT EXISTS story_meta (key TEXT PRIMARY KEY, value INTEGER NOT NULL)")
    connection.execute(
        "INSERT OR IGNORE INTO story_meta (key, value)"
        " SELECT 'next_story_id', COALESCE(MAX(story_id), 0) + 1 FROM story_assignments"
    )


def _once_per_day(connection: sqlite3.Connection) -> None:
    # What a model answered about an entry. The hash is of the whole prompt, so other topics, another wording of the
    # question, a changed summary or another model make another row, never a wrong hit.
    connection.execute(
        """
        CREATE TABLE replies (
            item_id INTEGER NOT NULL,
            prompt_hash TEXT NOT NULL,
            model TEXT NOT NULL,
            reply TEXT NOT NULL,
            PRIMARY KEY (item_id, prompt_hash, model)
        )
        """
    )
    # What one source brought on one day. `outcome` is JSON; `is_complete` is 0 when some part of it failed.
    connection.execute(
        """
        CREATE TABLE collections (
            day TEXT NOT NULL,
            source TEXT NOT NULL,
            outcome TEXT NOT NULL,
            new_items INTEGER NOT NULL,
            is_down INTEGER NOT NULL,
            is_complete INTEGER NOT NULL,
            PRIMARY KEY (day, source)
        )
        """
    )
    # When the last request slot of a limited service was given out, in seconds since 1970.
    connection.execute("CREATE TABLE request_slots (service TEXT PRIMARY KEY, taken_at REAL NOT NULL)")


def _papers(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE TABLE papers (
            arxiv_id TEXT PRIMARY KEY,
            listed_on TEXT NOT NULL,
            votes INTEGER NOT NULL,
            code_url TEXT NOT NULL,
            code_stars INTEGER NOT NULL,
            page_url TEXT NOT NULL,
            media_url TEXT NOT NULL
        )
        """
    )
    # What stands on the pages of a paper and of its code, read once a week at most.
    connection.execute(
        """
        CREATE TABLE paper_pages (
            arxiv_id TEXT PRIMARY KEY,
            read_on TEXT NOT NULL,
            licence_url TEXT NOT NULL,
            code_licence TEXT NOT NULL,
            readme TEXT NOT NULL
        )
        """
    )


STEPS: tuple[Callable[[sqlite3.Connection], None], ...] = (_december_2026, _once_per_day, _papers)


def upgrade(connection: sqlite3.Connection) -> None:
    """Bring the file to the current shape. All missing steps happen in one transaction, or none of them.

    A file from a newer release has more steps than this one knows, and is left as it is.
    """
    if _version(connection) >= len(STEPS):
        return
    connection.execute("BEGIN IMMEDIATE")  # two processes may open an old file at the same moment
    try:
        for number, step in enumerate(STEPS, start=1):
            if number > _version(connection):
                step(connection)
                connection.execute(f"PRAGMA user_version = {number}")
    except BaseException:
        connection.rollback()
        raise
    connection.commit()


def _version(connection: sqlite3.Connection) -> int:
    return int(connection.execute("PRAGMA user_version").fetchone()[0])
