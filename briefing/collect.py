"""Fetch from each source and put the items in the store. All network access is passed in."""
import time

HN_SEARCH = "https://hn.algolia.com/api/v1/search_by_date"


def collect_arxiv(categories, fetch_text, limiter, store, max_results: int = 50) -> int:
    """Call limiter.wait(), then fetch_text(url) with the url from briefing.arxiv.query_url,
    parse the result with briefing.arxiv.parse_feed, add every item to the store, and return
    how many rows were NEW in the store (items already present do not count)."""
    raise NotImplementedError


def collect_hn(query: str, fetch_json, store, attempts: int = 3, delay: float = 1.0, sleep=time.sleep) -> int:
    """Fetch HN_SEARCH + "?tags=story&query=<query>" with the query URL-encoded by
    urllib.parse.quote_plus, by calling fetch_json(url) through briefing.hn.fetch_with_retry
    (passing attempts, delay and sleep on). Parse with briefing.hn.parse_hits, add every item
    to the store, return how many rows were new. If every attempt fails, the error is raised."""
    raise NotImplementedError


def collect_feeds(feed_urls, fetch_text, store) -> dict:
    """For each feed url, in order: fetch_text(url), parse with briefing.rss.parse(text, url),
    add every item to the store. Returns {url: number of new rows}. If fetching or parsing a
    feed raises any exception, its value is the string "error: <exception class name>" and the
    other feeds are still processed."""
    raise NotImplementedError
