"""Read the owner's interests file and score items against it with plain keyword rules.

The interests file (interests.md) is a small Markdown text, for example:

    <!-- my interests, edited by hand -->
    # Small models (x2)
    - slm, "small language model"
    - distillation (x1.5)
    Prose lines like this one are notes and are ignored.

    # Avoid
    - crypto
    - "sponsored post" (x3)

parse_interests() applies these rules, in this order:

1. Comments. Everything from "<!--" up to and including the first "-->" that begins after
   it is a comment and is removed before anything else is looked at, even inside quotes.
   A comment may span lines: the newline characters ("\\n") inside it are kept, so the line
   numbers of the lines after it do not change. A "<!--" with no closing "-->" comments out
   the rest of the text.
2. Lines. The text is split with str.splitlines(); lines are numbered from 1. Each line is
   stripped of surrounding whitespace. Then:
   - an empty line is ignored;
   - a line starting with "#" is a heading;
   - a line that is exactly "-" or "*", or starts with "-" or "*" followed by a whitespace
     character, is a bullet;
   - every other line (prose, "---", "-not-a-bullet", ...) is ignored.
3. Weight suffix. A heading or a bullet may end with a weight suffix: "(" then "x" or "X",
   then only ASCII digits, ".", "+", "-" and whitespace, then ")" as the very last character
   of the line. Examples: "(x2)", "(X 1.5)". The part between the "x" and the ")", stripped,
   must be ASCII digits with an optional fractional part ("2", "0.5", "10.25") and its value
   must be greater than 0; otherwise (for example "(x0)", "(x)", "(x-1)", "(x.5)") it is an
   InterestsError. Without a suffix the weight is 1.0. Text that does not have this form,
   such as "(xml)" or "( x2)", or a suffix that is not at the end of the line, is not a
   weight: it stays ordinary text.
4. Headings. All leading "#" characters are removed, then the weight suffix if any; the
   rest, stripped and with each run of whitespace replaced by one space, is the name. An
   empty name is an InterestsError. A heading whose name, case-folded, is "avoid" opens the
   avoid section; every other heading opens a topic. A heading whose name equals an earlier
   heading's name when both are case-folded continues that topic (or the avoid section):
   it keeps its first position and its first spelling; a weight suffix on the later heading
   replaces the weight, and a later heading without a suffix leaves the weight unchanged.
5. Bullets. A bullet before any heading is an InterestsError. Its content (the text after
   the "-" or "*", stripped) loses its weight suffix and is then split at every comma that
   is not inside double quotes. Each piece is stripped and empty pieces are skipped.
   A piece at least 2 characters long that starts and ends with '"' and holds no other '"'
   is a phrase: the text between the quotes. Any other piece containing '"' is an
   InterestsError. Every remaining piece is a keyword. A bullet that gives no entry at all
   is an InterestsError. The bullet's weight is the weight of every entry on it.
   An entry's text is the keyword, or the phrase without its quotes, stripped and with each
   run of whitespace replaced by one space; its case is kept. A keyword without any word
   character, or a phrase whose text is empty, is an InterestsError.
6. Duplicates. Within one topic (or the avoid section, across all of its headings) two
   entries are the same when they are of the same kind (both keywords or both phrases) and
   have the same match key (see Matching). Only the first is kept, at its position and with
   its text, and its weight becomes the largest weight among the copies. A keyword and a
   phrase are never the same entry. The same entry may appear in several topics.

Matching. Case is folded with str.casefold() (so "STRASSE" matches "straße"). A word
character is a character ch for which ch.isalnum() is True; every other character,
including "_", separates words.
- A keyword's match key is the list of words of its case-folded text: "Tool-Calling" and
  "tool calling" both give ["tool", "calling"]. A keyword matches a text when its words
  appear consecutively in the list of words of the case-folded text. Punctuation does not
  matter for keywords: "tool calling" matches "tool_calling" and "TOOL-CALLING".
- A phrase's match key is its case-folded text with each run of whitespace replaced by one
  space. A phrase matches a text when the key occurs in the case-folded text (whitespace
  runs replaced by one space in the same way) at a position where the character just
  before the occurrence (if there is one) and the character just after it (if there is one)
  are both not word characters. Punctuation inside a phrase must match exactly. Every
  occurrence is tried: if one fails the boundary rule, a later one can still match.
- The title and the summary are matched separately: a match never spans both.
"""

import re
from dataclasses import dataclass, field

from briefing.models import Item

TITLE_WEIGHT = 2.0  # an entry found in the title
SUMMARY_WEIGHT = 1.0  # an entry found only in the summary


class InterestsError(ValueError):
    """A malformed interests file. `line` is the 1-based number of the offending line."""

    def __init__(self, line: int, message: str):
        super().__init__(f"line {line}: {message}")
        self.line = line


@dataclass(frozen=True)
class Entry:
    """One keyword or quoted phrase. `text` is described in rule 5 of the module docstring."""

    text: str
    phrase: bool = False
    weight: float = 1.0


@dataclass(frozen=True)
class Topic:
    """A heading and its entries, in file order (duplicates removed by rule 6)."""

    name: str
    weight: float = 1.0
    entries: tuple = ()


@dataclass(frozen=True)
class Profile:
    """Topics in order of their first heading; `avoid` is None when the file has no avoid heading."""

    topics: tuple = ()
    avoid: Topic | None = None


@dataclass
class Score:
    """The result of score(); see its docstring."""

    total: float
    topics: dict = field(default_factory=dict)
    penalty: float = 0.0
    matched: dict = field(default_factory=dict)
    avoided: tuple = ()


def _collapse_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip())


def _strip_comments(text: str) -> str:
    out = []
    i = 0
    while True:
        start = text.find("<!--", i)
        if start == -1:
            out.append(text[i:])
            break
        out.append(text[i:start])
        end = text.find("-->", start + 4)
        if end == -1:
            out.append("\n" * text[start:].count("\n"))
            break
        out.append("\n" * text[start : end + 3].count("\n"))
        i = end + 3
    return "".join(out)


def _extract_weight(text: str, lineno: int):
    """Return (rest, weight, has_suffix). Raise InterestsError for a malformed suffix."""
    if not text.endswith(")"):
        return text, 1.0, False
    open_idx = text.rfind("(")
    if open_idx == -1 or open_idx + 1 >= len(text) or text[open_idx + 1] not in "xX":
        return text, 1.0, False
    inner_chars = text[open_idx + 2 : -1]
    for ch in inner_chars:
        if ch in "0123456789.+-" or ch.isspace():
            continue
        return text, 1.0, False
    inner = inner_chars.strip()
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", inner):
        raise InterestsError(lineno, f"invalid weight '({text[open_idx + 1 : -1]})'")
    value = float(inner)
    if value <= 0:
        raise InterestsError(lineno, f"invalid weight '({text[open_idx + 1 : -1]})'")
    return text[:open_idx], value, True


def _split_commas(text: str):
    pieces = []
    current = []
    in_quotes = False
    for ch in text:
        if ch == '"':
            in_quotes = not in_quotes
            current.append(ch)
        elif ch == "," and not in_quotes:
            pieces.append("".join(current))
            current = []
        else:
            current.append(ch)
    pieces.append("".join(current))
    return pieces


def _word_tuple(text: str):
    words = []
    current = []
    for ch in text.casefold():
        if ch.isalnum():
            current.append(ch)
        elif current:
            words.append("".join(current))
            current = []
    if current:
        words.append("".join(current))
    return tuple(words)


def _phrase_key(text: str) -> str:
    return _collapse_ws(text.casefold())


class _Bucket:
    __slots__ = ("name", "weight", "entries", "seen")

    def __init__(self, name: str, weight: float):
        self.name = name
        self.weight = weight
        self.entries = []
        self.seen = {}


def _add_entry(bucket: _Bucket, entry: Entry) -> None:
    if entry.phrase:
        key = (True, _phrase_key(entry.text))
    else:
        key = (False, _word_tuple(entry.text))
    index = bucket.seen.get(key)
    if index is None:
        bucket.seen[key] = len(bucket.entries)
        bucket.entries.append(entry)
    elif entry.weight > bucket.entries[index].weight:
        existing = bucket.entries[index]
        bucket.entries[index] = Entry(existing.text, existing.phrase, entry.weight)


def _keyword_matches(entry_words, text_words) -> bool:
    if not entry_words or len(entry_words) > len(text_words):
        return False
    wanted = tuple(entry_words)
    for i in range(len(text_words) - len(entry_words) + 1):
        if tuple(text_words[i : i + len(entry_words)]) == wanted:
            return True
    return False


def _phrase_matches(key: str, prepared: str) -> bool:
    if not key:
        return False
    start = 0
    while True:
        idx = prepared.find(key, start)
        if idx == -1:
            return False
        before_ok = idx == 0 or not prepared[idx - 1].isalnum()
        after = idx + len(key)
        after_ok = after >= len(prepared) or not prepared[after].isalnum()
        if before_ok and after_ok:
            return True
        start = idx + 1


def _score_entries(entries, topic_weight, title_words, title_prepared, summary_words, summary_prepared):
    total = 0.0
    matched = []
    for entry in entries:
        if entry.phrase:
            key = _phrase_key(entry.text)
            in_title = _phrase_matches(key, title_prepared)
            in_summary = _phrase_matches(key, summary_prepared) if not in_title else False
        else:
            words = _word_tuple(entry.text)
            in_title = _keyword_matches(words, title_words)
            in_summary = _keyword_matches(words, summary_words) if not in_title else False
        if in_title:
            total += TITLE_WEIGHT * entry.weight * topic_weight
            matched.append(entry.text)
        elif in_summary:
            total += SUMMARY_WEIGHT * entry.weight * topic_weight
            matched.append(entry.text)
    return total, tuple(matched)


def parse_interests(text: str) -> Profile:
    """Parse an interests.md text into a Profile, following the rules in the module docstring.

    Raises InterestsError (with the line number) for the malformed cases listed there.

    parse_interests("# Agents (x2)\\n- tool use, \\"function calling\\" (x3)\\n") == Profile(
        topics=(Topic("Agents", 2.0, (Entry("tool use", False, 3.0),
                                      Entry("function calling", True, 3.0))),),
        avoid=None)
    """
    cleaned = _strip_comments(text)
    buckets = []
    by_name = {}
    avoid_bucket = None
    current = None

    for lineno, raw_line in enumerate(cleaned.splitlines(), 1):
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("#"):
            rest = line.lstrip("#")
            rest, weight, has_weight = _extract_weight(rest, lineno)
            name = _collapse_ws(rest)
            if not name:
                raise InterestsError(lineno, "empty heading")
            if name.casefold() == "avoid":
                if avoid_bucket is None:
                    avoid_bucket = _Bucket(name, weight if has_weight else 1.0)
                elif has_weight:
                    avoid_bucket.weight = weight
                current = avoid_bucket
            else:
                key = name.casefold()
                if key in by_name:
                    bucket = by_name[key]
                    if has_weight:
                        bucket.weight = weight
                else:
                    bucket = _Bucket(name, weight if has_weight else 1.0)
                    by_name[key] = bucket
                    buckets.append(bucket)
                current = bucket
            continue
        if line == "-" or line == "*" or (line[0] in "-*" and len(line) > 1 and line[1].isspace()):
            if current is None:
                raise InterestsError(lineno, "bullet before any heading")
            content = line[1:].strip()
            content, weight, _has_weight = _extract_weight(content, lineno)
            entries = []
            for raw_piece in _split_commas(content):
                piece = raw_piece.strip()
                if not piece:
                    continue
                if len(piece) >= 2 and piece[0] == '"' and piece[-1] == '"' and piece.count('"') == 2:
                    entry_text = _collapse_ws(piece[1:-1])
                    if not entry_text:
                        raise InterestsError(lineno, "empty phrase")
                    entries.append(Entry(entry_text, True, weight))
                elif '"' in piece:
                    raise InterestsError(lineno, "malformed quoted phrase")
                else:
                    entry_text = _collapse_ws(piece)
                    if not any(ch.isalnum() for ch in entry_text):
                        raise InterestsError(lineno, "keyword has no word character")
                    entries.append(Entry(entry_text, False, weight))
            if not entries:
                raise InterestsError(lineno, "bullet gives no entry")
            for entry in entries:
                _add_entry(current, entry)
            continue
        # Prose and other lines are ignored.

    topics = tuple(Topic(bucket.name, bucket.weight, tuple(bucket.entries)) for bucket in buckets)
    avoid = None
    if avoid_bucket is not None:
        avoid = Topic(avoid_bucket.name, avoid_bucket.weight, tuple(avoid_bucket.entries))
    return Profile(topics=topics, avoid=avoid)


def score(item: Item, profile: Profile) -> Score:
    """Score one item against the profile, with a per-topic breakdown.

    Each entry is worth, depending on where it matches (see Matching in the module docstring):
      - TITLE_WEIGHT (2.0) when it matches item.title, whether or not it also matches the summary;
      - SUMMARY_WEIGHT (1.0) when it matches only item.summary;
      - 0 when it matches neither.
    That worth is multiplied by the entry's weight and by its topic's weight. An entry counts
    at most once, however often it occurs.

    A topic's score is the sum over its entries. `penalty` is the same sum over the avoid
    section (0.0 when profile.avoid is None). total = (sum of the topic scores) - penalty, so
    it can be negative. Nothing is rounded.

    Score.topics maps every topic name (the avoid section excluded) to its score, in profile
    order, including topics that scored 0.0. Score.matched maps each topic with at least one
    matching entry to the tuple of the texts of its matching entries, in entry order; topics
    with no match are absent. Score.avoided is the tuple of the texts of the matching avoid
    entries, in entry order.

    With the profile from the example in parse_interests(), an item titled
    "Function calling for tool use" with an empty summary scores
    Score(total=24.0, topics={"Agents": 24.0}, penalty=0.0,
          matched={"Agents": ("tool use", "function calling")}, avoided=()).
    """
    title = item.title or ""
    summary = item.summary or ""
    title_words = _word_tuple(title)
    summary_words = _word_tuple(summary)
    title_prepared = re.sub(r"\s+", " ", title.casefold())
    summary_prepared = re.sub(r"\s+", " ", summary.casefold())

    topics = {}
    matched = {}
    topic_total = 0.0
    for topic in profile.topics:
        value, texts = _score_entries(
            topic.entries,
            topic.weight,
            title_words,
            title_prepared,
            summary_words,
            summary_prepared,
        )
        topics[topic.name] = value
        topic_total += value
        if texts:
            matched[topic.name] = texts

    penalty = 0.0
    avoided = ()
    if profile.avoid is not None:
        penalty, avoided = _score_entries(
            profile.avoid.entries,
            profile.avoid.weight,
            title_words,
            title_prepared,
            summary_words,
            summary_prepared,
        )

    return Score(
        total=topic_total - penalty,
        topics=topics,
        penalty=penalty,
        matched=matched,
        avoided=avoided,
    )
