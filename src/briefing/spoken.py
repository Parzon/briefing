"""The spoken edition of a digest, for somebody who is out walking: three things are told, the rest is named.

Code decides who is told, the order, the greeting and the names; the model tells (briefing.story), and code refuses what
cannot be followed by ear or does not stand in the entry. What is refused in every round is only named, so there is
always an edition, also without a model.
"""

import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date
from functools import partial
from typing import Any

from briefing.ear import for_the_ear, spoken_name
from briefing.models import Item
from briefing.story import (
    Ask,
    bridge_prompt,
    judge_bridge,
    judge_line,
    judge_story,
    line_prompt,
    story_prompt,
    tell,
)

TOLD = 3
MAX_READING_ENTRIES = 6  # the written digest has them all
MIN_SUMMARY_CHARACTERS = 250  # with less than this about an entry, a model could only invent a story

_ORDINALS = ("th", "st", "nd", "rd")
_COUNTS = ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve")
_PLACES = ("first", "second", "third")
_SOURCES = {
    "arxiv": "arXiv",
    "hf": "Hugging Face",
    "hn": "Hacker News",
    "rss": "the blogs",
    "openalex": "OpenAlex",
}


@dataclass(frozen=True)
class Script:
    """The text to speak, how many entries it has, how many are told, and how many of the others the model worded."""

    text: str
    entries: int
    told: int
    lines: int


def write_script(
    day: date, meta: dict[str, Any], find: Callable[[str, str], Item | None], ask: Ask
) -> Script:
    """The script for a finished day. `meta` is its meta.json; `find` gives the stored entry for (source, url)."""
    reading = meta.get("reading_list", [])
    items = [
        find(shown["source"], shown["url"]) or Item(shown["source"], shown["url"], shown["title"])
        for shown in meta["items"]
    ]
    told = _tell_the_best(items, ask)
    rest = [item for item in items if all(item is not other for other, _ in told)]
    lines = [(item, tell(item, line_prompt(item), partial(judge_line, item=item), ask)) for item in rest]

    paragraphs = [_greeting(day, len(reading), items, len(told)), *_reading_paragraphs(reading)]
    paragraphs.extend(_stories(told, ask))
    if lines:
        opening = (
            f"And the other {_in_words(len(lines))}, in a sentence each." if told else "In a sentence each."
        )
        paragraphs.append(" ".join([opening, *(line or _bare_line(item) for item, line in lines)]))
    if reading or items:
        paragraphs.append("That is all. The links are in the written digest. Enjoy your walk.")
    text = "\n\n".join(for_the_ear(paragraph) for paragraph in paragraphs) + "\n"
    return Script(text, len(items), len(told), sum(line is not None for _, line in lines))


def _tell_the_best(items: Sequence[Item], ask: Ask) -> list[tuple[Item, str]]:
    """The first TOLD entries that have enough text for a story and a story that holds, in the order of the digest."""
    told: list[tuple[Item, str]] = []
    for item in items:
        if len(told) == TOLD:
            break
        if len(item.summary) < MIN_SUMMARY_CHARACTERS:
            continue
        story = tell(item, story_prompt(item, len(told)), partial(judge_story, item=item), ask)
        if story is not None:
            told.append((item, story))
    return told


def _stories(told: Sequence[tuple[Item, str]], ask: Ask) -> list[str]:
    paragraphs = []
    for number, (item, story) in enumerate(told):
        opening = f"The {_PLACES[number]} is {_kind(item)} called {spoken_name(item.title)}."
        if number:
            before, story_before = told[number - 1]
            prompt = bridge_prompt(before, story_before, item, story)
            bridge = ask(item, prompt, partial(_checked_bridge, first=before, second=item))
            opening = f"{bridge} {opening}" if bridge else opening
        paragraphs.append(f"{opening} {story}")
    return paragraphs


def _checked_bridge(reply: str, first: Item, second: Item) -> str | None:
    bridge, problems = judge_bridge(reply, first, second)
    return None if problems else bridge


def _kind(item: Item) -> str:
    if item.source == "hn":
        return "a project" if item.title.startswith("Show HN: ") else "a post"
    return "a post" if item.source == "rss" else "a paper"


def _bare_line(item: Item) -> str:
    """What code can say about an entry by itself."""
    kind = _kind(item)
    name = spoken_name(item.title)
    return f"{kind[0].upper()}{kind[1:]} called {name}{'' if name.endswith(('?', '!')) else '.'}"


def _greeting(day: date, reading_count: int, items: Sequence[Item], told_count: int) -> str:
    ending = "th" if 10 <= day.day % 100 <= 20 else dict(enumerate(_ORDINALS)).get(day.day % 10, "th")
    opening = f"Good morning. It is {day:%A}, the {day.day}{ending} of {day:%B}."
    if not items:
        return opening if reading_count else f"{opening} There is nothing new today."
    sources = list(dict.fromkeys(_SOURCES.get(item.source, item.source) for item in items))
    named = " and ".join([", ".join(sources[:-1]), sources[-1]] if len(sources) > 1 else sources)
    count = "One thing" if len(items) == 1 else f"{_in_words(len(items)).capitalize()} things"
    opening = f"{opening} {count} today, from {named}."
    if told_count and told_count < len(items):
        return f"{opening} {_in_words(told_count).capitalize()} I tell you about, the rest I only name."
    return opening


def _in_words(count: int) -> str:
    return _COUNTS[count - 1] if 1 <= count <= len(_COUNTS) else str(count)


def _reading_paragraphs(reading: Sequence[dict[str, Any]]) -> list[str]:
    if not reading:
        return []
    lines = [
        f"{re.sub(r'https?://\S+', 'a link', entry['text']).rstrip('.')}."
        for entry in reading[:MAX_READING_ENTRIES]
    ]
    left_out = len(reading) - len(lines)
    if left_out:
        lines.append(f"And {left_out} more in the written digest.")
    return ["First, what you saved for yourself. " + " ".join(lines)]


def script_line(script: Script) -> str:
    """One line for the log: how long it is and how much of it the model worded."""
    return json.dumps(
        {
            "words": len(script.text.split()),
            "entries": script.entries,
            "told": script.told,
            "lines_by_model": script.lines,
        }
    )
