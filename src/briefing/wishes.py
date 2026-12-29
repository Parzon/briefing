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
_EMPTY_WORDS = """a about again am an and any anything article articles best biggest bit bookmark boring
brief briefing bring came can catch could detail details did didnt digest do does dont down drop else entry
explain find for found friday fridays from give go going good got happened happening have headline headlines
hear hello hey i im important in interest interested interesting is it item items just keep kindly know last
lately less let like liked little main me mean meaning means miss missed monday mondays more morning most my
need new news night no not now number of off ok okay on one ones other others out over paper papers please
read really remaining rest run saturday saturdays save say show since so some something speed story stuff
sunday sundays tell thank thanks that the then there thing things this those through thumb thumbs thursday
thursdays time to today todays top tuesday tuesdays up upvote us want was we wednesday wednesdays week weeks
what whats which with world worth would yes yesterday yesterdays you your"""
_EMPTY = frozenset(_EMPTY_WORDS.split())


LONG_NAME = 8  # letters


class Kind(Enum):
    """The things that can be asked for. UNKNOWN is what no rule fits: then somebody most likely wants the news."""

    NEWS = "news"
    REST = "rest"
    MORE = "more"
    WEEK = "week"
    MISSED = "missed"
    KEEP = "up"
    DROP = "down"
    PAPER = "paper"
    HELP = "help"
    UNKNOWN = "unknown"


VOTES = (Kind.KEEP, Kind.DROP, Kind.PAPER)

# Everything that people and speech recognisers say for the news. It is replaced by the one word "news" first.
_NEWS_NAMES = re.compile(
    r"\b(?:briefings?|brief (?:things?|ins?|ings?)|breathings?|bree?fings?|brifings?|debriefings?|digests?|digestives?|digestion|"
    r"d(?:ie|i|y|ye) jests?|dye chests?|headlines?|head lines?|updates?|newsletters?|bulletins?|noose|news)\b"
)

_RULES: tuple[tuple[Kind, str], ...] = (
    (
        Kind.HELP,
        r"^(?:please )?help(?: me)?(?: please)?$|\bwhat can (?:you do|i (?:ask|say))|\bwhat are you able to\b|\bhow do you work\b|"
        r"\bwho are you\b|\bwhat do you (?:know|do)$",
    ),
    (Kind.PAPER, r"\bworth a paper\b"),
    (
        Kind.DROP,
        r"\b(?:do not|dont|did not|didnt|not) (?:keep|save|want|like|need|interest)|\bnot interest|\bthumbs? down\b|"
        r"\bdown ?vote|\bless like\b|\bdrop (?:that|this|it|the|number)|\bboring\b",
    ),
    (
        Kind.KEEP,
        r"\bkeep\b(?! (?:me|us)\b)|\bsave\b(?! (?:me|us)\b)|\bi (?:really )?liked?\b(?! to\b)|\bthumbs? up\b|"
        r"\bup ?vote|\bmore like\b|\bbookmark\b",
    ),
    (Kind.NEWS, r"\bmiss(?:ed)?\b.* today\b"),
    (Kind.MISSED, r"\bmiss(?:ed)?\b"),
    (Kind.WEEK, r"\bweek(?:s|ly)?\b|\b(?:last|past) (?:few|seven|7|couple of) days\b|\blately\b"),
    (
        Kind.REST,
        r"\bthe rest\b|\bthe others?\b|\bwhat else\b|\bother ones\b|\bremaining\b|\bgo on\b|\ball of them\b",
    ),
    (
        Kind.MORE,
        r"\bmore\b|\bdetails?\b|\bexplain\b|\babout\b|\bmean(?:s|ing)?\b|"
        r"\b(?:news|new|anything|something) (?:on|regarding)\b",
    ),
    (Kind.NEWS, r"\bnews\b|\bwhats? (?:is )?new\b|\bpapers\b"),
)
_TOP = re.compile(
    r"\b(?:top|main|biggest|best|most (?:important|interesting)) (?:story|news|paper|item|thing|article|one|post)\b"
)
_DAY = re.compile(r"\b(?<!since )(yesterday|(?:mon|tues|wednes|thurs|fri|satur|sun)day)s?\b")


@dataclass(frozen=True)
class Wish:
    """`place` is the number in the list, counted from 1, -1 for the last one, None when none was named. `subject` holds
    the words that may name an entry. `day` is "yesterday" or a weekday when one was named, otherwise ""."""

    kind: Kind
    place: int | None = None
    subject: tuple[str, ...] = ()
    day: str = ""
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
    plain = _NEWS_NAMES.sub("news", " ".join(plain_words(text)))
    words = plain.split()
    place = _place(words)
    kind = next((kind for kind, pattern in _RULES if re.search(pattern, plain)), Kind.UNKNOWN)
    if place is None and kind in (Kind.UNKNOWN, Kind.NEWS) and _TOP.search(plain):
        place = 1
    refers_back = bool({"that", "it", "this"} & set(words) - _this_of_a_time(plain))
    subject = _subject(plain, refers_back)
    day = found.group(1) if (found := _DAY.search(plain)) else ""
    if place is not None and kind in (Kind.UNKNOWN, Kind.NEWS, Kind.REST):
        kind = Kind.MORE
    elif place is None and not subject and not refers_back and _is_about_the_news(kind, plain, day):
        kind = Kind.NEWS
    return Wish(kind, place, subject, day, refers_back)


def _subject(plain: str, refers_back: bool) -> tuple[str, ...]:
    """The words that may name an entry: those after "about", when it is there, so "how about some news" has none. With
    "about it" the subject can stand before."""
    after = plain.rpartition(" about")[2] if re.search(r" about\b", plain) and not refers_back else plain
    return tuple(
        word for word in after.split() if word not in _EMPTY and word not in _PLACES and not word.isdigit()
    )


def _this_of_a_time(plain: str) -> set[str]:
    """ "This" in "this morning" points at nothing that was said."""
    return {"this"} if re.search(r"\bthis (?:morning|week|evening|afternoon|news)\b", plain) else set()


def _is_about_the_news(kind: Kind, plain: str, day: str) -> bool:
    """Whether a request for one entry names none, but the news or a day: "tell me about today's news"."""
    return kind in (Kind.MORE, *VOTES) and (day != "" or re.search(r"\bnews\b", plain) is not None)


def _place(words: list[str]) -> int | None:
    for position, word in enumerate(words):
        if word in _PLACES:
            return _PLACES[word]
        digits = re.fullmatch(r"(\d{1,2})(?:st|nd|rd|th)?", word)
        before = words[position - 1] if position else ""
        after = words[position + 1] if position + 1 < len(words) else ""
        if digits and digits.group(1) == word and before == "the" and after.endswith("s"):
            continue  # "the 10 headlines" counts them
        if digits and (
            word != digits.group(1) or before in ("number", "item", "the", "entry") or len(words) <= 2
        ):
            return int(digits.group(1))
        # "one" and "two" are only places after such a word: "that one" and "two things" are not
        if word in _COUNTS and before in ("number", "item", "entry"):
            return _COUNTS[word]
    if re.search(r"\blast (?:one|item|entry|story|paper)\b", " ".join(words)):
        return -1
    return None
