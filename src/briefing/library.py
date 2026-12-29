"""The digests of the last days, read from the outbox for somebody who asks about them."""

import json
from dataclasses import dataclass, replace
from datetime import date, timedelta
from pathlib import Path

from briefing.ear import spoken_name
from briefing.edition import GISTS, SCRIPT
from briefing.shown import MEMORY_DAYS, digests_until
from briefing.text import clean
from briefing.wishes import Wish

DAYS = 7  # how far back questions reach
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


@dataclass(frozen=True)
class Entry:
    """One entry of a digest, with its place in that digest."""

    day: date
    place: int
    source: str
    url: str
    title: str
    summary: str
    reason: str
    score: float
    gist: str = ""  # a few words that can be spoken after its name, "" when there are none

    @property
    def spoken_title(self) -> str:
        return spoken_name(clean(self.title))


@dataclass(frozen=True)
class Digests:
    """The finished days that questions can be about, newest first, and the number of entries of the owner's list."""

    entries: dict[date, list[Entry]]
    reading: dict[date, list[str]]
    scripts: dict[date, str]

    def all(self) -> list[Entry]:
        return [entry for entries in self.entries.values() for entry in entries]


def load(outbox: Path, today: date) -> Digests:
    """Read the digests of the last DAYS days, or the last one before them when there are none: old news is better than
    no answer. Entries that are damaged are left out."""
    metas = digests_until(outbox, today, DAYS) or dict(
        list(digests_until(outbox, today, MEMORY_DAYS).items())[:1]
    )
    entries = {}
    for day, meta in metas.items():
        gists = _gists(outbox / day.isoformat() / GISTS)
        entries[day] = [
            replace(entry, gist=gists.get(entry.url, ""))
            for place, item in enumerate(meta["items"], start=1)
            if (entry := _entry(day, place, item)) is not None
        ]
    reading = {
        day: [
            clean(entry["text"])
            for entry in meta.get("reading_list") or []
            if isinstance(entry, dict) and isinstance(entry.get("text"), str)
        ]
        for day, meta in metas.items()
    }
    scripts = {day: _script(outbox / day.isoformat() / SCRIPT) for day in metas}
    return Digests(entries, reading, scripts)


def _script(path: Path) -> str:
    """The spoken edition of a day, "" when there is none."""
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def _gists(path: Path) -> dict[str, str]:
    """The few words on each entry by its url; {} when the file is missing or damaged, since the names do without."""
    try:
        gists = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(gists, dict):
        return {}
    return {url: clean(words) for url, words in gists.items() if isinstance(words, str)}


def _entry(day: date, place: int, item: object) -> Entry | None:
    if not isinstance(item, dict):
        return None
    texts = [item.get(key) for key in ("source", "url", "title", "summary", "reason")]
    score = item.get("score")
    if not all(isinstance(text, str) for text in texts) or not isinstance(score, (int, float)):
        return None
    source, url, title, summary, reason = (str(text) for text in texts)
    return Entry(day, place, source, url, title, summary, reason, score)


def wanted_day(wish: Wish, today: date) -> date:
    """The day that was named, today without a name. A weekday is the last one of that name."""
    if wish.day == "yesterday":
        return today - timedelta(days=1)
    if wish.day:
        return today - timedelta(days=(today.weekday() - WEEKDAYS.index(wish.day)) % 7)
    return today


def newest_day(digests: Digests, limit: date) -> date:
    """The newest day with a digest up to `limit`, or the newest of all when there is none so early."""
    return next((day for day in digests.entries if day <= limit), next(iter(digests.entries)))


def day_name(day: date, today: date) -> str:
    if day == today:
        return "today"
    if day == today - timedelta(days=1):
        return "yesterday"
    return f"{day:%A}" if today - day < timedelta(days=7) else f"{day.day} {day:%B}"
