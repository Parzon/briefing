"""Does a reworded text stay with the facts of its source? Checks the two things that code can check: numbers and names.

A number of the wording must stand in the source with the same value: "3" and "three" are the same, "43B" and
"43 billion" too, but "43 million" is not, and "40 percent" needs a percentage. After "about", "nearly" or
"more than" it may be rounded, by a tenth at most and in the direction that the word says. A name is a word
with a capital letter that does not stand in the source. The rules are strict on purpose: a true sentence
that is refused costs a plainer sentence, a false one that is accepted costs trust.

Not seen: a right number at the wrong thing, a wrong claim without numbers, a name written in small letters.
"""

import re
from dataclasses import dataclass

_UNITS = """zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen
seventeen eighteen nineteen"""
_TENS = "twenty thirty forty fifty sixty seventy eighty ninety"
_NUMBER_WORDS = {word: value for value, word in enumerate(_UNITS.split())} | {
    word: 10 * value for value, word in enumerate(_TENS.split(), start=2)
}
_SCALES = {"hundred": 1e2, "thousand": 1e3, "million": 1e6, "billion": 1e9, "trillion": 1e12}
_SUFFIXES = {"k": 1e3, "K": 1e3, "M": 1e6, "b": 1e9, "B": 1e9, "T": 1e12}

# Amounts without a digit. They have to stand in the source as they are.
_AMOUNTS = """half halves halved twice double doubled doubles doubling triple tripled triples third thirds quarter
quarters fifth fifths tenth tenths dozen dozens hundreds thousands millions billions tenfold twofold threefold"""
_QUANTITY_WORDS = frozenset(_AMOUNTS.split())

# What "about half" stands for, in percent. Without such a word before it, "half" has to stand in the source.
_SHARES = {"half": 50.0, "third": 33.3, "quarter": 25.0}
_ROUNDINGS = (
    ("over|more than|just over|at least", (1.0, 1.1)),
    ("nearly|almost|just under|under|less than|close to", (0.9, 1.0)),
    ("about|around|roughly", (0.9, 1.1)),
)

# The number check looks at these, so the name check leaves them alone.
_COUNTED = _QUANTITY_WORDS | _NUMBER_WORDS.keys() | _SCALES.keys()

_ALWAYS_KNOWN = frozenset({"i", "ai"})

# Ordinary words that open a sentence, so their capital letter does not make them a name.
_OPENING_WORDS = """a about according across adding after all almost also although an and another any
anybody anything around as asking at authors bad because before better both but by can close coding compared
current developers don't each earlier early engineers even every everybody everyone everything existing
experiments few fewer finally first for from given giving good having he her here his how however if imagine
in instead isn't it its just later learn leave leaving less letting like making many maybe meanwhile more
most much nearly new no nobody none normally not nothing now of often on once one only or other our over
overall people perhaps picture programmers putting rather readers reading researchers results roughly same
say seeing several she since so some somebody someone something sometimes soon still such suppose
surprisingly take taking teams tests that the their then there these they think this those though through to
today together too tool trained trouble trying under unlike until users using usually we what when where
whether which while who why with without worse written yet you you're your"""
_OPENERS = frozenset(_OPENING_WORDS.split())

_NUMBER = re.compile(r"(?<![\d.,])\d+(?:,\d{3})*(?:\.\d+)?")
_WORD = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)*")
_TOKEN = re.compile(r"\w[\w.+'’]*")
_SENTENCE_START = re.compile(r"(?:^|[.!?:]\s+|\n)[\"“'‘(]*$")


@dataclass(frozen=True)
class Number:
    """A number as it stands in a text."""

    value: float
    is_percentage: bool
    text: str
    start: int


def unknown_facts(wording: str, source: str) -> list[str]:
    """The numbers and names of `wording` that `source` does not have, as they are written, in order; [] is good."""
    return unknown_numbers(wording, source) + _unknown_names(wording, source)


def unknown_numbers(wording: str, source: str) -> list[str]:
    """The numbers of `wording` that `source` does not have. A word such as "about" or "nearly" allows a rounded one."""
    known = numbers(source)
    unknown = [
        number.text
        for number in numbers(wording)
        if number.text.lower() != "one"
        and not _is_known(number, _rounding_before(wording, number.start), known)
    ]
    source_words = {word.lower() for word in _WORD.findall(source)}
    for match in _WORD.finditer(wording):
        word = match.group().lower()
        if word not in _QUANTITY_WORDS or word in source_words:
            continue
        rounding = _rounding_before(wording, match.start())
        share = Number(_SHARES.get(word, 0.0), True, word, match.start())
        if word not in _SHARES or rounding is None or not _is_known(share, rounding, known):
            unknown.append(match.group())
    return unknown


def _is_known(number: Number, rounding: tuple[float, float] | None, known: list[Number]) -> bool:
    values = [other.value for other in known if other.is_percentage or not number.is_percentage]
    if number.value in values:
        return True
    if rounding is None:
        return False
    lowest, highest = rounding
    return any(lowest * number.value <= value <= highest * number.value for value in values)


def _rounding_before(text: str, start: int) -> tuple[float, float] | None:
    """How far the true value may lie from the number that begins at `start`, as shares of it; None: not at all."""
    before = text[max(0, start - 20) : start].lower()
    return next(
        (limits for words, limits in _ROUNDINGS if re.search(rf"\b(?:{words}) (?:an? )?$", before)), None
    )


def numbers(text: str) -> list[Number]:
    """Every number of a text, in digits and in words."""
    found = []
    for match in _NUMBER.finditer(text):
        value, end = _scaled(float(match.group().replace(",", "")), text, match.end())
        found.append(Number(value, _is_percentage(text, end), text[match.start() : end], match.start()))
    return found + _spelled_numbers(text)


def _scaled(value: float, text: str, end: int) -> tuple[float, int]:
    """The value with a following "B" or "billion", and where that ends."""
    suffix = re.match(r"([kKMbBT])(?![^\W_])", text[end:])
    if suffix:
        return round(value * _SUFFIXES[suffix.group(1)], 6), end + 1
    scale = re.match(r"[ -](hundred|thousand|million|billion|trillion)\b", text[end:], re.IGNORECASE)
    if scale:
        return round(value * _SCALES[scale.group(1).lower()], 6), end + scale.end()
    return value, end


def _is_percentage(text: str, end: int) -> bool:
    """Whether "%" or "percent" follows, also for the first number of "24 to 56 percent"."""
    rest = re.sub(r"^\s?(?:-|–|to|and)\s?\d+(?:\.\d+)?", "", text[end : end + 40])
    return re.match(r"\s?(?:%|-?\s?per ?cent)", rest, re.IGNORECASE) is not None


def _spelled_numbers(text: str) -> list[Number]:
    found = []
    words = list(_WORD.finditer(text))
    position = 0
    while position < len(words):
        if words[position].group().lower() not in _NUMBER_WORDS:
            position += 1
            continue
        start = position
        total, current = 0.0, 0.0
        while position < len(words) and _belongs(text, words, start, position):
            word = words[position].group().lower()
            if word in _NUMBER_WORDS:
                current += _NUMBER_WORDS[word]
            elif word == "hundred":
                current *= 100
            else:
                total, current = total + current * _SCALES[word], 0.0
            position += 1
        first, last = words[start], words[position - 1]
        found.append(
            Number(
                total + current,
                _is_percentage(text, last.end()),
                text[first.start() : last.end()],
                first.start(),
            )
        )
    return found


def _belongs(text: str, words: list[re.Match[str]], start: int, position: int) -> bool:
    """Whether the word at `position` continues the number that began at `start`: "twenty" + "five", not "two" + "three"."""
    word = words[position].group().lower()
    if position == start:
        return True
    previous = words[position - 1]
    if text[previous.end() : words[position].start()] not in (" ", "-"):
        return False
    if word in _SCALES:
        return True
    before = previous.group().lower()
    if word not in _NUMBER_WORDS:
        return False
    return before in _SCALES or (before in _TENS.split() and 0 < _NUMBER_WORDS[word] < 10)


def _unknown_names(wording: str, source: str) -> list[str]:
    known = _name_parts(source) | _ALWAYS_KNOWN
    if "language model" in source.lower():
        known |= {"llm", "llms"}
    unknown = []
    for match in _TOKEN.finditer(wording):
        opens_sentence = _SENTENCE_START.search(wording[: match.start()]) is not None
        for word in _WORD.findall(_without_suffixed_numbers(match.group())):
            plain = _plain(word)
            if (
                word == word.lower()
                or plain in _COUNTED
                or plain in known
                or plain.removesuffix("s") in known
                or f"{plain}s" in known
            ):
                continue
            if opens_sentence and word == word.capitalize() and _is_ordinary(plain, known):
                continue
            unknown.append(word)
    return unknown


def _is_ordinary(opening_word: str, known: set[str]) -> bool:
    """Whether a word that opens a sentence is no name: a common opener, another form of a word of the source
    ("Restructuring" for "restructure"), or a long word in -ing or -ly. Shorter ones can be names: Boeing, Emily."""
    if opening_word in _OPENERS or (len(opening_word) >= 7 and opening_word.endswith(("ing", "ly"))):
        return True
    return len(opening_word) >= 6 and any(word.startswith(opening_word[:6]) for word in known)


def _without_suffixed_numbers(token: str) -> str:
    """The B of "4B" belongs to the number, which has a check of its own."""
    return re.sub(r"\d[kKMbBT](?![^\W_])", "", token)


def _name_parts(text: str) -> set[str]:
    return {_plain(word) for word in _WORD.findall(text)}


def _plain(word: str) -> str:
    return re.sub(r"['’]s$", "", word.casefold())
