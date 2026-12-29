"""Fetch from each source and put the items in the store. All network access is passed in."""

import time
from collections.abc import Callable
from dataclasses import replace
from datetime import date, timedelta
from functools import partial
from typing import Any
from urllib.parse import quote_plus

from briefing import arxiv, hf, hn, openalex, rss
from briefing.models import Item
from briefing.ratelimit import Limiter, SlowDownError
from briefing.store import Store
from briefing.text import cut_at_sentence

HN_SEARCH = "https://hn.algolia.com/api/v1/search_by_date"
HF_DAYS = 7
MAX_TEXT = 8000  # characters kept of one entry; the longest of the first 262 had 5,814
BACK_OFF_SECONDS = (30.0, 60.0, 120.0)
LONGEST_PAUSE_SECONDS = 600.0


def _add_new(store: Store, items: list[Item]) -> int:
    before = store.count()
    for item in items:
        store.add(replace(item, summary=cut_at_sentence(item.summary, MAX_TEXT)))
    return store.count() - before


def collect_arxiv(
    categories: list[str],
    fetch_text: Callable[[str], str],
    limiter: Limiter,
    store: Store,
    max_results: int = 50,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Call limiter.wait(), then fetch_text(url) with the url from briefing.arxiv.query_url,
    parse the result with briefing.arxiv.parse_feed, add every item to the store, and return
    how many rows were NEW in the store (items already present do not count).

    When arXiv says that it gets too many requests, wait for what it asks for, or for the next of
    BACK_OFF_SECONDS if that is longer, and ask again. After the last of them the error is raised."""
    url = arxiv.query_url(categories, max_results)
    return _add_new(store, arxiv.parse_feed(fetch_politely(url, fetch_text, limiter, sleep)))


def fetch_politely(
    url: str, fetch_text: Callable[[str], str], limiter: Limiter, sleep: Callable[[float], None]
) -> str:
    """The text at `url`, waiting longer each time the server says that it gets too many requests."""
    for pause in BACK_OFF_SECONDS:
        limiter.wait()
        try:
            return fetch_text(url)
        except SlowDownError as error:
            sleep(min(max(error.retry_after_seconds or 0.0, pause), LONGEST_PAUSE_SECONDS))
    limiter.wait()
    return fetch_text(url)


def collect_hf(
    day: date, fetch_json: Callable[[str], Any], store: Store, *, sleep: Callable[[float], None] = time.sleep
) -> int:
    """Read the Hugging Face daily papers of the HF_DAYS days before `day` and return how many are new.

    All of those days are read every time, because the votes grow for days: the latest number of votes, code address
    and stars replaces the one before. `day` itself is not read, since its list is still being made in the morning.
    Each day is tried three times."""
    new = 0
    for days_back in range(1, HF_DAYS + 1):
        url = hf.papers_url(day - timedelta(days=days_back))
        payload = hn.fetch_with_retry(partial(fetch_json, url), attempts=3, delay=5.0, sleep=sleep)
        papers = hf.parse_papers(payload)
        new += _add_new(store, [paper.item for paper in papers])
        for paper in papers:
            store.keep_paper(paper.facts)
    return new


def collect_openalex(day: date, fetch_json: Callable[[str], Any], store: Store) -> int:
    """Read which computer science papers of this year are cited most, and return how many are new to the list."""
    return _add_new(store, openalex.parse_works(fetch_json(openalex.most_cited_url(day.year)), day))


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
