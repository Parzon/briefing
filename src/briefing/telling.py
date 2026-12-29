"""What the agent says: the news of a day or a week, one entry, a vote.

An answer gives what there is. When the wanted thing is missing it tells the nearest one at once and says which it is; it
never explains how to ask. The first two sentences have to hold it, because a voice says no more than two.
"""

import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta

from briefing.ear import for_the_ear, in_words, without_tag
from briefing.finding import read_out_last
from briefing.library import DAYS, Digests, Entry, day_name, newest_day, wanted_day
from briefing.material import material
from briefing.models import Item
from briefing.store import Store
from briefing.text import clean, safe_url
from briefing.wishes import Kind, Wish

TITLES_AT_ONCE = 3  # nobody remembers more when listening

HELP = (
    "I have the news of this morning and of the last week. I can tell you more about each of them, keep the ones you "
    "like, and say what you missed."
)


@dataclass(frozen=True)
class Answer:
    """What to say, the same as Markdown for a screen, and what a model may answer further questions from."""

    reply: str
    show: str = ""
    material: str = ""
    not_mine: bool = False  # nothing was done or looked up: somebody else should be asked

    def as_line(self) -> str:
        """The last line of the protocol."""
        texts = {"reply": self.reply, "show": self.show, "material": self.material}
        fields: dict[str, str | bool] = {
            name: text for name, text in texts.items() if text or name == "reply"
        }
        if self.not_mine:
            fields["not_mine"] = True
        return json.dumps(fields, ensure_ascii=False)


NOT_MINE = Answer("That is not one for the news.", not_mine=True)


def news(digests: Digests, wish: Wish, store: Store | None, today: date) -> Answer:
    """The news of the wanted day. When there is none, the nearest digest is told at once, and which one it is."""
    wanted = wanted_day(wish, today)
    day = newest_day(digests, wanted)
    entries, reading = digests.entries[day], digests.reading[day]
    count = _things(len(entries))
    if day == wanted:
        opening = (
            f"{count} {day_name(day, today)}" if day == today else f"{count} from {day_name(day, today)}"
        )
    else:
        nothing = (
            "Today's news is not there yet" if wanted == today else f"Nothing from {day_name(wanted, today)}"
        )
        opening = f"{nothing}, so here is the news of {day_name(day, today)}"
    return Answer(_titles_told(opening, entries, reading), _list_for_screen(day, entries, reading, store))


def _rest(digests: Digests, wish: Wish, store: Store | None, today: date) -> Answer:
    day = newest_day(digests, wanted_day(wish, today))
    rest = digests.entries[day][TITLES_AT_ONCE:]
    if not rest:
        return Answer("That was all of it.")
    # a long list in two sentences, so that a voice says both
    half = len(rest) if len(rest) <= TITLES_AT_ONCE else (len(rest) + 1) // 2
    parts = [rest[:half], rest[half:]]
    reply = " ".join(f"{_numbered(part)}." for part in parts if part)
    return Answer(reply, _list_for_screen(day, digests.entries[day], digests.reading[day], store))


def _titles_told(opening: str, entries: Sequence[Entry], reading: Sequence[str] = ()) -> str:
    """The first entries with a few words each in the first sentence, what is left in the second, because a voice says no
    more than two. The others are counted; without any words on the first ones they are named, so that there is something
    to choose from."""
    first = opening[0].upper() + opening[1:]
    if entries:
        first += f": {_numbered(entries[:TITLES_AT_ONCE])}"
    others = entries[TITLES_AT_ONCE:]
    own = (
        f"from your own list {_joined([for_the_ear(text).rstrip('?!.') for text in reading[:TITLES_AT_ONCE]])}"
        if reading
        else ""
    )
    if any(entry.gist for entry in entries[:TITLES_AT_ONCE]):
        second = [f"{in_words(len(others))} more"] if others else []
        second += [own] if own else []
        return f"{first}. And {', and '.join(second)}." if second else f"{first}."
    second = [_joined([entry.spoken_title.rstrip("?!.") for entry in others])] if others else []
    second += [own] if own else []
    return f"{first}. Then {', and '.join(second)}." if second else f"{first}."


def _numbered(entries: Sequence[Entry], first: int | None = None) -> str:
    """The titles with their places, or counted from `first` for a list from several days, and a few words on each."""
    return "; ".join(
        f"Number {entry.place if first is None else first + offset}, {entry.spoken_title.rstrip('?!.')}"
        + (f", {entry.gist}" if entry.gist else "")
        for offset, entry in enumerate(entries)
    )


def _things(count: int) -> str:
    return {0: "nothing new", 1: "one thing"}.get(count, f"{count} things")


def _week(digests: Digests, wish: Wish, store: Store | None, today: date) -> Answer:
    """The best of the last DAYS days, today's too. With one digest only, that one is told."""
    days = list(digests.entries)
    if _is_all_old(digests, today):
        return news(digests, wish, store, today)
    if len(days) == 1:
        only = digests.entries[days[0]]
        opening = (
            f"Only {day_name(days[0], today)}'s so far"
            if days[0] == today
            else f"Only {day_name(days[0], today)}'s"
        )
        return Answer(
            _titles_told(opening, only, digests.reading[days[0]]),
            _list_for_screen(days[0], only, digests.reading[days[0]], store),
        )
    entries = digests.all()
    return _best_of(
        entries, f"{_things(len(entries))} in {len(days)} digests this week, the best", "The best of the week"
    )


def _missed(digests: Digests, wish: Wish, store: Store | None, today: date) -> Answer:
    """The best entries of the earlier days without a vote: with a vote, they were not missed. When there are none, the
    news of today is told, because that is what is left."""
    if _is_all_old(digests, today):
        return news(digests, wish, store, today)
    earlier = [entry for entry in digests.all() if entry.day != today]
    missed = [entry for entry in earlier if not _has_vote(entry, store)]
    if missed:
        opening = f"{_things(len(missed))} from before today that you have not marked, the best"
        return _best_of(missed, opening, "The best you may have missed")
    if today not in digests.entries or not digests.entries[today]:
        return _week(digests, wish, store, today)
    opening = (
        "You have marked everything from before today, so here is today" if earlier else "Only today's so far"
    )
    entries = digests.entries[today]
    return Answer(
        _titles_told(opening, entries, digests.reading[today]),
        _list_for_screen(today, entries, digests.reading[today], store),
    )


def _is_all_old(digests: Digests, today: date) -> bool:
    return today - next(iter(digests.entries)) >= timedelta(days=DAYS)


def _best_of(entries: Sequence[Entry], opening: str, heading: str) -> Answer:
    best = sorted(entries, key=lambda entry: (-entry.score, -entry.day.toordinal(), entry.place))[
        :TITLES_AT_ONCE
    ]
    show = "\n".join(
        f"{number}. {_link(entry)} ({entry.day:%A})\n   {_markdown(entry.summary)}"
        for number, entry in enumerate(best, start=1)
    )
    reply = f"{opening[0].upper()}{opening[1:]}: {_numbered(best, first=1)}."
    return Answer(reply, f"**{heading}**\n\n{show}")


def _help(digests: Digests, wish: Wish, store: Store | None, today: date) -> Answer:
    return Answer(HELP)


LISTS: dict[Kind, Callable[[Digests, Wish, Store | None, date], Answer]] = {
    Kind.NEWS: news,
    Kind.UNKNOWN: news,
    Kind.REST: _rest,
    Kind.WEEK: _week,
    Kind.MISSED: _missed,
    Kind.HELP: _help,
}
"""The wishes that are answered without looking for one entry."""


def _has_vote(entry: Entry, store: Store | None) -> bool:
    item = store.find(entry.source, entry.url) if store is not None else None
    return item is not None and store is not None and bool(store.votes_for(item.id or 0))


def more(entry: Entry, digests: Digests, store: Store | None) -> Answer:
    return _with_material(_told(entry, digests, _stored(entry, store)), entry, store)


def _told(entry: Entry, digests: Digests, item: Item | None) -> Answer:
    if item is not None and not item.summary:
        # the summary in the digest is then a model's guess from the title, so it is not passed on as knowledge
        title = for_the_ear(without_tag(clean(entry.title))).rstrip(".")
        known = (
            "Only this title is known."
            if title == entry.spoken_title
            else f"Only its title is known: {title}."
        )
        reply = f"Number {entry.place}, {entry.spoken_title}. {known} The link has the rest."
        return Answer(reply, f"**{_link(entry)}**\n\nOnly the title is known.")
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


def vote(entry: Entry, kind: Kind, store: Store | None) -> Answer:
    item = _stored(entry, store)
    if store is None or item is None or item.id is None:
        return Answer(f"I cannot mark {entry.spoken_title}: it is no longer in the archive.")
    store.add_own_vote(item.id, kind.value)
    done = {Kind.KEEP: "Kept", Kind.DROP: "Marked as not wanted", Kind.PAPER: "Marked as worth a paper"}[kind]
    return _with_material(Answer(f"{done}: {entry.spoken_title}.", f"{done}: {_link(entry)}"), entry, store)


def which_one(digests: Digests, context: str, today: date) -> Answer:
    """Ask back with the names: those that were read out last, or else the first of the newest digest."""
    entries = read_out_last(digests, context) or digests.entries[newest_day(digests, today)][:TITLES_AT_ONCE]
    if not entries:
        return Answer("There is nothing in the news to choose from.")
    names = [entry.spoken_title.rstrip("?!") for entry in entries]
    if len(names) > TITLES_AT_ONCE + 1:
        names = [*names[:TITLES_AT_ONCE], "another one"]
    return Answer(f"Which one do you mean, {_joined(names, 'or')}?")


def _joined(names: Sequence[str], word: str = "and") -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} {word} {names[-1]}"


def _with_material(answer: Answer, entry: Entry, store: Store | None) -> Answer:
    item = _stored(entry, store)
    return replace(answer, material=material(item, entry.day, entry.place)) if item is not None else answer


def _stored(entry: Entry, store: Store | None) -> Item | None:
    return store.find(entry.source, entry.url) if store is not None else None


def _list_for_screen(day: date, entries: Sequence[Entry], reading: Sequence[str], store: Store | None) -> str:
    lines = [f"**{day:%A}, {day.day} {day:%B}**", ""]
    if reading:
        lines.extend(["From your reading list:", *(f"- {_markdown(text)}" for text in reading), ""])
    lines.extend(
        f"{entry.place}. {_link(entry)}: {_markdown(_what_it_is(entry, store))}" for entry in entries
    )
    return "\n".join(lines)


def _what_it_is(entry: Entry, store: Store | None) -> str:
    """One line on an entry. The summary of an entry without a text is a guess from its title, so it is not used."""
    item = _stored(entry, store)
    has_text = item is None or item.summary != ""
    return entry.gist or (entry.summary if has_text else "only the title is known")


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
