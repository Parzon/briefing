"""What does the owner want from the digests? Plain rules over a few spoken words, so the answer comes at once."""

import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from enum import Enum

_ORDINALS = """first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth thirteenth fourteenth
fifteenth sixteenth seventeenth eighteenth nineteenth twentieth"""
_CARDINALS = """one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen
seventeen eighteen nineteen twenty"""
_PLACES = {word: place for place, word in enumerate(_ORDINALS.split(), start=1)}
_COUNTS = {word: count for count, word in enumerate(_CARDINALS.split(), start=1)}

# Words that say nothing about the subject of a question.
_EMPTY_WORDS = """a about an and any anything article articles briefing can detail details digest do does entry for from
give headline headlines i in is it item items know last let me more my new news of on one ones paper papers please read
say something story tell that the there this those thing things to today todays was we what whats which with yesterday
yesterdays you your week weeks morning now number explain number have hear like want
again bit could hey just kindly little ok okay really so thank thanks then would
am boring bookmark did didnt dont down drop else go im interest interested interesting keep less liked lately miss missed
mean means meaning need no not off other others remaining rest save thumb thumbs up upvote worth yes"""
_EMPTY = frozenset(_EMPTY_WORDS.split())


LONG_NAME = 8  # letters


class Kind(Enum):
    """The things that can be asked for."""

    NEWS = "news"
    REST = "rest"
    MORE = "more"
    WEEK = "week"
    KEEP = "up"
    DROP = "down"
    PAPER = "paper"
    UNKNOWN = "unknown"


VOTES = (Kind.KEEP, Kind.DROP, Kind.PAPER)

_RULES: tuple[tuple[Kind, str], ...] = (
    (Kind.PAPER, r"\bworth a paper\b"),
    (
        Kind.DROP,
        r"\b(?:do not|dont|did not|didnt|not) (?:keep|save|want|like|need|interest)|\bnot interest|\bthumbs? down\b|"
        r"\bdown ?vote|\bless like\b|\bdrop (?:that|this|it|the|number)|\bboring\b",
    ),
    (
        Kind.KEEP,
        r"\bkeep\b|\bsave\b|\bi (?:really )?like(?:d)?\b|\bthumbs? up\b|\bup ?vote|\bmore like\b|\bbookmark\b",
    ),
    (Kind.WEEK, r"\bweeks?\b|\blast (?:few|seven|7) days\b|\blately\b|\bdid i miss\b|\bi missed\b"),
    (
        Kind.REST,
        r"\bthe rest\b|\bthe others?\b|\bwhat else\b|\bother ones\b|\bremaining\b|\bgo on\b|\ball of them\b",
    ),
    (Kind.MORE, r"\bmore\b|\bdetails?\b|\bexplain\b|\babout\b|\bwhat was\b|\bmean(?:s|ing)?\b"),
    (Kind.NEWS, r"\bnews\b|\bbriefing\b|\bdigest\b|\bheadlines?\b|\bwhats? (?:is )?new\b|\bpapers\b"),
)


@dataclass(frozen=True)
class Wish:
    """`place` is the number in the list, counted from 1, -1 for the last one, None when none was named. `subject` holds
    the words that may name an entry."""

    kind: Kind
    place: int | None = None
    subject: tuple[str, ...] = ()
    is_about_yesterday: bool = False
    refers_back: bool = False  # "that", "it": something that was spoken of before


def plain_words(text: str) -> list[str]:
    """The words of a text without capitals, punctuation and apostrophes, as a recogniser and a title both have them."""
    return re.sub(r"[^\w\s]", " ", re.sub(r"['’]", "", text.casefold())).split()


def last_spoken(text: str, name: str) -> tuple[int, int] | None:
    """Where the name was spoken last, as (start, end), or None. Capitals, punctuation and spaces do not count, because a
    recogniser writes "numeric bridge" for "NumericBridge". A short name has to stand by itself."""
    letters = "".join(plain_words(name))
    if not letters:
        return None
    ending = "" if len(letters) >= LONG_NAME else r"(?!\w)"
    pattern = r"(?<!\w)" + r"[\W_]*".join(map(re.escape, letters)) + ending
    spans = [match.span() for match in re.finditer(pattern, text.casefold())]
    return spans[-1] if spans else None


def sounds_like(text: str, name: str) -> float:
    """How well the best part of the text fits a long name that was misheard, from 0 to 1: "Murtiku Bench" for
    "MurdokuBench". 0 for a short name, where everything is similar to something."""
    wanted = plain_words(name)
    letters = "".join(wanted)
    if len(letters) < LONG_NAME:
        return 0.0
    spoken = plain_words(text)
    parts = (
        "".join(spoken[start : start + length])
        for length in range(max(1, len(wanted) - 1), len(wanted) + 3)
        for start in range(len(spoken) - length + 1)
    )
    return max((SequenceMatcher(None, letters, part, autojunk=False).ratio() for part in parts), default=0.0)


def asked_question(request: str) -> str | None:
    """The owner's question inside a request that the orchestrator's code makes when its talk does not hold the answer:
    `Everything about this, for a question: "How does it work?"`. None for any other request."""
    found = re.match(r"\s*everything about this, for a question:\s*(.+)", request, re.IGNORECASE | re.DOTALL)
    return found.group(1).strip().strip('"“”') if found else None


def understand(text: str) -> Wish:
    """What the words ask for. The first rule that fits wins; a number alone asks for more about that entry."""
    words = plain_words(text)
    plain = " ".join(words)
    place = _place(words)
    kind = next((kind for kind, pattern in _RULES if re.search(pattern, plain)), Kind.UNKNOWN)
    if place is not None and kind in (Kind.UNKNOWN, Kind.NEWS, Kind.REST):
        kind = Kind.MORE
    subject = tuple(
        word for word in words if word not in _EMPTY and word not in _PLACES and not word.isdigit()
    )
    return Wish(kind, place, subject, "yesterday" in plain, bool({"that", "it", "this"} & set(words)))


def _place(words: list[str]) -> int | None:
    for position, word in enumerate(words):
        if word in _PLACES:
            return _PLACES[word]
        digits = re.fullmatch(r"(\d{1,2})(?:st|nd|rd|th)?", word)
        before = words[position - 1] if position else ""
        if digits and (
            word != digits.group(1) or before in ("number", "item", "the", "entry") or len(words) <= 2
        ):
            return int(digits.group(1))
        # "one" and "two" are only places after such a word: "that one" and "two things" are not
        if word in _COUNTS and before in ("number", "item", "entry"):
            return _COUNTS[word]
    if re.search(r"\blast (?:one|item|entry)\b", " ".join(words)):
        return -1
    return None
