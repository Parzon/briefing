"""Fetch from each source and put the items in the store. All network access is passed in."""

import time
from collections.abc import Callable
from typing import Any
from urllib.parse import quote_plus

from briefing import arxiv, hn, rss
from briefing.models import Item
from briefing.ratelimit import RateLimiter
from briefing.store import Store

HN_SEARCH = "https://hn.algolia.com/api/v1/search_by_date"


def _add_new(store: Store, items: list[Item]) -> int:
    before = store.count()
    for item in items:
        store.add(item)
    return store.count() - before


def collect_arxiv(
    categories: list[str],
    fetch_text: Callable[[str], str],
    limiter: RateLimiter,
    store: Store,
    max_results: int = 50,
) -> int:
    """Call limiter.wait(), then fetch_text(url) with the url from briefing.arxiv.query_url,
    parse the result with briefing.arxiv.parse_feed, add every item to the store, and return
    how many rows were NEW in the store (items already present do not count)."""
    limiter.wait()
    text = fetch_text(arxiv.query_url(categories, max_results))
    return _add_new(store, arxiv.parse_feed(text))


def _hn_search_url(query: str) -> str:
    return f"{HN_SEARCH}?tags=story&query={quote_plus(query)}"


def _fetch_hn_payload(
    fetch_json: Callable[[str], dict[str, Any]],
    url: str,
    attempts: int,
    delay: float,
    sleep: Callable[[float], None],
) -> dict[str, Any]:
    return hn.fetch_with_retry(lambda: fetch_json(url), attempts=attempts, delay=delay, sleep=sleep)


def collect_hn(
    query: str,
    fetch_json: Callable[[str], dict[str, Any]],
    store: Store,
    attempts: int = 3,
    delay: float = 1.0,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Fetch HN_SEARCH + "?tags=story&query=<query>" with the query URL-encoded by
    urllib.parse.quote_plus, by calling fetch_json(url) through briefing.hn.fetch_with_retry
    (passing attempts, delay and sleep on). Parse with briefing.hn.parse_hits, add every item
    to the store, return how many rows were new. If every attempt fails, the error is raised."""
    payload = _fetch_hn_payload(fetch_json, _hn_search_url(query), attempts, delay, sleep)
    return _add_new(store, hn.parse_hits(payload))


def _collect_one_feed(
    url: str,
    fetch_text: Callable[[str], str],
    store: Store,
) -> int | str:
    try:
        text = fetch_text(url)
        items = rss.parse(text, url)
    except Exception as exc:  # noqa: BLE001 - one bad feed must not stop the other feeds
        return f"error: {type(exc).__name__}"
    return _add_new(store, items)


def collect_feeds(
    feed_urls: list[str],
    fetch_text: Callable[[str], str],
    store: Store,
) -> dict[str, int | str]:
    """For each feed url, in order: fetch_text(url), parse with briefing.rss.parse(text, url),
    add every item to the store. Returns {url: number of new rows}. If fetching or parsing a
    feed raises any exception, its value is the string "error: <exception class name>" and the
    other feeds are still processed."""
    results: dict[str, int | str] = {}
    for url in feed_urls:
        results[url] = _collect_one_feed(url, fetch_text, store)
    return results
