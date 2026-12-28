"""Hacker News through the Algolia search API: parse results, and retry flaky fetches."""
import time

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
    raise NotImplementedError


def fetch_with_retry(fetch, attempts: int = 3, delay: float = 1.0, sleep=time.sleep) -> dict:
    """Call `fetch()` and return its result.

    If it raises TimeoutError or OSError, wait and try again, up to `attempts` calls in total.
    The waits are delay, 2*delay, 4*delay, ... (doubling). After the last failed attempt the
    last error is re-raised, with no wait after it. Any other exception is not retried.
    """
    raise NotImplementedError
