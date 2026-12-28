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
from datetime import datetime, time as _time, timedelta, timezone
from pathlib import Path

EXIT_OK = 0
EXIT_ALL_FAILED = 1
EXIT_CONFIG = 2
EXIT_PARTIAL = 3
EXIT_ALREADY_WRITTEN = 4

SOURCE_TYPES = ("arxiv", "hn", "rss")
LIMITS = {"items": (10, 1, 100), "per_source": (3, 1, 100), "days": (1, 1, 30)}   # default, lowest, highest
ARXIV_MAX_RESULTS = (50, 1, 2000)                                                  # default, lowest, highest
ARXIV_INTERVAL = 3.0      # seconds between two arXiv requests


class ConfigError(ValueError):
    """A config that cannot be used. `problems` is the list of problem strings and
    str(error) is those strings joined with "; "."""

    def __init__(self, problems: list):
        super().__init__("; ".join(problems))
        self.problems = list(problems)


def validate_config(data) -> list:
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

    def is_non_empty_string(value):
        return isinstance(value, str) and value != ""

    def is_non_empty_string_list(value):
        return (
            isinstance(value, list)
            and len(value) > 0
            and all(is_non_empty_string(item) for item in value)
        )

    def is_integer(value):
        return isinstance(value, int) and not isinstance(value, bool)

    def is_number(value):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return False
        return math.isfinite(value)

    # 1. sources
    if "sources" not in data:
        problems.append("sources: missing")
    elif not isinstance(data["sources"], list) or not data["sources"]:
        problems.append("sources: must be a non-empty list")
    else:
        seen_names = set()
        for i, element in enumerate(data["sources"]):
            if not isinstance(element, dict):
                problems.append(f"sources[{i}]: must be an object")
                continue
            # name
            if "name" not in element:
                problems.append(f"sources[{i}].name: missing")
            elif not is_non_empty_string(element["name"]):
                problems.append(f"sources[{i}].name: must be a non-empty string")
            elif element["name"] in seen_names:
                problems.append(f"sources[{i}].name: duplicate")
            else:
                seen_names.add(element["name"])
            # type
            if "type" not in element:
                problems.append(f"sources[{i}].type: missing")
                continue
            source_type = element["type"]
            if source_type not in SOURCE_TYPES:
                problems.append(
                    f"sources[{i}].type: must be one of arxiv, hn, rss"
                )
                continue
            allowed = {"name", "type"}
            if source_type == "arxiv":
                allowed |= {"categories", "max_results"}
                if "categories" not in element:
                    problems.append(f"sources[{i}].categories: missing")
                elif not is_non_empty_string_list(element["categories"]):
                    problems.append(
                        f"sources[{i}].categories: must be a non-empty list of strings"
                    )
                if "max_results" in element:
                    value = element["max_results"]
                    if not is_integer(value) or not 1 <= value <= 2000:
                        problems.append(
                            f"sources[{i}].max_results: must be an integer from 1 to 2000"
                        )
            elif source_type == "hn":
                allowed |= {"query"}
                if "query" not in element:
                    problems.append(f"sources[{i}].query: missing")
                elif not is_non_empty_string(element["query"]):
                    problems.append(
                        f"sources[{i}].query: must be a non-empty string"
                    )
            elif source_type == "rss":
                allowed |= {"feeds"}
                if "feeds" not in element:
                    problems.append(f"sources[{i}].feeds: missing")
                elif not is_non_empty_string_list(element["feeds"]):
                    problems.append(
                        f"sources[{i}].feeds: must be a non-empty list of strings"
                    )
                else:
                    for j, feed in enumerate(element["feeds"]):
                        if not feed.startswith(("http://", "https://")):
                            problems.append(
                                f"sources[{i}].feeds[{j}]: must start with http:// or https://"
                            )
            for key in sorted(element.keys()):
                if key not in allowed:
                    problems.append(f"sources[{i}].{key}: unknown key")

    # 2. topics
    topics_had_problem = False
    if "topics" not in data:
        problems.append("topics: missing")
        topics_had_problem = True
    elif not is_non_empty_string_list(data["topics"]):
        problems.append("topics: must be a non-empty list of strings")
        topics_had_problem = True
    else:
        seen_topics = set()
        for j, topic in enumerate(data["topics"]):
            if topic in seen_topics:
                problems.append(f"topics[{j}]: duplicate")
                topics_had_problem = True
            else:
                seen_topics.add(topic)

    # 3. weights
    if "weights" not in data:
        problems.append("weights: missing")
    elif not isinstance(data["weights"], dict):
        problems.append("weights: must be an object")
    else:
        weights = data["weights"]
        for key, value in weights.items():
            if not is_number(value) or value < 0:
                problems.append(f"weights.{key}: must be a number >= 0")
        if not topics_had_problem:
            topics_list = data["topics"]
            for key in weights:
                if key not in topics_list:
                    problems.append(f"weights.{key}: not a topic")
            for topic in topics_list:
                if topic not in weights:
                    problems.append(f"weights.{topic}: missing")

    # 4. limits
    if "limits" in data:
        if not isinstance(data["limits"], dict):
            problems.append("limits: must be an object")
        else:
            limits = data["limits"]
            for key in ("items", "per_source", "days"):
                if key in limits:
                    _, lowest, highest = LIMITS[key]
                    value = limits[key]
                    if not is_integer(value) or not lowest <= value <= highest:
                        problems.append(
                            f"limits.{key}: must be an integer from {lowest} to {highest}"
                        )
            for key in sorted(limits.keys()):
                if key not in LIMITS:
                    problems.append(f"limits.{key}: unknown key")

    # 5. top-level unknown keys
    for key in sorted(data.keys()):
        if key not in ("sources", "topics", "weights", "limits"):
            problems.append(f"{key}: unknown key")

    return problems


def load_config(path) -> dict:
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
    try:
        raw = Path(path).read_bytes()
    except OSError:
        raise ConfigError(["config: cannot read file"]) from None
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise ConfigError(["config: not valid JSON"]) from None
    try:
        data = json.loads(text)
    except ValueError:
        raise ConfigError(["config: not valid JSON"]) from None
    problems = validate_config(data)
    if problems:
        raise ConfigError(problems)
    result = dict(data)
    limits = {key: spec[0] for key, spec in LIMITS.items()}
    if isinstance(data.get("limits"), dict):
        limits.update(data["limits"])
    result["limits"] = limits
    sources = []
    for source in data["sources"]:
        copied = dict(source)
        if copied.get("type") == "arxiv" and "max_results" not in copied:
            copied["max_results"] = ARXIV_MAX_RESULTS[0]
        sources.append(copied)
    result["sources"] = sources
    return result


def run(config: dict, day, *, db_path, outbox, fetchers: dict, model, force: bool = False,
        sleep=time.sleep, clock=time.monotonic) -> dict:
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
       `day`; then briefing.dedupe.dedupe on them, keeping their order.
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
                       "items": [the url of each entry, in digest order],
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
    from briefing import collect as collect_module
    from briefing import dedupe as dedupe_module
    from briefing import email_render
    from briefing import rank as rank_module
    from briefing import reader
    from briefing.ratelimit import RateLimiter
    from briefing.store import Store

    day_str = day.isoformat()
    folder = Path(outbox) / day_str
    if not force and (folder / "meta.json").exists():
        return {
            "status": "skipped",
            "exit_code": EXIT_ALREADY_WRITTEN,
            "folder": str(folder),
            "problems": [],
        }

    store = Store(db_path)
    try:
        limiter = RateLimiter(ARXIV_INTERVAL, clock=clock, sleep=sleep)
        outcomes = {}
        problems = []
        down_count = 0
        sources = config["sources"]
        for source in sources:
            name = source["name"]
            source_type = source["type"]
            if source_type == "arxiv":
                try:
                    outcome = collect_module.collect_arxiv(
                        source["categories"],
                        fetchers["text"],
                        limiter,
                        store,
                        max_results=source.get("max_results", ARXIV_MAX_RESULTS[0]),
                    )
                except Exception as exc:
                    outcome = f"error: {type(exc).__name__}"
                    problems.append(f"{name}: error: {type(exc).__name__}")
                    down_count += 1
                outcomes[name] = outcome
            elif source_type == "hn":
                try:
                    outcome = collect_module.collect_hn(
                        source["query"],
                        fetchers["json"],
                        store,
                        attempts=3,
                        delay=1.0,
                        sleep=sleep,
                    )
                except Exception as exc:
                    outcome = f"error: {type(exc).__name__}"
                    problems.append(f"{name}: error: {type(exc).__name__}")
                    down_count += 1
                outcomes[name] = outcome
            elif source_type == "rss":
                outcome = collect_module.collect_feeds(
                    source["feeds"], fetchers["text"], store
                )
                outcomes[name] = outcome
                failed_feeds = 0
                for feed_url in source["feeds"]:
                    value = outcome.get(feed_url)
                    if isinstance(value, str):
                        failed_feeds += 1
                        problems.append(f"{name}: {feed_url}: {value}")
                if source["feeds"] and failed_feeds == len(source["feeds"]):
                    down_count += 1

        if sources and down_count == len(sources):
            return {
                "status": "failed",
                "exit_code": EXIT_ALL_FAILED,
                "folder": None,
                "problems": problems,
            }

        limits = {key: spec[0] for key, spec in LIMITS.items()}
        if isinstance(config.get("limits"), dict):
            limits.update(config["limits"])
        start_date = day - timedelta(days=limits["days"] - 1)
        start = datetime.combine(start_date, _time.min, tzinfo=timezone.utc)
        end = datetime.combine(day + timedelta(days=1), _time.min, tzinfo=timezone.utc)
        items = [
            item
            for item in store.since(start)
            if item.published is not None and item.published < end
        ]
        items = dedupe_module.dedupe(items)

        topics = config["topics"]
        scored_candidates = []
        unscored = 0
        for item in items:
            try:
                reply = model(reader.build_prompt(item, topics))
            except Exception:
                unscored += 1
                continue
            parsed = reader.parse_reply(reply, topics)
            if parsed is None:
                unscored += 1
                continue
            scored_candidates.append(
                {
                    "item": item,
                    "scores": parsed["scores"],
                    "summary": parsed["summary"],
                    "reason": parsed["reason"],
                }
            )

        by_id = {id(candidate["item"]): candidate for candidate in scored_candidates}
        ranked = rank_module.rank(
            [{"item": candidate["item"], "scores": candidate["scores"]} for candidate in scored_candidates],
            config["weights"],
            limit=limits["items"],
            per_source=limits["per_source"],
        )
        entries = []
        for ranked_entry in ranked:
            candidate = by_id[id(ranked_entry["item"])]
            entries.append(
                {
                    "item": ranked_entry["item"],
                    "summary": candidate["summary"],
                    "reason": candidate["reason"],
                    "score": ranked_entry["score"],
                }
            )

        meta = {
            "date": day_str,
            "subject": email_render.subject(day, len(entries)),
            "items": [entry["item"].url for entry in entries],
            "sources": outcomes,
            "problems": problems,
            "scored": len(scored_candidates),
            "unscored": unscored,
        }
    finally:
        store.close()

    outbox_path = Path(outbox)
    tmp_folder = outbox_path / f"{day_str}.tmp"
    outbox_path.mkdir(parents=True, exist_ok=True)
    if tmp_folder.is_dir() and not tmp_folder.is_symlink():
        shutil.rmtree(tmp_folder)
    elif tmp_folder.exists() or tmp_folder.is_symlink():
        tmp_folder.unlink()
    tmp_folder.mkdir(parents=True)
    (tmp_folder / "digest.txt").write_text(email_render.render_text(entries, day), encoding="utf-8")
    (tmp_folder / "digest.html").write_text(email_render.render_html(entries, day), encoding="utf-8")
    (tmp_folder / "meta.json").write_text(
        json.dumps(meta, indent=2) + "\n", encoding="utf-8"
    )
    if folder.is_dir() and not folder.is_symlink():
        shutil.rmtree(folder)
    elif folder.exists() or folder.is_symlink():
        folder.unlink()
    tmp_folder.rename(folder)

    return {
        "status": "written",
        "exit_code": EXIT_PARTIAL if problems else EXIT_OK,
        "folder": str(folder),
        "problems": problems,
    }


def http_fetchers(timeout: float = 30.0) -> dict:
    """Real fetchers for the command line: {"text": fetch_text, "json": fetch_json}. Both GET the
    url with urllib.request (header User-Agent: briefing/1, the given timeout) and decode the body
    as UTF-8; fetch_json also parses it as JSON. Creating them does no network access."""

    def fetch_text(url):
        request = urllib.request.Request(url, headers={"User-Agent": "briefing/1"})
        response = urllib.request.urlopen(request, timeout=timeout)
        try:
            return response.read().decode("utf-8")
        finally:
            close = getattr(response, "close", None)
            if close is not None:
                close()

    def fetch_json(url):
        return json.loads(fetch_text(url))

    return {"text": fetch_text, "json": fetch_json}


def http_model(url: str = "http://127.0.0.1:9931/v1/chat/completions", timeout: float = 120.0):
    """The real reader model for the command line: a function model(prompt) -> str that POSTs
    {"messages": [{"role": "user", "content": prompt}], "temperature": 0} as JSON to an
    OpenAI-compatible chat endpoint and returns choices[0]["message"]["content"] of the reply.
    Creating it does no network access."""

    def model(prompt):
        payload = json.dumps(
            {"messages": [{"role": "user", "content": prompt}], "temperature": 0}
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
