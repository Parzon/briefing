"""What can be said aloud to somebody who is walking: short sentences, few numbers, no words that only work in print."""

import re

from briefing.facts import numbers

MOST_WORDS_PER_SENTENCE = 20

_COUNTS = ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve")

_UNSPEAKABLE = re.compile(r"[*_#<>{}()\[\]|\\`~^=@/;]|https?:|www\.|\n")

# Written style and the phrases of abstracts. Nobody says these to a friend.
_PRINT_WORDS = """respectively aforementioned former latter thereof therein herein wherein whereby CI vs etc et al
e.g i.e novel leverage leverages leveraging utilize utilizes utilizing mitigate mitigates mitigating discrepancies
state-of-the-art methodology paradigm"""
_IN_PRINT_ONLY = re.compile(
    r"(?<![\w.])(?:" + "|".join(re.escape(word) for word in _PRINT_WORDS.split()) + r")(?![\w])"
    r"|\bconfidence interval|\bpercentage points?|\bwe (?:introduce|present|propose)\b|\b(?:this|the) (?:item|paper|study)\b",
    re.IGNORECASE,
)


def sentences(text: str) -> list[str]:
    """The sentences of a text. A full stop inside a word or a number, as in "Qwen3.5", ends none."""
    return [part for part in re.split(r"(?<=[.!?])\s+", text.strip()) if part]


def problems_for_the_ear(text: str, *, most_words: int = MOST_WORDS_PER_SENTENCE) -> list[str]:
    """What makes a text hard to follow when it is heard once, each as a sentence that a writer can act on."""
    problems = []
    if match := _UNSPEAKABLE.search(text):
        problems.append(f"{match.group().strip() or 'a line break'!r} cannot be spoken")
    if not text.replace("\n", "").isprintable():
        problems.append("it has invisible characters")
    if text[-1:] not in (".", "!", "?"):
        problems.append("it does not end with a full stop")
    problems.extend(
        f'the sentence "{sentence}" has {count} words, {most_words} are allowed'
        for sentence in sentences(text)
        if (count := len(sentence.split())) > most_words
    )
    problems.extend(
        f'"{word}" only works in print'
        for word in dict.fromkeys(m.group() for m in _IN_PRINT_ONLY.finditer(text))
    )
    return problems


def spoken_numbers(text: str) -> list[str]:
    """The numbers that a listener has to keep in mind: not "one", and not those inside a name such as "GPT-5"."""
    return [
        number.text
        for number in numbers(text)
        if number.text.lower() != "one" and not re.search(r"[^\W\d_][-.]?$", text[: number.start])
    ]


def in_words(count: int) -> str:
    """A small count as a word: "seven"."""
    return _COUNTS[count - 1] if 1 <= count <= len(_COUNTS) else str(count)


def is_round(number: str) -> bool:
    """Whether a number has at most two digits that count: 60, 1,100, 2.8, 43 billion, but not 1,109 or 0.461."""
    digits = re.sub(r"\D", "", number).strip("0")
    return len(digits) <= 2


def for_the_ear(text: str) -> str:
    """Replace what a voice stumbles over. No fact changes."""
    text = re.sub(r"\s+[–—-]\s+|[–—]", ", ", text)
    text = re.sub(r"\s*\(([^()]*)\)", r", \1,", text)
    text = text.replace("&", "and").replace("%", " percent")
    text = re.sub(r"[*_#<>{}\[\]|\\`~^=]", " ", text)
    text = re.sub(r",\s*([.,:;!?])", r"\1", text)
    text = re.sub(r"([!?])\.", r"\1", text)
    return " ".join(text.split())


def without_tag(title: str) -> str:
    """A title without the "Show HN:" of Hacker News."""
    return re.sub(r"^(?:Show|Ask|Tell|Rant) HN: ", "", " ".join(title.split()))


def spoken_name(title: str) -> str:
    """What to call a thing: its title without "Show HN:" and without its subtitle."""
    title = without_tag(title)
    name = re.split(r":\s|\s[–—-]\s|(?<=\?)\s", title, maxsplit=1)[0]
    return for_the_ear(name).rstrip(".:, ")
