"""One full daily run: collect, dedupe, score with the reader model, rank, render, write.

Command line: add a "run" command to briefing/__main__.py and keep "digest" working as it is:

    python3 -m briefing run --config CONFIG.json --db DB.sqlite --outbox DIR --date YYYY-MM-DD [--force]

All four options except --force are required. The signature becomes
main(argv=None, *, fetchers=None, model=None, sleep=None, clock=None): tests pass these keyword
arguments to run "run" in-process without network. When one is None, "run" uses
http_fetchers(), web.ModelServer(), time.sleep or time.time in its place. "run" does this:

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
and --force was not given, nothing done; EXIT_BUSY (5) another run is going, nothing done ("busy: another run is
going" on standard error).

The config file is described in briefing/config.py.
"""

import sqlite3
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime, timedelta
from datetime import time as _time
from pathlib import Path
from typing import Any

from briefing import dedupe, email_render, health, rank, reader, reading_list
from briefing.config import ConfigError, limits_with_defaults, load_config, validate_config
from briefing.interests import parse_interests
from briefing.models import Item
from briefing.outbox import Digest, write_day
from briefing.preselect import worth_asking
from briefing.ratelimit import SharedRateLimiter
from briefing.reading_list import ReadingEntry
from briefing.replies import Model, ask_once, name_of, prompt_hash
from briefing.shown import shown_reading_ids, shown_urls
from briefing.sources import CollectionResult, collect_all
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
EXIT_BUSY = 5

ARXIV_INTERVAL = 10.0  # seconds; arXiv asks for 3 and still answered "too many requests" at 4 on 2026-12-29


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


@dataclass
class _Scoring:
    """What became of the day's items. `unanswered` counts those about which the model gave no answer at all."""

    candidates: list[_ScoredCandidate] = field(default_factory=list)
    refused: int = 0
    unanswered: int = 0

    @property
    def unscored(self) -> int:
        return self.refused + self.unanswered


def _score_item(store: Store, item: Item, topics: list[str], model: Model) -> _ScoredCandidate | None:
    if item.id is None:
        raise ValueError(f"item is not stored: {item.url!r}")
    parsed = ask_once(
        store,
        item.id,
        reader.build_prompt(item, topics),
        model,
        lambda reply: reader.parse_reply(reply, topics),
    )
    if parsed is None:
        return None
    return _ScoredCandidate(
        item=item, scores=parsed["scores"], summary=parsed["summary"], reason=parsed["reason"]
    )


def _score_items(store: Store, items: list[Item], topics: list[str], model: Model) -> _Scoring:
    scoring = _Scoring()
    for item in items:
        try:
            candidate = _score_item(store, item, topics, model)
        except sqlite3.Error:
            raise  # the database failing is not the model failing
        except Exception:  # noqa: BLE001 - a model failure must not stop scoring the other items
            scoring.unanswered += 1
            continue
        if candidate is None:
            scoring.refused += 1
        else:
            scoring.candidates.append(candidate)
    return scoring


def _preselect(config: dict[str, Any], store: Store, items: list[Item], model: Model) -> list[Item]:
    """The items that the model is asked about. A keyword file that cannot be used stops the run: silently judging by
    nothing would hide entries."""
    if "scoring" not in config:
        return items
    path = config["scoring"].get("interests")
    text = Path(path).expanduser().read_text(encoding="utf-8") if path else ""
    name = name_of(model)

    def is_answered(item: Item) -> bool:
        key = prompt_hash(reader.build_prompt(item, config["topics"]))
        return store.reply(item.id or 0, key, name) is not None

    return worth_asking(items, config["scoring"]["questions"], is_answered, parse_interests(text))


def _ranked_entries(
    candidates: list[_ScoredCandidate], weights: dict[str, Any], limits: dict[str, int], order: str
) -> list[dict[str, Any]]:
    by_id = {id(candidate.item): candidate for candidate in candidates}
    ranked = rank.rank(
        [{"item": candidate.item, "scores": candidate.scores} for candidate in candidates],
        weights,
        limit=limits["items"],
        per_source=limits["per_source"],
        order=order,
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


@dataclass(frozen=True)
class _Reading:
    """What the owner's list adds to a day. `entries` is None when the config names no list."""

    entries: list[ReadingEntry] | None
    problems: list[str]


def _read_reading_list(config: dict[str, Any], outbox: Path, day: date) -> _Reading:
    if "reading_list" not in config:
        return _Reading(None, [])
    try:
        found = reading_list.read(Path(config["reading_list"]).expanduser())
    except OSError as error:
        return _Reading([], [f"reading list: error: {type(error).__name__}"])
    problems = [f"reading list: {found.bad_lines} lines cannot be read"] if found.bad_lines else []
    return _Reading(reading_list.not_shown(found, shown_reading_ids(outbox, day)), problems)


def _notes(config: dict[str, Any], day: date, store: Store, scoring: _Scoring, not_asked: int) -> list[str]:
    notes = []
    for source in config["sources"]:
        history = store.collections_until(day, source["name"], health.HISTORY_DAYS)
        warning = health.quiet_warning(source["name"], source["type"], history)
        if warning is not None:
            notes.append(warning)
    if scoring.unanswered:
        total = len(scoring.candidates) + scoring.unscored
        notes.append(
            f"The model did not answer about {scoring.unanswered} of {total} entries. The next run asks again."
        )
    if not_asked:
        notes.append(f"{not_asked} entries with the fewest of your keywords were not judged.")
    return notes


def _build_meta(
    day: date,
    entries: list[dict[str, Any]],
    collection: CollectionResult,
    reading: _Reading,
    scoring: _Scoring,
) -> dict[str, Any]:
    meta = {
        "date": day.isoformat(),
        "subject": email_render.subject(day, len(entries), len(reading.entries or ())),
        "items": [_meta_item(entry) for entry in entries],
        "sources": collection.outcomes,
        "problems": collection.problems + reading.problems,
        "scored": len(scoring.candidates),
        "unscored": scoring.unscored,
    }
    if reading.entries is not None:
        meta["reading_list"] = [asdict(entry) for entry in reading.entries]
    return meta


def _unnamed() -> str:
    return ""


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
    model_name: Callable[[], str] | None = None,
    force: bool = False,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.time,
) -> dict[str, Any]:
    """Run the briefing for `day` (a datetime.date) and write it to the outbox.

    `config` is a dict as load_config returns it. `db_path` and `outbox` may each be a str or a
    pathlib.Path. `fetchers` is {"text": fetch_text(url) -> str,
    "json": fetch_json(url) -> dict}. `model(prompt) -> str` is the reader model, and `model_name() -> str`
    says which model that is at the moment: its kept answers are used, those of others are not. `sleep` and
    `clock` are passed to the rate limiter and the Hacker News retries, so tests never wait.

    The day's message is the folder <outbox>/<YYYY-MM-DD> holding exactly three files:
    digest.txt, digest.html and meta.json. A day counts as written when
    <outbox>/<YYYY-MM-DD>/meta.json exists.

    1. If the day is written and `force` is false: do nothing at all (no fetch, no model call,
       the database is not opened, nothing is written or removed) and return status "skipped".
    2. Open Store(db_path) and collect from every source, in config order, with briefing.sources, which
       skips a source that already answered in full on this day, unless `force` is true:
         arxiv: collect_arxiv(categories, fetchers["text"], limiter, store, max_results=...),
                where the limiter is shared by all arxiv sources and, through the database, by all
                processes (ratelimit.SharedRateLimiter);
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
       earlier digest in the outbox already showed (briefing.shown), and what stands in today's
       reading list. When the config names a "reading_list", its entries that no other digest has shown
       come first in this one. A missing file is an empty list; one that cannot be read, or has lines
       that cannot be understood, is a problem "reading list: ...", and the digest is still written.
       With "scoring" in the config, only its number of new questions is asked (briefing.preselect);
       items that are left out are named in a note and in no count.
    5. For each remaining item, in that order, call model(briefing.reader.build_prompt(item, topics))
       and check the reply with briefing.reader.parse_reply(reply, topics). The item is SCORED
       when the reply is accepted, and unscored when it is rejected or the model raised any
       exception (the run goes on). An accepted reply is kept in the database (briefing.replies), so
       the same item with the same topics is never sent to the model again, not even with `force`.
    6. Rank the scored items with briefing.rank.rank([{"item": item, "scores": scores}, ...],
       weights, limit=limits["items"], per_source=limits["per_source"]), in the order that "scoring"
       names, "mean" without it. The digest entries are
       {"item", "summary", "reason", "score"} from the checked reply and the ranked score.
       Unscored items are NOT in the digest (unlike briefing.pipeline.build_digest).
    7. Write the day folder:
         digest.txt:  briefing.email_render.render_text(entries, day)
         digest.html: briefing.email_render.render_html(entries, day)
         meta.json:   {"date": "YYYY-MM-DD", "subject": briefing.email_render.subject(day, len(entries)),
                       "items": [{"title", "url", "source", "summary", "reason", "score"} of each entry,
                                 in digest order],
                       "sources": {name: outcome, in config order}, "problems": [...],
                       "scored": number of scored items, "unscored": number of unscored items,
                       "reading_list": [{"id", "text", "url"}], only when the config names a list,
                       "model": the name of the model at the end of scoring, null when it is away; only with
                                `model_name`}
         Both digests end with notes when a source has gone quiet (briefing.health) or the model
         gave no answer about some entries.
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
        limiter = SharedRateLimiter(store, "arxiv", ARXIV_INTERVAL, clock=clock, sleep=sleep)
        collection = collect_all(
            config, day, fetchers=fetchers, limiter=limiter, store=store, sleep=sleep, again=force
        )
        if config["sources"] and collection.down_count == len(config["sources"]):
            return _failed_result(collection.problems)
        limits = limits_with_defaults(config)
        reading = _read_reading_list(config, Path(outbox), day)
        known_urls = shown_urls(Path(outbox), day) | {
            dedupe.canonical_url(entry.url) for entry in reading.entries or () if entry.url
        }
        items = _day_items(store, day, limits, known_urls)
        reader_model = Model(model, model_name or _unnamed)
        asked = _preselect(config, store, items, reader_model)
        scoring = _score_items(store, asked, config["topics"], reader_model)
        entries = _ranked_entries(
            scoring.candidates, config["weights"], limits, config.get("scoring", {}).get("order", "mean")
        )
        digest = Digest(
            day=day,
            entries=entries,
            reading=reading.entries or [],
            notes=_notes(config, day, store, scoring, len(items) - len(asked)),
            meta=_build_meta(day, entries, collection, reading, scoring)
            | ({"model": name_of(reader_model)} if model_name is not None else {}),
        )
    finally:
        store.close()

    write_day(Path(outbox), digest)
    return _written_result(folder, digest.meta["problems"])
