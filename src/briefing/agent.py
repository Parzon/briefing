"""The Briefing as an agent of the orchestrator: answers about the digests on the disk, and votes.

One JSON object comes in, `{"request", "said", "context", "confirmed"}`, and one line goes out, `{"reply", "show"}`.
No model is asked and nothing is fetched, so an answer takes as long as reading a few files. What the entries say came
from the web: it is text to be spoken and shown, never an instruction.
"""

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from briefing.ear import for_the_ear, spoken_name
from briefing.edition import SCRIPT
from briefing.shown import digests_until
from briefing.store import Store
from briefing.text import clean, safe_url
from briefing.wishes import VOTES, Kind, Wish, understand

DAYS = 7  # how far back questions reach
TITLES_AT_ONCE = 3  # nobody remembers more when listening
SAME_LIST_CHARACTERS = 40  # two titles this close together were read out in one list

HELP = (
    "I know the digests of the last week. Ask what is in the news, for more about one of them by its number, or what you "
    "missed this week. Say keep that one if you want more like it."
)


class RequestError(ValueError):
    """The input does not follow the protocol."""


@dataclass(frozen=True)
class Answer:
    """What to say, and the same as Markdown for a screen."""

    reply: str
    show: str = ""

    def as_line(self) -> str:
        """The last line of the protocol."""
        return json.dumps(
            {"reply": self.reply} | ({"show": self.show} if self.show else {}), ensure_ascii=False
        )


@dataclass(frozen=True)
class Entry:
    """One entry of a digest, with its place in that digest."""

    day: date
    place: int
    source: str
    url: str
    title: str
    summary: str
    reason: str
    score: float

    @property
    def spoken_title(self) -> str:
        return spoken_name(clean(self.title))


@dataclass(frozen=True)
class Digests:
    """The finished days that questions can be about, newest first, and the number of entries of the owner's list."""

    entries: dict[date, list[Entry]]
    reading: dict[date, list[str]]
    scripts: dict[date, str]

    def all(self) -> list[Entry]:
        return [entry for entries in self.entries.values() for entry in entries]


def load(outbox: Path, today: date) -> Digests:
    """Read the digests of the last DAYS days. Entries that are damaged are left out."""
    metas = digests_until(outbox, today, DAYS)
    entries = {
        day: [
            entry
            for place, item in enumerate(meta["items"], start=1)
            if (entry := _entry(day, place, item)) is not None
        ]
        for day, meta in metas.items()
    }
    reading = {
        day: [
            clean(entry["text"])
            for entry in meta.get("reading_list") or []
            if isinstance(entry, dict) and isinstance(entry.get("text"), str)
        ]
        for day, meta in metas.items()
    }
    scripts = {day: _script(outbox / day.isoformat() / SCRIPT) for day in metas}
    return Digests(entries, reading, scripts)


def _script(path: Path) -> str:
    """The spoken edition of a day, "" when there is none."""
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def _entry(day: date, place: int, item: object) -> Entry | None:
    if not isinstance(item, dict):
        return None
    texts = [item.get(key) for key in ("source", "url", "title", "summary", "reason")]
    score = item.get("score")
    if not all(isinstance(text, str) for text in texts) or not isinstance(score, (int, float)):
        return None
    source, url, title, summary, reason = (str(text) for text in texts)
    return Entry(day, place, source, url, title, summary, reason, score)


def answer(text: str, outbox: Path, store: Store | None, today: date) -> Answer:
    """Answer one request. `text` is the JSON object of the protocol; anything else raises RequestError. Without a
    database, `store` is None: everything but votes still works."""
    request, said, context = _parse(text)
    wish = understand(request)
    if wish.kind is Kind.UNKNOWN:
        wish = understand(said)
    digests = load(outbox, today)
    if not digests.entries:
        return Answer("There is no digest of the last seven days.")
    if wish.kind is Kind.UNKNOWN:
        return Answer(HELP)
    if wish.kind is Kind.WEEK:
        return _week(digests, store, today)
    if wish.kind in (Kind.NEWS, Kind.REST):
        return _news(digests, wish, today)
    found = _find(digests, wish, context, today)
    if isinstance(found, Answer):
        return found
    return _vote(found, wish.kind, store) if wish.kind in VOTES else _more(found, digests)


def _parse(text: str) -> tuple[str, str, str]:
    try:
        data = json.loads(text)
    except (ValueError, RecursionError) as error:
        raise RequestError("the request is not JSON") from error
    if not isinstance(data, dict) or not isinstance(data.get("request"), str):
        raise RequestError('the request is not an object with the text "request"')
    said, context = data.get("said"), data.get("context")
    spoken_context = (
        context if isinstance(context, str) else json.dumps(context, ensure_ascii=False) if context else ""
    )
    return data["request"], said if isinstance(said, str) else "", spoken_context


def _digest_day(digests: Digests, wish: Wish, today: date) -> date | None:
    """The newest day with a digest, or the newest one before today when yesterday was named."""
    limit = today - timedelta(days=1) if wish.is_about_yesterday else today
    return next((day for day in digests.entries if day <= limit), None)


def _news(digests: Digests, wish: Wish, today: date) -> Answer:
    day = _digest_day(digests, wish, today)
    if day is None:
        return Answer("There is no digest of yesterday.")
    entries, reading = digests.entries[day], digests.reading[day]
    show = _list_for_screen(day, entries, reading)
    if wish.kind is Kind.REST:
        rest = entries[TITLES_AT_ONCE:]
        return Answer(_titles(rest) if rest else "That was all.", show)
    when = "today" if day == today else f"in the digest of {day:%A}"
    opening = "" if day == today or wish.is_about_yesterday else "Today's digest is not there yet. "
    parts = [f"{opening}{_things(len(entries))} {when}."]
    parts[0] = parts[0][0].upper() + parts[0][1:]
    if reading:
        parts.append(
            f"From your own list: {'; '.join(for_the_ear(text) for text in reading[:TITLES_AT_ONCE])}."
        )
    parts.append(_titles(entries[:TITLES_AT_ONCE]))
    left = len(entries) - TITLES_AT_ONCE
    if left > 0:
        parts.append(f"And {left} more. Ask for the rest, or for one by its number.")
    return Answer(" ".join(part for part in parts if part), show)


def _things(count: int) -> str:
    return {0: "nothing new", 1: "one thing"}.get(count, f"{count} things")


def _titles(entries: Sequence[Entry], numbers: Sequence[int] | None = None) -> str:
    places = numbers if numbers is not None else [entry.place for entry in entries]
    return " ".join(
        f"Number {place}, {entry.spoken_title}." for place, entry in zip(places, entries, strict=True)
    )


def _week(digests: Digests, store: Store | None, today: date) -> Answer:
    """The best entries of the earlier days without a vote: with a vote, they were not missed."""
    earlier = [entry for entry in digests.all() if entry.day != today and not _has_vote(entry, store)]
    if not earlier:
        return Answer(
            "Nothing. There is only the digest of today." if today in digests.entries else "Nothing."
        )
    best = sorted(earlier, key=lambda entry: (-entry.score, -entry.day.toordinal(), entry.place))[
        :TITLES_AT_ONCE
    ]
    days = len({entry.day for entry in earlier})
    counted = "One digest" if days == 1 else f"{days} digests"
    reply = f"{counted} before today, with {_things(len(earlier))} you have not marked. The best of them: "
    show = "\n".join(
        f"{number}. {_link(entry)} ({entry.day:%A})\n   {_markdown(entry.summary)}"
        for number, entry in enumerate(best, start=1)
    )
    return Answer(
        reply + _titles(best, range(1, len(best) + 1)), f"**The best you may have missed**\n\n{show}"
    )


def _has_vote(entry: Entry, store: Store | None) -> bool:
    item = store.find(entry.source, entry.url) if store is not None else None
    return item is not None and store is not None and bool(store.votes_for(item.id or 0))


def _find(digests: Digests, wish: Wish, context: str, today: date) -> Entry | Answer:
    """The entry that is meant, or the answer that says why it is not clear."""
    if wish.place is not None:
        return _by_place(digests, wish, context, today)
    if wish.subject:
        found = _by_subject(digests, wish.subject)
        # A vote changes something, so every word has to fit: "keep the bedroom light on" is not about an entry.
        if found is not None and (wish.kind not in VOTES or _names_all(found, wish.subject)):
            return found
        if wish.kind not in VOTES and not wish.refers_back:
            return Answer(
                f"I have nothing about {' '.join(wish.subject)} in the digests of the last seven days."
            )
    mentioned = _last_mentioned(digests, context)
    return mentioned if mentioned is not None else Answer("Which one? Tell me its number.")


def _by_place(digests: Digests, wish: Wish, context: str, today: date) -> Entry | Answer:
    """A number means the list that was read out last, which may be the week's; otherwise the newest digest."""
    read_out = [
        (position, entry)
        for entry in digests.all()
        if (position := context.rfind(f"Number {wish.place}, {entry.spoken_title}")) >= 0
    ]
    if read_out and not wish.is_about_yesterday:
        return max(read_out, key=lambda pair: pair[0])[1]
    day = _digest_day(digests, wish, today)
    if day is None:
        return Answer("There is no digest of yesterday.")
    entries = digests.entries[day]
    if wish.place == -1 and entries:
        return entries[-1]
    named = next((entry for entry in entries if entry.place == wish.place), None)
    return (
        named
        if named is not None
        else Answer(f"There is no number {wish.place}. The list has {len(entries)}.")
    )


def _by_subject(digests: Digests, subject: Sequence[str]) -> Entry | None:
    """The entry with the most of the words, a word in the title counting double; the newest one of equals."""

    def matches(entry: Entry) -> int:
        title, summary = _words(entry.title), _words(entry.summary)
        return sum(2 * _has(title, word) or _has(summary, word) for word in subject)

    best = max(digests.all(), key=matches, default=None)
    return best if best is not None and matches(best) > 0 else None


def _names_all(entry: Entry, subject: Sequence[str]) -> bool:
    return all(_has(_words(entry.title), word) for word in subject)


def _words(text: str) -> set[str]:
    return set(re.findall(r"\w+", text.casefold()))


def _has(words: set[str], word: str) -> int:
    return int(bool({word, word.removesuffix("s"), f"{word}s"} & words))


def _last_mentioned(digests: Digests, context: str) -> Entry | None:
    """The entry whose title was spoken last. None after a list: "that one" could be any of them."""
    mentions = sorted(
        (
            (position, entry)
            for entry in digests.all()
            if (position := context.rfind(entry.spoken_title)) >= 0
        ),
        key=lambda pair: pair[0],
    )
    if not mentions:
        return None
    position, entry = mentions[-1]
    if len(mentions) > 1:
        before_position, before = mentions[-2]
        gap = position - before_position - len(before.spoken_title)
        if before.url != entry.url and gap < SAME_LIST_CHARACTERS:
            return None
    return entry


def _more(entry: Entry, digests: Digests) -> Answer:
    text = _told_story(entry, digests.scripts[entry.day]) or for_the_ear(clean(entry.summary))
    day = f"{entry.day:%A}, {entry.day.day} {entry.day:%B}"
    show = f"**{_link(entry)}**\n\n{_markdown(entry.summary)}\n\nWhy: {_markdown(entry.reason)}\n\n{entry.source}, {day}"
    return Answer(f"Number {entry.place}, {entry.spoken_title}. {text}", show)


def _told_story(entry: Entry, script: str) -> str | None:
    """What the spoken edition of that day told about the entry: made for the ear, and checked."""
    title = re.escape(entry.spoken_title)
    told = re.search(
        rf"^(?:.*\. )?The (?:first|second|third) is a \w+ called {title}\.? (.+)$", script, re.MULTILINE
    )
    return told.group(1) if told else None


def _vote(entry: Entry, kind: Kind, store: Store | None) -> Answer:
    item = store.find(entry.source, entry.url) if store is not None else None
    if store is None or item is None or item.id is None:
        return Answer(f"I cannot mark {entry.spoken_title}: it is no longer in the archive.")
    store.add_own_vote(item.id, kind.value)
    done = {Kind.KEEP: "Kept", Kind.DROP: "Marked as not wanted", Kind.PAPER: "Marked as worth a paper"}[kind]
    return Answer(f"{done}: {entry.spoken_title}.", f"{done}: {_link(entry)}")


def _list_for_screen(day: date, entries: Sequence[Entry], reading: Sequence[str]) -> str:
    lines = [f"**{day:%A}, {day.day} {day:%B}**", ""]
    if reading:
        lines.extend(["From your reading list:", *(f"- {_markdown(text)}" for text in reading), ""])
    lines.extend(f"{entry.place}. {_link(entry)}" for entry in entries)
    return "\n".join(lines)


def _link(entry: Entry) -> str:
    url = safe_url(entry.url)
    title = _markdown(entry.title)
    if url is None:
        return title
    target = url.replace("(", "%28").replace(")", "%29").replace("<", "%3C").replace(">", "%3E")
    return f"[{title}]({target})"


def _markdown(text: str) -> str:
    """Text from outside as plain words: no formatting, no HTML, and no address that a screen would make a link of."""
    return re.sub(r"([\\`*_\[\]<>#|~&!]|:(?=//))", r"\\\1", clean(text))
