"""What the owner has already been shown, read back from the finished day folders of the outbox.

The outbox itself is the memory: there is no second record that could disagree with it.
"""

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from briefing.dedupe import canonical_url

MEMORY_DAYS = 60  # older digests are not read; a story that returns after two months may be news again


def shown_urls(outbox: Path, day: date) -> set[str]:
    """The canonical urls of every entry shown in the MEMORY_DAYS days before `day`.

    `day` itself does not count, so writing the same day again with --force gives the same digest. A folder
    without a readable meta.json is an unfinished day: it showed nothing. Entries may be objects with a "url" or,
    in digests written before December 2026, the url alone.
    """
    urls: set[str] = set()
    for days_back in range(1, MEMORY_DAYS + 1):
        folder = outbox / (day - timedelta(days=days_back)).isoformat()
        for entry in _entries(folder / "meta.json"):
            url = entry.get("url") if isinstance(entry, dict) else entry
            if isinstance(url, str) and url:
                urls.add(canonical_url(url))
    return urls


def _entries(meta_file: Path) -> list[Any]:
    try:
        meta = json.loads(meta_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    entries = meta.get("items") if isinstance(meta, dict) else None
    return entries if isinstance(entries, list) else []
