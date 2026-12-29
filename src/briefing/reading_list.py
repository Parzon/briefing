"""The reading list: things the owner sent from the phone, to be shown once, before everything the program found.

The Apple Bridge writes the file, one JSON object per line:

    {"id": "20261229-003000-0123456789ab", "added": "2026-12-29T00:30:00Z", "url": "https://a.example/x", "text": "A page"}

`url` may be null and `text` may be empty, but not both. This program only reads the file. What was shown is read back
from the outbox (briefing.shown), so there is no second record that could disagree with the digests.
"""

import json
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path

from briefing.text import clean, safe_url, shorten

MAX_TEXT = 300  # characters of a note that a digest shows


@dataclass(frozen=True)
class ReadingEntry:
    """One thing from the list, ready to show: `text` is one tidy line, `url` a link that may be followed or None."""

    id: str
    text: str
    url: str | None


@dataclass(frozen=True)
class ReadingList:
    """The whole file, in its own order. `bad_lines` counts the lines that could not be understood."""

    entries: tuple[ReadingEntry, ...] = ()
    bad_lines: int = 0


def read(path: Path) -> ReadingList:
    """Read the file. One that is not there is an empty list: nothing was sent yet. Other OSErrors are passed on."""
    try:
        content = path.read_bytes()
    except FileNotFoundError:
        return ReadingList()
    return parse(content)


def parse(content: bytes) -> ReadingList:
    """Understand each line by itself, so a damaged one costs only itself. Empty lines do not count, and of two lines
    with the same id the first stays."""
    entries: dict[str, ReadingEntry] = {}
    bad_lines = 0
    for line in content.split(b"\n"):
        if not line.strip():
            continue
        entry = _entry(line)
        if entry is None:
            bad_lines += 1
        else:
            entries.setdefault(entry.id, entry)
    return ReadingList(tuple(entries.values()), bad_lines)


def _entry(line: bytes) -> ReadingEntry | None:
    try:
        data = json.loads(line.decode("utf-8"))
    except (ValueError, RecursionError):
        return None
    if not isinstance(data, dict):
        return None
    entry_id, url, text = data.get("id"), data.get("url"), data.get("text")
    if not isinstance(entry_id, str) or not entry_id or not isinstance(text, str):
        return None
    if url is not None and not isinstance(url, str):
        return None
    link = safe_url(url) if url else None
    # An address that must not be followed, such as javascript:, is still shown, as plain text.
    shown_text = shorten(clean(text), MAX_TEXT) or link or shorten(clean(url or ""), MAX_TEXT)
    return ReadingEntry(entry_id, shown_text, link) if shown_text else None


def not_shown(reading: ReadingList, shown_ids: Collection[str]) -> list[ReadingEntry]:
    """The entries that no digest has shown, in the order in which they were sent."""
    return [entry for entry in reading.entries if entry.id not in shown_ids]
