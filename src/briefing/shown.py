"""What the owner has already been shown, read back from the finished day folders of the outbox.

The outbox itself is the memory: there is no second record that could disagree with it.
"""

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from briefing.dedupe import canonical_url

MEMORY_DAYS = 60  # older digests are not read; a story that returns after two months may be news again


def digests_until(outbox: Path, day: date, days: int) -> dict[date, dict[str, Any]]:
    """The meta.json of every finished day from `days` - 1 days before `day` up to `day` itself, newest first."""
    digests = {}
    for days_back in range(days):
        earlier = day - timedelta(days=days_back)
        meta = _read_meta(outbox / earlier.isoformat())
        if isinstance(meta.get("items"), list):
            digests[earlier] = meta
    return digests


def shown_urls(outbox: Path, day: date) -> set[str]:
    """The canonical urls of every entry shown in the MEMORY_DAYS days before `day`, reading list included.

    `day` itself does not count, so writing the same day again with --force gives the same digest. A folder
    without a readable meta.json is an unfinished day: it showed nothing. Entries may be objects with a "url" or,
    in digests written before December 2026, the url alone.
    """
    urls: set[str] = set()
    for days_back in range(1, MEMORY_DAYS + 1):
        meta = _read_meta(outbox / (day - timedelta(days=days_back)).isoformat())
        for entry in _entries(meta, "items") + _entries(meta, "reading_list"):
            url = entry.get("url") if isinstance(entry, dict) else entry
            if isinstance(url, str) and url:
                urls.add(canonical_url(url))
    return urls


def shown_reading_ids(outbox: Path, day: date) -> set[str]:
    """The ids of every reading list entry shown on any other day than `day`.

    All days count, however old, because the owner's file keeps its lines for ever. Later days count too: a day that
    is written again must not take back what a newer digest has shown.
    """
    if not outbox.is_dir():
        return set()
    ids: set[str] = set()
    for folder in outbox.iterdir():
        if not _is_day(folder.name) or folder.name == day.isoformat():
            continue
        for entry in _entries(_read_meta(folder), "reading_list"):
            if isinstance(entry, dict) and isinstance(entry.get("id"), str):
                ids.add(entry["id"])
    return ids


def _is_day(name: str) -> bool:
    try:
        return date.fromisoformat(name).isoformat() == name
    except ValueError:
        return False


def _read_meta(folder: Path) -> dict[str, Any]:
    try:
        meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return meta if isinstance(meta, dict) else {}


def _entries(meta: dict[str, Any], key: str) -> list[Any]:
    entries = meta.get(key)
    return entries if isinstance(entries, list) else []
