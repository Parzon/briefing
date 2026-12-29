"""Hacker News through the Algolia search API: parse results, and retry flaky fetches."""

import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from briefing.models import Item
from briefing.rss import clean_text


def _published(created_at_i: Any) -> datetime | None:
    if created_at_i is None:
        return None
    return datetime.fromtimestamp(created_at_i, tz=UTC)


def _points(hit: dict[str, Any]) -> int:
    points = hit.get("points")
    return 0 if points is None else int(points)


def _url(hit: dict[str, Any], external_id: str) -> str:
    return hit.get("url") or f"https://news.ycombinator.com/item?id={external_id}"


def _hit_to_item(hit: dict[str, Any]) -> Item | None:
    title = hit.get("title")
    if not title:
        return None
    external_id = str(hit.get("objectID"))
    return Item(
        source="hn",
        url=_url(hit, external_id),
        title=title,
        summary=clean_text(text) if isinstance(text := hit.get("story_text"), str) else "",
        published=_published(hit.get("created_at_i")),
        external_id=external_id,
        points=_points(hit),
    )


def parse_hits(payload: dict[str, Any]) -> list[Item]:
    """Turn an Algolia response ({"hits": [...]}) into items, in order.

    For each hit: source "hn"; external_id is the hit's objectID as a string;
    title from "title" (hits with a missing or empty title are skipped);
    url from "url", or "https://news.ycombinator.com/item?id=<objectID>" when url is missing or empty;
    summary is the text that the person wrote with the post, "story_text", as plain text, or "" when there is none;
    points as an int (missing or None counts as 0);
    published from "created_at_i" (seconds since the epoch, UTC), or None when absent.
    A payload without "hits" gives an empty list.
    """
    items: list[Item] = []
    for hit in payload.get("hits") or []:
        item = _hit_to_item(hit)
        if item is not None:
            items.append(item)
    return items


def fetch_with_retry(
    fetch: Callable[[], dict[str, Any]],
    attempts: int = 3,
    delay: float = 1.0,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Call `fetch()` and return its result.

    If it raises TimeoutError or OSError, wait and try again, up to `attempts` calls in total.
    The waits are delay, 2*delay, 4*delay, ... (doubling). After the last failed attempt the
    last error is re-raised, with no wait after it. Any other exception is not retried.
    """
    current_delay = delay
    for attempt in range(attempts):
        try:
            return fetch()
        except (TimeoutError, OSError):
            if attempt == attempts - 1:
                raise
            sleep(current_delay)
            current_delay *= 2
    raise RuntimeError("fetch_with_retry requires at least one attempt")
