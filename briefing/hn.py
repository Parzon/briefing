"""Hacker News through the Algolia search API: parse results, and retry flaky fetches."""
import time
from datetime import datetime, timezone

from briefing.models import Item


def parse_hits(payload: dict) -> list[Item]:
    """Turn an Algolia response ({"hits": [...]}) into items, in order.

    For each hit: source "hn"; external_id is the hit's objectID as a string;
    title from "title" (hits with a missing or empty title are skipped);
    url from "url", or "https://news.ycombinator.com/item?id=<objectID>" when url is missing or empty;
    points as an int (missing or None counts as 0);
    published from "created_at_i" (seconds since the epoch, UTC), or None when absent.
    A payload without "hits" gives an empty list.
    """
    items = []
    for hit in payload.get("hits") or []:
        title = hit.get("title")
        if not title:
            continue
        external_id = str(hit.get("objectID"))
        url = hit.get("url") or f"https://news.ycombinator.com/item?id={external_id}"
        points = hit.get("points")
        points = 0 if points is None else int(points)
        created_at_i = hit.get("created_at_i")
        published = (
            None
            if created_at_i is None
            else datetime.fromtimestamp(created_at_i, tz=timezone.utc)
        )
        items.append(
            Item(
                source="hn",
                url=url,
                title=title,
                published=published,
                external_id=external_id,
                points=points,
            )
        )
    return items


def fetch_with_retry(fetch, attempts: int = 3, delay: float = 1.0, sleep=time.sleep) -> dict:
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
