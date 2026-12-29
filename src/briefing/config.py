"""The config file of a daily run: every problem named, defaults filled in.

A config file is a JSON object like this one:

    {"sources": [{"name": "arxiv-cl", "type": "arxiv", "categories": ["cs.CL"], "max_results": 25},
                 {"name": "hn-small", "type": "hn", "query": "small models"},
                 {"name": "blogs", "type": "rss", "feeds": ["https://lab.example/feed.xml"]}],
     "topics": ["small models", "tutoring"],
     "weights": {"small models": 2, "tutoring": 1},
     "limits": {"items": 10, "per_source": 3, "days": 1},
     "reading_list": "~/home-inbox/reading-list.jsonl",
     "speech": {"command": ["cpu-voice", "speak"]}}

"scoring": {"questions": 150, "interests": "~/apps/briefing/config/interests.md"} limits how many entries the model
is asked about in one run; the most promising by the keywords of that file go first (briefing/preselect.py).

Without "reading_list" there is no such section, and without "speech" there is no spoken edition.
"""

import json
import math
from pathlib import Path
from typing import Any, TypeGuard

from briefing.interests import InterestsError, parse_interests

SOURCE_TYPES = ("arxiv", "hn", "rss", "hf", "openalex")
LIMITS = {"items": (10, 1, 100), "per_source": (3, 1, 100), "days": (1, 1, 30)}  # default, lowest, highest
MOST_QUESTIONS = 5000
ORDER_NAMES = ("mean", "best topic")  # what they mean stands in briefing/rank.py
TOP_LEVEL_KEYS = ("sources", "topics", "weights", "limits", "reading_list", "speech", "scoring")
ARXIV_MAX_RESULTS = (50, 1, 2000)  # default, lowest, highest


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
    if source_type in ("hf", "openalex"):
        return [], set()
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
        problems.append(f"sources[{index}].type: must be one of {', '.join(SOURCE_TYPES)}")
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
    return [f"{key}: unknown key" for key in sorted(data) if key not in TOP_LEVEL_KEYS]


def _validate_reading_list(data: dict[str, Any]) -> list[str]:
    if "reading_list" not in data:
        return []
    value = data["reading_list"]
    if not _is_non_empty_string(value) or not value.startswith(("/", "~/")):
        return ['reading_list: must be a path that starts with "/" or "~/"']
    return []


def _validate_scoring(data: dict[str, Any]) -> list[str]:
    if "scoring" not in data:
        return []
    scoring = data["scoring"]
    if not isinstance(scoring, dict):
        return ["scoring: must be an object"]
    problems = []
    questions, interests = scoring.get("questions"), scoring.get("interests")
    if not _is_integer(questions) or not 1 <= questions <= MOST_QUESTIONS:
        problems.append(f"scoring.questions: must be an integer from 1 to {MOST_QUESTIONS}")
    if interests is not None and (
        not _is_non_empty_string(interests) or not interests.startswith(("/", "~/"))
    ):
        problems.append('scoring.interests: must be a path that starts with "/" or "~/"')
    if scoring.get("order", "mean") not in ORDER_NAMES:
        problems.append(f"scoring.order: must be one of {', '.join(ORDER_NAMES)}")
    problems.extend(
        f"scoring.{key}: unknown key"
        for key in sorted(scoring)
        if key not in ("questions", "interests", "order")
    )
    return problems


def _validate_speech(data: dict[str, Any]) -> list[str]:
    if "speech" not in data:
        return []
    speech = data["speech"]
    if not isinstance(speech, dict):
        return ["speech: must be an object"]
    problems = []
    if not _is_non_empty_string_list(speech.get("command")):
        problems.append("speech.command: must be a non-empty list of strings")
    problems.extend(f"speech.{key}: unknown key" for key in sorted(speech) if key != "command")
    return problems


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
           "sources[i].type: must be one of {', '.join(SOURCE_TYPES)}". When the type is missing or not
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
    5. "reading_list" (optional): 'reading_list: must be a path that starts with "/" or "~/"'.
    6. "speech" (optional). Not a dict: "speech: must be an object". Otherwise "command" is required:
       "speech.command: must be a non-empty list of strings"; then every other key, in alphabetical
       order: "speech.<key>: unknown key".
    7. "scoring" (optional). Not a dict: "scoring: must be an object". Otherwise "questions" is required:
       "scoring.questions: must be an integer from 1 to 5000"; "interests" is optional:
       'scoring.interests: must be a path that starts with "/" or "~/"'; "order" is optional:
       "scoring.order: must be one of mean, best topic"; then every other key, in alphabetical order:
       "scoring.<key>: unknown key".
    8. Every top-level key other than those in TOP_LEVEL_KEYS, in alphabetical order: "<key>: unknown key".
    """
    if not isinstance(data, dict):
        return ["config: must be an object"]

    problems = []
    problems.extend(_validate_sources(data))
    topic_problems, topics_had_problem = _validate_topics(data)
    problems.extend(topic_problems)
    problems.extend(_validate_weights(data, topics_had_problem))
    problems.extend(_validate_limits(data))
    problems.extend(_validate_reading_list(data))
    problems.extend(_validate_speech(data))
    problems.extend(_validate_scoring(data))
    problems.extend(_validate_top_level_keys(data))
    return problems


def limits_with_defaults(config: dict[str, Any]) -> dict[str, int]:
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
    result["limits"] = limits_with_defaults(data)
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
    Otherwise, when validate_config gives problems, raise ConfigError(problems). A keyword file that
    is named in "scoring" and cannot be read or understood is a problem as well.

    The returned dict equals the file's data, except that "limits" always holds all three keys
    (missing keys, or a missing "limits", take the defaults from LIMITS) and every arxiv source
    has "max_results" (default 50).
    """
    data = _parse_config_data(_read_config_text(path))
    problems = validate_config(data)
    if problems:
        raise ConfigError(problems)
    _check_keyword_file(data)
    return _with_config_defaults(data)


def _check_keyword_file(data: dict[str, Any]) -> None:
    path = data.get("scoring", {}).get("interests")
    if path is None:
        return
    try:
        parse_interests(Path(path).expanduser().read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as error:
        raise ConfigError([f"scoring.interests: cannot be read: {type(error).__name__}"]) from error
    except InterestsError as error:
        raise ConfigError([f"scoring.interests: {error}"]) from error
