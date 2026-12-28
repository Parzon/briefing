"""Fetch from each source and put the items in the store. All network access is passed in."""
import time
from urllib.parse import quote_plus

from briefing import arxiv, hn, rss

HN_SEARCH = "https://hn.algolia.com/api/v1/search_by_date"


def _add_new(store, items) -> int:
    before = store.count()
    for item in items:
        store.add(item)
    return store.count() - before


def collect_arxiv(categories, fetch_text, limiter, store, max_results: int = 50) -> int:
    """Call limiter.wait(), then fetch_text(url) with the url from briefing.arxiv.query_url,
    parse the result with briefing.arxiv.parse_feed, add every item to the store, and return
    how many rows were NEW in the store (items already present do not count)."""
    limiter.wait()
    text = fetch_text(arxiv.query_url(categories, max_results))
    return _add_new(store, arxiv.parse_feed(text))


def collect_hn(query: str, fetch_json, store, attempts: int = 3, delay: float = 1.0, sleep=time.sleep) -> int:
    """Fetch HN_SEARCH + "?tags=story&query=<query>" with the query URL-encoded by
    urllib.parse.quote_plus, by calling fetch_json(url) through briefing.hn.fetch_with_retry
    (passing attempts, delay and sleep on). Parse with briefing.hn.parse_hits, add every item
    to the store, return how many rows were new. If every attempt fails, the error is raised."""
    url = f"{HN_SEARCH}?tags=story&query={quote_plus(query)}"
    payload = hn.fetch_with_retry(
        lambda: fetch_json(url), attempts=attempts, delay=delay, sleep=sleep
    )
    return _add_new(store, hn.parse_hits(payload))


def collect_feeds(feed_urls, fetch_text, store) -> dict:
    """For each feed url, in order: fetch_text(url), parse with briefing.rss.parse(text, url),
    add every item to the store. Returns {url: number of new rows}. If fetching or parsing a
    feed raises any exception, its value is the string "error: <exception class name>" and the
    other feeds are still processed."""
    results = {}
    for url in feed_urls:
        try:
            text = fetch_text(url)
            items = rss.parse(text, url)
        except Exception as exc:
            results[url] = f"error: {type(exc).__name__}"
            continue
        results[url] = _add_new(store, items)
    return results
