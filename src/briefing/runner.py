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

A config file is a JSON object like this one:

    {"sources": [{"name": "arxiv-cl", "type": "arxiv", "categories": ["cs.CL"], "max_results": 25},
                 {"name": "hn-small", "type": "hn", "query": "small models"},
                 {"name": "blogs", "type": "rss", "feeds": ["https://lab.example/feed.xml"]}],
     "topics": ["small models", "tutoring"],
     "weights": {"small models": 2, "tutoring": 1},
     "limits": {"items": 10, "per_source": 3, "days": 1}}
"""

import json
import math
import shutil
import time
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from datetime import time as _time
from pathlib import Path
from typing import Any, TypeGuard

from briefing import collect, dedupe, email_render, rank, reader
from briefing.models import Item
from briefing.ratelimit import RateLimiter
from briefing.shown import shown_urls
from briefing.store import Store

EXIT_OK = 0
EXIT_ALL_FAILED = 1
EXIT_CONFIG = 2
EXIT_PARTIAL = 3
EXIT_ALREADY_WRITTEN = 4

SOURCE_TYPES = ("arxiv", "hn", "rss")
LIMITS = {"items": (10, 1, 100), "per_source": (3, 1, 100), "days": (1, 1, 30)}  # default, lowest, highest
ARXIV_MAX_RESULTS = (50, 1, 2000)  # default, lowest, highest
ARXIV_INTERVAL = 3.0  # seconds between two arXiv requests


class ConfigError(ValueError):
    """A config that cannot be used. `problems` is the list of problem strings and
    str(error) is those strings joined with "; "."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = list(problems)


def _is_non_empty_string(value: object) -> TypeGuard[str]:
    return isinstance(value, str) and value != ""


def _is_non_empty_string_list(value: object) -> TypeGuard[list[str]]:
    return isinstance(value, list) and len(value) > 0 and all(_is_non_empty_string(item) for item in value)


def _is_integer(value: object) -> TypeGuard[int]:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: object) -> TypeGuard[int | float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return math.isfinite(value)


def _record_seen(seen: set[str], value: str) -> bool:
    if value in seen:
        return True
    seen.add(value)
    return False


def _validate_source_name(index: int, element: dict[str, Any], seen_names: set[str]) -> list[str]:
    if "name" not in element:
        return [f"sources[{index}].name: missing"]
    name = element["name"]
    if not _is_non_empty_string(name):
        return [f"sources[{index}].name: must be a non-empty string"]
    if _record_seen(seen_names, name):
        return [f"sources[{index}].name: duplicate"]
    return []


def _validate_arxiv_fields(index: int, element: dict[str, Any]) -> tuple[list[str], set[str]]:
    problems = []
    if "categories" not in element:
        problems.append(f"sources[{index}].categories: missing")
    elif not _is_non_empty_string_list(element["categories"]):
        problems.append(f"sources[{index}].categories: must be a non-empty list of strings")
    if "max_results" in element:
        value = element["max_results"]
        if not _is_integer(value) or not ARXIV_MAX_RESULTS[1] <= value <= ARXIV_MAX_RESULTS[2]:
            problems.append(
                f"sources[{index}].max_results: must be an integer from "
                f"{ARXIV_MAX_RESULTS[1]} to {ARXIV_MAX_RESULTS[2]}"
            )
    return problems, {"categories", "max_results"}


def _validate_hn_fields(index: int, element: dict[str, Any]) -> tuple[list[str], set[str]]:
    if "query" not in element:
        return [f"sources[{index}].query: missing"], {"query"}
    if not _is_non_empty_string(element["query"]):
        return [f"sources[{index}].query: must be a non-empty string"], {"query"}
    return [], {"query"}


def _validate_rss_fields(index: int, element: dict[str, Any]) -> tuple[list[str], set[str]]:
    if "feeds" not in element:
        return [f"sources[{index}].feeds: missing"], {"feeds"}
    if not _is_non_empty_string_list(element["feeds"]):
        return [f"sources[{index}].feeds: must be a non-empty list of strings"], {"feeds"}
    problems = [
        f"sources[{index}].feeds[{feed_index}]: must start with http:// or https://"
        for feed_index, feed in enumerate(element["feeds"])
        if not feed.startswith(("http://", "https://"))
    ]
    return problems, {"feeds"}


def _validate_source_fields(
    index: int, element: dict[str, Any], source_type: str
) -> tuple[list[str], set[str]]:
    if source_type == "arxiv":
        return _validate_arxiv_fields(index, element)
    if source_type == "hn":
        return _validate_hn_fields(index, element)
    return _validate_rss_fields(index, element)


def _unknown_key_problems(index: int, element: dict[str, Any], allowed: set[str]) -> list[str]:
    return [f"sources[{index}].{key}: unknown key" for key in sorted(element) if key not in allowed]


def _validate_source(index: int, element: object, seen_names: set[str]) -> list[str]:
    if not isinstance(element, dict):
        return [f"sources[{index}]: must be an object"]
    problems = _validate_source_name(index, element, seen_names)
    if "type" not in element:
        problems.append(f"sources[{index}].type: missing")
        return problems
    source_type = element["type"]
    if source_type not in SOURCE_TYPES:
        problems.append(f"sources[{index}].type: must be one of arxiv, hn, rss")
        return problems
    field_problems, extra_allowed = _validate_source_fields(index, element, source_type)
    problems.extend(field_problems)
    problems.extend(_unknown_key_problems(index, element, {"name", "type"} | extra_allowed))
    return problems


def _validate_sources(data: dict[str, Any]) -> list[str]:
    if "sources" not in data:
        return ["sources: missing"]
    sources = data["sources"]
    if not isinstance(sources, list) or not sources:
        return ["sources: must be a non-empty list"]
    seen_names: set[str] = set()
    problems: list[str] = []
    for index, element in enumerate(sources):
        problems.extend(_validate_source(index, element, seen_names))
    return problems


def _validate_topics(data: dict[str, Any]) -> tuple[list[str], bool]:
    if "topics" not in data:
        return ["topics: missing"], True
    topics = data["topics"]
    if not _is_non_empty_string_list(topics):
        return ["topics: must be a non-empty list of strings"], True
    seen_topics: set[str] = set()
    problems = [
        f"topics[{index}]: duplicate"
        for index, topic in enumerate(topics)
        if _record_seen(seen_topics, topic)
    ]
    return problems, bool(problems)


def _validate_weights(data: dict[str, Any], topics_had_problem: bool) -> list[str]:
    if "weights" not in data:
        return ["weights: missing"]
    weights = data["weights"]
    if not isinstance(weights, dict):
        return ["weights: must be an object"]
    problems = []
    for key, value in weights.items():
        if not _is_number(value) or value < 0:
            problems.append(f"weights.{key}: must be a number >= 0")
    if topics_had_problem:
        return problems
    topics = data["topics"]
    for key in weights:
        if key not in topics:
            problems.append(f"weights.{key}: not a topic")
    for topic in topics:
        if topic not in weights:
            problems.append(f"weights.{topic}: missing")
    return problems


def _validate_limits(data: dict[str, Any]) -> list[str]:
    if "limits" not in data:
        return []
    limits = data["limits"]
    if not isinstance(limits, dict):
        return ["limits: must be an object"]
    problems = []
    for key in ("items", "per_source", "days"):
        if key not in limits:
            continue
        _, lowest, highest = LIMITS[key]
        value = limits[key]
        if not _is_integer(value) or not lowest <= value <= highest:
            problems.append(f"limits.{key}: must be an integer from {lowest} to {highest}")
    for key in sorted(limits):
        if key not in LIMITS:
            problems.append(f"limits.{key}: unknown key")
    return problems


def _validate_top_level_keys(data: dict[str, Any]) -> list[str]:
    return [
        f"{key}: unknown key" for key in sorted(data) if key not in ("sources", "topics", "weights", "limits")
    ]


def validate_config(data: object) -> list[str]:
    """Return every problem with the config `data` (as parsed from JSON), or [] when it is valid.

    Each problem is a string "<where>: <what>" with exactly the wording below; i and j are
    list positions counted from 0. "A string" means a non-empty str; "an integer" means an int
    that is not a bool; "a number" means an int or float that is not a bool and is finite
    (JSON NaN and Infinity are not numbers here).

    If `data` is not a dict, the only problem is "config: must be an object". Otherwise the
    problems come in this order:

    1. "sources" (required).
       Missing: "sources: missing". Not a list, or an empty list: "sources: must be a non-empty list".
       Otherwise, for each element i in order:
         - not a dict: "sources[i]: must be an object", and nothing more for this element;
         - "name": missing -> "sources[i].name: missing"; not a string ->
           "sources[i].name: must be a non-empty string"; the same as the name of an earlier
           source -> "sources[i].name: duplicate";
         - "type": missing -> "sources[i].type: missing"; not one of SOURCE_TYPES ->
           "sources[i].type: must be one of arxiv, hn, rss". When the type is missing or not
           valid, the rest of this list is skipped for this element;
         - type "arxiv": "categories" is required and must be a non-empty list of strings
           ("sources[i].categories: missing" or "sources[i].categories: must be a non-empty
           list of strings"); "max_results" is optional and must be an integer from 1 to 2000
           ("sources[i].max_results: must be an integer from 1 to 2000");
         - type "hn": "query" is required and must be a string ("sources[i].query: missing" or
           "sources[i].query: must be a non-empty string");
         - type "rss": "feeds" is required and must be a non-empty list of strings
           ("sources[i].feeds: missing" or "sources[i].feeds: must be a non-empty list of
           strings"); when it is, each feed j that does not start with "http://" or "https://"
           gives "sources[i].feeds[j]: must start with http:// or https://";
         - every other key of the element, in alphabetical order: "sources[i].<key>: unknown key".
           The allowed keys are name and type, plus categories and max_results for arxiv,
           query for hn, feeds for rss.
    2. "topics" (required).
       Missing: "topics: missing". Not a non-empty list of strings: "topics: must be a non-empty
       list of strings". Otherwise each topic j equal to an earlier one: "topics[j]: duplicate".
    3. "weights" (required).
       Missing: "weights: missing". Not a dict: "weights: must be an object". Otherwise:
         - first, for each key in the order of the dict, a value that is not a number or is
           below 0: "weights.<key>: must be a number >= 0";
         - then, only when "topics" had no problem: each key that is not a topic, in the order
           of the dict: "weights.<key>: not a topic"; then each topic with no key, in the order
           of "topics": "weights.<topic>: missing".
    4. "limits" (optional; see LIMITS for defaults and ranges).
       Not a dict: "limits: must be an object". Otherwise, for "items", "per_source" and "days"
       in that order, when present and not an integer in its range:
       "limits.<key>: must be an integer from <lowest> to <highest>"
       (e.g. "limits.days: must be an integer from 1 to 30"); then every other key, in
       alphabetical order: "limits.<key>: unknown key".
    5. Every top-level key other than sources, topics, weights and limits, in alphabetical
       order: "<key>: unknown key".
    """
    if not isinstance(data, dict):
        return ["config: must be an object"]

    problems = []
    problems.extend(_validate_sources(data))
    topic_problems, topics_had_problem = _validate_topics(data)
    problems.extend(topic_problems)
    problems.extend(_validate_weights(data, topics_had_problem))
    problems.extend(_validate_limits(data))
    problems.extend(_validate_top_level_keys(data))
    return problems


def _limits_with_defaults(config: dict[str, Any]) -> dict[str, int]:
    limits = {key: spec[0] for key, spec in LIMITS.items()}
    if isinstance(config.get("limits"), dict):
        limits.update(config["limits"])
    return limits


def _read_config_text(path: str | Path) -> str:
    try:
        raw = Path(path).read_bytes()
    except OSError:
        raise ConfigError(["config: cannot read file"]) from None
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        raise ConfigError(["config: not valid JSON"]) from None


def _parse_config_data(text: str) -> Any:
    try:
        return json.loads(text)
    except ValueError:
        raise ConfigError(["config: not valid JSON"]) from None


def _with_config_defaults(data: dict[str, Any]) -> dict[str, Any]:
    result = dict(data)
    result["limits"] = _limits_with_defaults(data)
    sources = []
    for source in data["sources"]:
        copied = dict(source)
        if copied.get("type") == "arxiv" and "max_results" not in copied:
            copied["max_results"] = ARXIV_MAX_RESULTS[0]
        sources.append(copied)
    result["sources"] = sources
    return result


def load_config(path: str | Path) -> dict[str, Any]:
    """Read a config file and return it with defaults filled in.

    A file that cannot be opened or read raises ConfigError(["config: cannot read file"]).
    The bytes are decoded as UTF-8 and parsed with json.loads (default settings, so NaN and
    Infinity are accepted here and then rejected by validate_config as weights). Bytes that are
    not UTF-8, or text json.loads cannot parse, raise ConfigError(["config: not valid JSON"]).
    Otherwise, when validate_config gives problems, raise ConfigError(problems).

    The returned dict equals the file's data, except that "limits" always holds all three keys
    (missing keys, or a missing "limits", take the defaults from LIMITS) and every arxiv source
    has "max_results" (default 50).
    """
    data = _parse_config_data(_read_config_text(path))
    problems = validate_config(data)
    if problems:
        raise ConfigError(problems)
    return _with_config_defaults(data)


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
        limits = _limits_with_defaults(config)
        items = _day_items(store, day, limits, shown_urls(Path(outbox), day))
        scored_candidates, unscored = _score_items(items, config["topics"], model)
        entries = _ranked_entries(scored_candidates, config["weights"], limits)
        meta = _build_meta(day, entries, collection, len(scored_candidates), unscored)
    finally:
        store.close()

    _write_day_folder(Path(outbox), folder, day, entries, meta)
    return _written_result(folder, collection.problems)


def http_fetchers(timeout: float = 30.0) -> dict[str, Callable[[str], Any]]:
    """Real fetchers for the command line: {"text": fetch_text, "json": fetch_json}. Both GET the
    url with urllib.request (header User-Agent: briefing/1, the given timeout) and decode the body
    as UTF-8; fetch_json also parses it as JSON. Creating them does no network access."""

    def fetch_text(url: str) -> str:
        request = urllib.request.Request(url, headers={"User-Agent": "briefing/1"})
        response = urllib.request.urlopen(request, timeout=timeout)
        try:
            return response.read().decode("utf-8")
        finally:
            close = getattr(response, "close", None)
            if close is not None:
                close()

    def fetch_json(url: str) -> dict[str, Any]:
        return json.loads(fetch_text(url))

    return {"text": fetch_text, "json": fetch_json}


def http_model(
    url: str = "http://127.0.0.1:9931/v1/chat/completions", timeout: float = 120.0
) -> Callable[[str], str]:
    """The real reader model for the command line: a function model(prompt) -> str that POSTs
    {"messages": [{"role": "user", "content": prompt}], "temperature": 0.2, "reasoning_effort": "low"} as JSON
    to an OpenAI-compatible chat endpoint and returns choices[0]["message"]["content"] of the reply.
    Low effort because scoring one item needs little thought: measured on 2026-12-29, the scores were the same as
    at the model's default effort, in 8 seconds instead of 35.
    Creating it does no network access."""

    def model(prompt: str) -> str:
        payload = json.dumps(
            {
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.2,
                "reasoning_effort": "low",
            }
        ).encode("utf-8")
        request = urllib.request.Request(
            url,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        response = urllib.request.urlopen(request, timeout=timeout)
        try:
            data = json.loads(response.read().decode("utf-8"))
        finally:
            close = getattr(response, "close", None)
            if close is not None:
                close()
        return data["choices"][0]["message"]["content"]

    return model
