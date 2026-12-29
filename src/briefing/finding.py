"""Which entry is meant? By its name as it was heard, by other words, or by what was spoken of last."""

import re
from collections.abc import Sequence

from briefing.library import Digests, Entry
from briefing.wishes import Wish, last_spoken, sounds_like

CLOSE_ENOUGH = 0.8  # how alike a misheard name and the real one have to be
SAME_LIST_CHARACTERS = 40  # two titles this close together were read out in one list, even in two sentences


def by_name(digests: Digests, text: str) -> Entry | None:
    """The entry whose name was spoken; of several the one with the longest name, and the newest of the same name."""
    spoken = [entry for entry in digests.all() if last_spoken(text, entry.spoken_title) is not None]
    return max(spoken, key=lambda entry: len(entry.spoken_title), default=None)


def misheard(digests: Digests, text: str) -> Entry | None:
    """The entry whose name sounds most like something in the text, when it is close enough."""
    entries = digests.all()
    closeness = [sounds_like(text, entry.spoken_title) for entry in entries]
    best = max(closeness, default=0.0)
    return entries[closeness.index(best)] if best >= CLOSE_ENOUGH else None


def guess(digests: Digests, wish: Wish, request: str, context: str) -> Entry | None:
    """The entry that is most likely meant when no rule fits the words; None when it is rather the news."""
    if (similar := misheard(digests, request)) is not None:
        return similar
    if wish.refers_back and (mentioned := last_mentioned(digests, context)) is not None:
        return mentioned
    found = by_subject(digests, wish.subject) if wish.subject else None
    return found if found is not None and names_all(found, wish.subject) else None


def by_subject(digests: Digests, subject: Sequence[str]) -> Entry | None:
    """The entry with the most of the words, a word in the title counting double; the newest one of equals."""

    def matches(entry: Entry) -> int:
        title, summary = _words(entry.title), _words(entry.summary)
        return sum(2 * _has(title, word) or _has(summary, word) for word in subject)

    best = max(digests.all(), key=matches, default=None)
    return best if best is not None and matches(best) > 0 else None


def names_all(entry: Entry, subject: Sequence[str]) -> bool:
    return all(_has(_words(entry.title), word) for word in subject)


def _words(text: str) -> set[str]:
    return set(re.findall(r"\w+", text.casefold()))


def _has(words: set[str], word: str) -> int:
    return int(bool({word, word.removesuffix("s"), f"{word}s"} & words))


def last_mentioned(digests: Digests, context: str) -> Entry | None:
    """The entry whose title was spoken last. None after a list: "that one" could be any of them."""
    last = read_out_last(digests, context)
    return last[0] if len(last) == 1 else None


def read_out_last(digests: Digests, context: str) -> list[Entry]:
    """The entries whose titles were spoken last, in one sentence or close together, in the order of the talk."""
    mentions = sorted(
        (
            (*span, entry)
            for entry in digests.all()
            if (span := last_spoken(context, entry.spoken_title)) is not None
        ),
        key=lambda mention: (mention[1], -mention[0]),
    )
    found: list[Entry] = []
    next_start = 0
    for start, end, entry in reversed(mentions):
        if found and end > next_start:
            continue  # a title that stands inside the one after it
        between = context[end:next_start]
        if found and len(between) >= SAME_LIST_CHARACTERS and re.search(r"[.!?]\s|\n", between):
            break
        found.insert(0, entry)
        next_start = start
    return found
