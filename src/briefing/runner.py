"""One full daily run: collect, dedupe, score with the reader model, rank, render, write.

Command line: add a "run" command to briefing/__main__.py and keep "digest" working as it is:

    python3 -m briefing run --config CONFIG.json --db DB.sqlite --outbox DIR --date YYYY-MM-DD [--force]

All four options except --force are required. The signature becomes
main(argv=None, *, fetchers=None, model=None, sleep=None, clock=None): tests pass these keyword
arguments to run "run" in-process without network. When one is None, "run" uses
http_fetchers(), http_model(), time.sleep or time.monotonic in its place. "run" does this:

  - load_config(--config). On ConfigError: print one line "config error: <problem>" to standard
    error for each problem, print nothing to standard output, and return EXIT_CONFIG without
    opening the database or touching the outbox.
  - call run(config, <date>, db_path=<--db>, outbox=<--outbox>, fetchers=..., model=...,
    force=<--force>, sleep=..., clock=...).
  - print exactly one line to standard output: "written <folder>", "skipped <YYYY-MM-DD>:
    already written" or "failed: every source failed"; print each problem to standard error,
    one per line.
  - return the run's exit_code.
A bad or missing option (a --date that is not YYYY-MM-DD, for example) is a usage error from
argparse, exit code 2.

Exit codes: EXIT_OK (0) written with no problems; EXIT_ALL_FAILED (1) every source was down,
nothing written; EXIT_CONFIG (2) bad command line or bad config, nothing done; EXIT_PARTIAL (3)
written, but some source or feed failed; EXIT_ALREADY_WRITTEN (4) the day was already written
and --force was not given, nothing done.

The config file is described in briefing/config.py.
"""

import json
import shutil
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from datetime import time as _time
from pathlib import Path
from typing import Any

from briefing import collect, dedupe, email_render, rank, reader
from briefing.config import ARXIV_MAX_RESULTS, ConfigError, limits_with_defaults, load_config, validate_config
from briefing.models import Item
from briefing.ratelimit import RateLimiter
from briefing.shown import shown_urls
from briefing.store import Store
from briefing.web import http_fetchers, http_model

__all__ = [
    "ConfigError",
    "http_fetchers",
    "http_model",
    "load_config",
    "run",
    "validate_config",
]

EXIT_OK = 0
EXIT_ALL_FAILED = 1
EXIT_CONFIG = 2
EXIT_PARTIAL = 3
EXIT_ALREADY_WRITTEN = 4

ARXIV_INTERVAL = 3.0  # seconds between two arXiv requests


@dataclass
class _SourceResult:
    outcome: int | str | dict[str, int | str]
    problems: list[str]
    down: bool


@dataclass
class _CollectionResult:
    outcomes: dict[str, int | str | dict[str, int | str]]
    problems: list[str]
    down_count: int


def _failed_source_result(name: str, exc: Exception) -> _SourceResult:
    return _SourceResult(f"error: {type(exc).__name__}", [f"{name}: error: {type(exc).__name__}"], True)


def _collect_arxiv_source(
    source: dict[str, Any],
    fetchers: dict[str, Callable[[str], Any]],
    limiter: RateLimiter,
    store: Store,
) -> _SourceResult:
    try:
        outcome = collect.collect_arxiv(
            source["categories"],
            fetchers["text"],
            limiter,
            store,
            max_results=source.get("max_results", ARXIV_MAX_RESULTS[0]),
        )
    except Exception as exc:  # noqa: BLE001 - a failing arxiv source must not stop the other sources
        return _failed_source_result(source["name"], exc)
    return _SourceResult(outcome, [], False)


def _collect_hn_source(
    source: dict[str, Any],
    fetchers: dict[str, Callable[[str], Any]],
    store: Store,
    sleep: Callable[[float], None],
) -> _SourceResult:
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
    return _SourceResult(outcome, [], False)


def _collect_rss_source(
    source: dict[str, Any],
    fetchers: dict[str, Callable[[str], Any]],
    store: Store,
) -> _SourceResult:
    outcome = collect.collect_feeds(source["feeds"], fetchers["text"], store)
    problems = []
    failed_feeds = 0
    for feed_url in source["feeds"]:
        value = outcome.get(feed_url)
        if isinstance(value, str):
            failed_feeds += 1
            problems.append(f"{source['name']}: {feed_url}: {value}")
    down = bool(source["feeds"]) and failed_feeds == len(source["feeds"])
    return _SourceResult(outcome, problems, down)


def _collect_one_source(
    source: dict[str, Any],
    fetchers: dict[str, Callable[[str], Any]],
    limiter: RateLimiter,
    store: Store,
    sleep: Callable[[float], None],
) -> _SourceResult | None:
    if source["type"] == "arxiv":
        return _collect_arxiv_source(source, fetchers, limiter, store)
    if source["type"] == "hn":
        return _collect_hn_source(source, fetchers, store, sleep)
    if source["type"] == "rss":
        return _collect_rss_source(source, fetchers, store)
    return None


def _collect_all_sources(
    config: dict[str, Any],
    fetchers: dict[str, Callable[[str], Any]],
    limiter: RateLimiter,
    store: Store,
    sleep: Callable[[float], None],
) -> _CollectionResult:
    outcomes: dict[str, int | str | dict[str, int | str]] = {}
    problems: list[str] = []
    down_count = 0
    for source in config["sources"]:
        result = _collect_one_source(source, fetchers, limiter, store, sleep)
        if result is None:
            continue
        outcomes[source["name"]] = result.outcome
        problems.extend(result.problems)
        if result.down:
            down_count += 1
    return _CollectionResult(outcomes, problems, down_count)


def _window_bounds(day: date, days: int) -> tuple[datetime, datetime]:
    start = datetime.combine(day - timedelta(days=days - 1), _time.min, tzinfo=UTC)
    end = datetime.combine(day + timedelta(days=1), _time.min, tzinfo=UTC)
    return start, end


def _day_items(store: Store, day: date, limits: dict[str, int], already_shown: set[str]) -> list[Item]:
    start, end = _window_bounds(day, limits["days"])
    items = [item for item in store.since(start) if item.published is not None and item.published < end]
    return [item for item in dedupe.dedupe(items) if dedupe.canonical_url(item.url) not in already_shown]


@dataclass
class _ScoredCandidate:
    item: Item
    scores: dict[str, int]
    summary: str
    reason: str


def _score_item(item: Item, topics: list[str], model: Callable[[str], str]) -> _ScoredCandidate | None:
    try:
        reply = model(reader.build_prompt(item, topics))
    except Exception:  # noqa: BLE001 - a model failure must not stop scoring the other items
        return None
    parsed = reader.parse_reply(reply, topics)
    if parsed is None:
        return None
    return _ScoredCandidate(
        item=item, scores=parsed["scores"], summary=parsed["summary"], reason=parsed["reason"]
    )


def _score_items(
    items: list[Item], topics: list[str], model: Callable[[str], str]
) -> tuple[list[_ScoredCandidate], int]:
    candidates: list[_ScoredCandidate] = []
    unscored = 0
    for item in items:
        candidate = _score_item(item, topics, model)
        if candidate is None:
            unscored += 1
        else:
            candidates.append(candidate)
    return candidates, unscored


def _ranked_entries(
    candidates: list[_ScoredCandidate], weights: dict[str, Any], limits: dict[str, int]
) -> list[dict[str, Any]]:
    by_id = {id(candidate.item): candidate for candidate in candidates}
    ranked = rank.rank(
        [{"item": candidate.item, "scores": candidate.scores} for candidate in candidates],
        weights,
        limit=limits["items"],
        per_source=limits["per_source"],
    )
    entries: list[dict[str, Any]] = []
    for ranked_entry in ranked:
        candidate = by_id[id(ranked_entry["item"])]
        entries.append(
            {
                "item": ranked_entry["item"],
                "summary": candidate.summary,
                "reason": candidate.reason,
                "score": ranked_entry["score"],
            }
        )
    return entries


def _meta_item(entry: dict[str, Any]) -> dict[str, Any]:
    """What another program, such as the Flight Deck panel, needs to show one entry."""
    item = entry["item"]
    return {
        "title": item.title,
        "url": item.url,
        "source": item.source,
        "summary": entry["summary"],
        "reason": entry["reason"],
        "score": entry["score"],
    }


def _build_meta(
    day: date,
    entries: list[dict[str, Any]],
    collection: _CollectionResult,
    scored_count: int,
    unscored: int,
) -> dict[str, Any]:
    return {
        "date": day.isoformat(),
        "subject": email_render.subject(day, len(entries)),
        "items": [_meta_item(entry) for entry in entries],
        "sources": collection.outcomes,
        "problems": collection.problems,
        "scored": scored_count,
        "unscored": unscored,
    }


def _remove_path(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    elif path.exists() or path.is_symlink():
        path.unlink()


def _write_day_folder(
    outbox_path: Path,
    folder: Path,
    day: date,
    entries: list[dict[str, Any]],
    meta: dict[str, Any],
) -> None:
    tmp_folder = outbox_path / f"{day.isoformat()}.tmp"
    outbox_path.mkdir(parents=True, exist_ok=True)
    _remove_path(tmp_folder)
    tmp_folder.mkdir(parents=True)
    (tmp_folder / "digest.txt").write_text(email_render.render_text(entries, day), encoding="utf-8")
    (tmp_folder / "digest.html").write_text(email_render.render_html(entries, day), encoding="utf-8")
    (tmp_folder / "meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    _remove_path(folder)
    tmp_folder.rename(folder)


def _skipped_result(folder: Path) -> dict[str, Any]:
    return {
        "status": "skipped",
        "exit_code": EXIT_ALREADY_WRITTEN,
        "folder": str(folder),
        "problems": [],
    }


def _failed_result(problems: list[str]) -> dict[str, Any]:
    return {
        "status": "failed",
        "exit_code": EXIT_ALL_FAILED,
        "folder": None,
        "problems": problems,
    }


def _written_result(folder: Path, problems: list[str]) -> dict[str, Any]:
    return {
        "status": "written",
        "exit_code": EXIT_PARTIAL if problems else EXIT_OK,
        "folder": str(folder),
        "problems": problems,
    }


def run(
    config: dict[str, Any],
    day: date,
    *,
    db_path: str | Path,
    outbox: str | Path,
    fetchers: dict[str, Callable[[str], Any]],
    model: Callable[[str], str],
    force: bool = False,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    """Run the briefing for `day` (a datetime.date) and write it to the outbox.

    `config` is a dict as load_config returns it. `db_path` and `outbox` may each be a str or a
    pathlib.Path. `fetchers` is {"text": fetch_text(url) -> str,
    "json": fetch_json(url) -> dict}. `model(prompt) -> str` is the reader model. `sleep` and
    `clock` are passed to the rate limiter and the Hacker News retries, so tests never wait.

    The day's message is the folder <outbox>/<YYYY-MM-DD> holding exactly three files:
    digest.txt, digest.html and meta.json. A day counts as written when
    <outbox>/<YYYY-MM-DD>/meta.json exists.

    1. If the day is written and `force` is false: do nothing at all (no fetch, no model call,
       the database is not opened, nothing is written or removed) and return status "skipped".
    2. Open Store(db_path) and collect from every source, in config order, with briefing.collect:
         arxiv: collect_arxiv(categories, fetchers["text"], limiter, store, max_results=...),
                where ONE RateLimiter(ARXIV_INTERVAL, clock=clock, sleep=sleep) is shared by all
                arxiv sources of the run;
         hn:    collect_hn(query, fetchers["json"], store, attempts=3, delay=1.0, sleep=sleep);
         rss:   collect_feeds(feeds, fetchers["text"], store).
       A failing source never stops the others. The OUTCOME of a source is, for arxiv and hn,
       the number of new rows, or "error: <exception class name>" when the call raised any
       exception; for rss, the dict that collect_feeds returned.
       The PROBLEMS, in source order, are "<name>: error: <class name>" for each failed arxiv or
       hn source and "<name>: <feed url>: error: <class name>" for each failed feed of an rss
       source. A source is DOWN when it is arxiv or hn and failed, or rss and all its feeds failed.
    3. If every source is down: write nothing, remove nothing, return status "failed".
    4. The day's items: store.since(start), keeping only items with published < end, where
       start is 00:00 UTC on day - (limits["days"] - 1) and end is 00:00 UTC on the day after
       `day`; then briefing.dedupe.dedupe on them, keeping their order; then leave out what an
       earlier digest in the outbox already showed (briefing.shown).
    5. For each remaining item, in that order, call model(briefing.reader.build_prompt(item, topics))
       and check the reply with briefing.reader.parse_reply(reply, topics). The item is SCORED
       when the reply is accepted, and unscored when it is rejected or the model raised any
       exception (the run goes on).
    6. Rank the scored items with briefing.rank.rank([{"item": item, "scores": scores}, ...],
       weights, limit=limits["items"], per_source=limits["per_source"]). The digest entries are
       {"item", "summary", "reason", "score"} from the checked reply and the ranked score.
       Unscored items are NOT in the digest (unlike briefing.pipeline.build_digest).
    7. Write the day folder:
         digest.txt:  briefing.email_render.render_text(entries, day)
         digest.html: briefing.email_render.render_html(entries, day)
         meta.json:   {"date": "YYYY-MM-DD", "subject": briefing.email_render.subject(day, len(entries)),
                       "items": [{"title", "url", "source", "summary", "reason", "score"} of each entry,
                                 in digest order],
                       "sources": {name: outcome, in config order}, "problems": [...],
                       "scored": number of scored items, "unscored": number of unscored items}
       Write the files into <outbox>/<YYYY-MM-DD>.tmp first (create the outbox if needed, and
       delete a .tmp folder left by an earlier crashed run), then put that folder in place of
       <outbox>/<YYYY-MM-DD> with a rename, deleting the old day folder first if there is one
       (forced, or left without meta.json). Afterwards no .tmp folder is left, other folders in
       the outbox are untouched, and the day folder holds exactly the three files.

    Returns {"status": "written" | "skipped" | "failed", "exit_code": EXIT_OK or EXIT_PARTIAL
    (written, without or with problems) | EXIT_ALREADY_WRITTEN (skipped) | EXIT_ALL_FAILED (failed),
    "folder": str of the day folder path (None when failed), "problems": the problems ([] when
    skipped)}.
    """
    folder = Path(outbox) / day.isoformat()
    if not force and (folder / "meta.json").exists():
        return _skipped_result(folder)

    store = Store(str(db_path))
    try:
        limiter = RateLimiter(ARXIV_INTERVAL, clock=clock, sleep=sleep)
        collection = _collect_all_sources(config, fetchers, limiter, store, sleep)
        if config["sources"] and collection.down_count == len(config["sources"]):
            return _failed_result(collection.problems)
        limits = limits_with_defaults(config)
        items = _day_items(store, day, limits, shown_urls(Path(outbox), day))
        scored_candidates, unscored = _score_items(items, config["topics"], model)
        entries = _ranked_entries(scored_candidates, config["weights"], limits)
        meta = _build_meta(day, entries, collection, len(scored_candidates), unscored)
    finally:
        store.close()

    _write_day_folder(Path(outbox), folder, day, entries, meta)
    return _written_result(folder, collection.problems)
