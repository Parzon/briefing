"""Which place in the list is meant by the spoken words? With everything that a recogniser writes for a small number.

After "number" every word that sounds like a number is one: "number fives", "number to", "number sick". The same holds in
"the ate one". Elsewhere "for", "to" and "one" are what they usually are.
"""

import re
from difflib import get_close_matches

_ORDINALS = """first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth thirteenth fourteenth
fifteenth sixteenth seventeenth eighteenth nineteenth twentieth"""
_CARDINALS = """one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen
seventeen eighteen nineteen twenty"""
_HEARD = {
    1: "won wun once on fist firsts ek",
    2: "to too tu tow seconds sekond do",
    3: "tree free thee thirds bird teen",
    4: "for fore far fourths forth force char chaar",
    5: "fife hive find fine fight fifths paanch panch",
    6: "sick sicks sics seeks seek sex sixths che chhe",
    7: "heaven savan savin sevenths saat",
    8: "ate hate ait aid h eighths aath",
    9: "nein mine line night ninths nau",
    10: "then than tan tent tense tenths das",
}
"""Also the numbers of Hindi, which the owner speaks as well."""

ORDINALS = {word: place for place, word in enumerate(_ORDINALS.split(), start=1)}
_COUNTS = {word: place for place, word in enumerate(_CARDINALS.split(), start=1)}
_SOUNDS = {word: place for place, words in _HEARD.items() for word in words.split()} | ORDINALS | _COUNTS

_BEFORE = "number numbers item entry headline"
_NUMBER_WORDS = frozenset(_BEFORE.split())
_AFTER = "one ones story paper item entry headline article post"
_THINGS = frozenset(_AFTER.split())
_NOT_COUNTED = "today the this me my you us one it"  # "the number for today"
_NOT_A_THING_AFTER_FOR = frozenset(_NOT_COUNTED.split())
# After "number" these are no number, however they sound.
_FUNCTION_WORDS = "of is are was in the a an and or please that this who what has with from at i you it"
_NO_NUMBER = frozenset(_FUNCTION_WORDS.split())
_ENDINGS = "please now then today"
_AT_THE_END = frozenset(_ENDINGS.split())


def place(words: list[str]) -> int | None:
    """The place that the words name, counted from 1; -1 for "the last one"; None when they name none."""
    for position, word in enumerate(words):
        before = words[position - 1] if position else ""
        after = words[position + 1 :]
        is_after_number = before in _NUMBER_WORDS or (
            before == "no" and word.isdigit()
        )  # "no 4", not "no, then"
        found = _after_number(word, after) if is_after_number else None
        found = found or _by_itself(word, before, after, len(words))
        if found is not None:
            return found
    return -1 if re.search(r"\blast (?:one|item|entry|story|paper)\b", " ".join(words)) else None


def is_number_word(word: str) -> bool:
    """Whether a word is a number and so names no subject, also in the plural that a recogniser adds."""
    return word.isdigit() or _singular(word) in ORDINALS or _singular(word) in _COUNTS


def _after_number(word: str, after: list[str]) -> int | None:
    if word in ("for", "to") and after and after[0] in _NOT_A_THING_AFTER_FOR:
        return None  # "the number for today"
    if digits := re.fullmatch(r"(\d{1,2})(?:st|nd|rd|th|s)?", word):
        return int(digits.group(1))
    if (known := _sound(word)) is not None:
        return known
    if word in _NO_NUMBER:
        return None
    # nearly every word at this place is a number, so the nearest one will do
    similar = get_close_matches(word, _SOUNDS, n=1, cutoff=0.5)
    return _SOUNDS[similar[0]] if similar else None


def _sound(word: str) -> int | None:
    """The number that a word sounds like, also with the "s" that a recogniser adds."""
    return next(
        (_SOUNDS[stem] for stem in (word, word.removesuffix("s"), _singular(word)) if stem in _SOUNDS), None
    )


def _by_itself(word: str, before: str, after: list[str], count: int) -> int | None:
    """A number without the word "number": an ordinal, "the five one", "tell me more about five"."""
    if _singular(word) in ORDINALS:
        return ORDINALS[_singular(word)]
    if digits := re.fullmatch(r"(\d{1,2})(?:st|nd|rd|th)", word):
        return int(digits.group(1))
    is_before_a_thing = before == "the" and bool(after) and after[0] in _THINGS
    if is_before_a_thing and word != "one":
        return int(word) if word.isdigit() else _sound(word)
    if before in _THINGS and _singular(word) in _COUNTS:
        return _COUNTS[_singular(word)]  # "story six"
    is_at_the_end = before in ("about", "to", "read", "on") and all(other in _AT_THE_END for other in after)
    if word.isdigit() and len(word) <= 2 and (is_at_the_end or count <= 2):
        return int(word)
    return _COUNTS.get(_singular(word)) if is_at_the_end and word != "one" else None


def _singular(word: str) -> str:
    """The number inside "fives" or "sixes"; any other word as it is."""
    for ending in ("", "s", "es"):
        stem = word.removesuffix(ending)
        if stem in _COUNTS or stem in ORDINALS:
            return stem
    return word
