"""Ask every source of the config, each at most once a day, and say what became of it."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any

from briefing import collect
from briefing.config import ARXIV_MAX_RESULTS
from briefing.models import Collection
from briefing.ratelimit import Limiter
from briefing.store import Store

Outcome = int | str | dict[str, int | str]
"""New rows, or "error: <class name>"; for a source with several feeds, one of these per feed."""


@dataclass
class SourceResult:
    """What one source brought."""

    outcome: Outcome
    problems: list[str]
    down: bool


@dataclass
class CollectionResult:
    """What all sources brought, in config order."""

    outcomes: dict[str, Outcome]
    problems: list[str]
    down_count: int


def _failed_source_result(name: str, exc: Exception) -> SourceResult:
    return SourceResult(f"error: {type(exc).__name__}", [f"{name}: error: {type(exc).__name__}"], True)


def _collect_arxiv_source(
    source: dict[str, Any],
    fetchers: dict[str, Callable[[str], Any]],
    limiter: Limiter,
    store: Store,
    sleep: Callable[[float], None],
) -> SourceResult:
    try:
        outcome = collect.collect_arxiv(
            source["categories"],
            fetchers["text"],
            limiter,
            store,
            max_results=source.get("max_results", ARXIV_MAX_RESULTS[0]),
            sleep=sleep,
        )
    except Exception as exc:  # noqa: BLE001 - a failing arxiv source must not stop the other sources
        return _failed_source_result(source["name"], exc)
    return SourceResult(outcome, [], False)


def _collect_hn_source(
    source: dict[str, Any],
    fetchers: dict[str, Callable[[str], Any]],
    store: Store,
    sleep: Callable[[float], None],
) -> SourceResult:
    try:
        outcome = collect.collect_hn(
            source["query"],
            fetchers["json"],
            store,
            attempts=3,
            delay=1.0,
            sleep=sleep,
        )
    except Exception as exc:  # noqa: BLE001 - a failing hn source must not stop the other sources
        return _failed_source_result(source["name"], exc)
    return SourceResult(outcome, [], False)


def _collect_rss_source(
    source: dict[str, Any],
    fetchers: dict[str, Callable[[str], Any]],
    store: Store,
) -> SourceResult:
    outcome = collect.collect_feeds(source["feeds"], fetchers["text"], store)
    problems = []
    failed_feeds = 0
    for feed_url in source["feeds"]:
        value = outcome.get(feed_url)
        if isinstance(value, str):
            failed_feeds += 1
            problems.append(f"{source['name']}: {feed_url}: {value}")
    down = bool(source["feeds"]) and failed_feeds == len(source["feeds"])
    return SourceResult(outcome, problems, down)


def _collect_paper_list(
    source: dict[str, Any],
    day: date,
    fetchers: dict[str, Callable[[str], Any]],
    store: Store,
    sleep: Callable[[float], None],
) -> SourceResult:
    try:
        if source["type"] == "hf":
            outcome = collect.collect_hf(day, fetchers["json"], store, sleep=sleep)
        else:
            outcome = collect.collect_openalex(day, fetchers["json"], store)
    except Exception as exc:  # noqa: BLE001 - a failing list must not stop the other sources
        return _failed_source_result(source["name"], exc)
    return SourceResult(outcome, [], False)


def _ask_source(
    source: dict[str, Any],
    day: date,
    fetchers: dict[str, Callable[[str], Any]],
    limiter: Limiter,
    store: Store,
    sleep: Callable[[float], None],
) -> SourceResult:
    if source["type"] == "arxiv":
        return _collect_arxiv_source(source, fetchers, limiter, store, sleep)
    if source["type"] == "hn":
        return _collect_hn_source(source, fetchers, store, sleep)
    if source["type"] in ("hf", "openalex"):
        return _collect_paper_list(source, day, fetchers, store, sleep)
    return _collect_rss_source(source, fetchers, store)


def _is_done_for_this_month(source: dict[str, Any], day: date, store: Store) -> bool:
    """The list of the most cited papers moves slowly: one answer a month is enough."""
    if source["type"] != "openalex":
        return False
    return any(kept.is_complete for kept in store.collections_until(day, source["name"], day.day - 1))


def new_items(outcome: Outcome) -> int:
    """The number of new rows in an outcome, errors counting as none."""
    if isinstance(outcome, dict):
        return sum(value for value in outcome.values() if isinstance(value, int))
    return outcome if isinstance(outcome, int) else 0


def collect_all(
    config: dict[str, Any],
    day: date,
    *,
    fetchers: dict[str, Callable[[str], Any]],
    limiter: Limiter,
    store: Store,
    sleep: Callable[[float], None],
    again: bool = False,
) -> CollectionResult:
    """Collect from every source in config order. A failing source never stops the others.

    Each source is marked in the store when it is through. A run that was cut off and started again on the same day
    takes the kept outcome of a source where nothing failed, and asks only the others. A source of type openalex is
    asked once a month. With `again`, all are asked.
    """
    result = CollectionResult({}, [], 0)
    for source in config["sources"]:
        name = source["name"]
        kept = None if again else store.collection(day, name)
        if kept is not None and kept.is_complete:
            result.outcomes[name] = kept.outcome
            continue
        if not again and _is_done_for_this_month(source, day, store):
            result.outcomes[name] = 0
            continue
        answer = _ask_source(source, day, fetchers, limiter, store, sleep)
        store.keep_collection(
            Collection(
                day=day,
                source=name,
                outcome=answer.outcome,
                new_items=new_items(answer.outcome),
                is_down=answer.down,
                is_complete=not answer.problems,
            )
        )
        result.outcomes[name] = answer.outcome
        result.problems.extend(answer.problems)
        result.down_count += int(answer.down)
    return result
