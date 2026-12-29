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
    entries: tuple[Entry, ...] = ()


@dataclass(frozen=True)
class Profile:
    """Topics in order of their first heading; `avoid` is None when the file has no avoid heading."""

    topics: tuple[Topic, ...] = ()
    avoid: Topic | None = None


@dataclass
class Score:
    """The result of score(); see its docstring."""

    total: float
    topics: dict[str, float] = field(default_factory=dict)
    penalty: float = 0.0
    matched: dict[str, tuple[str, ...]] = field(default_factory=dict)
    avoided: tuple[str, ...] = ()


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


def _extract_weight(text: str, lineno: int) -> tuple[str, float, bool]:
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


def _split_commas(text: str) -> list[str]:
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


def _word_tuple(text: str) -> tuple[str, ...]:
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


_EntryKey = tuple[bool, str | tuple[str, ...]]


class _Bucket:
    __slots__ = ("name", "weight", "entries", "seen")

    def __init__(self, name: str, weight: float) -> None:
        self.name: str = name
        self.weight: float = weight
        self.entries: list[Entry] = []
        self.seen: dict[_EntryKey, int] = {}


def _entry_key(entry: Entry) -> _EntryKey:
    return (True, _phrase_key(entry.text)) if entry.phrase else (False, _word_tuple(entry.text))


def _add_entry(bucket: _Bucket, entry: Entry) -> None:
    key = _entry_key(entry)
    index = bucket.seen.get(key)
    if index is None:
        bucket.seen[key] = len(bucket.entries)
        bucket.entries.append(entry)
    elif entry.weight > bucket.entries[index].weight:
        existing = bucket.entries[index]
        bucket.entries[index] = Entry(existing.text, existing.phrase, entry.weight)


def _keyword_matches(entry_words: tuple[str, ...], text_words: tuple[str, ...]) -> bool:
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


@dataclass(frozen=True)
class _PreparedText:
    words: tuple[str, ...]
    prepared: str


@dataclass(frozen=True)
class _PreparedItem:
    title: _PreparedText
    summary: _PreparedText


def _prepare_text(text: str) -> _PreparedText:
    return _PreparedText(words=_word_tuple(text), prepared=re.sub(r"\s+", " ", text.casefold()))


def _prepare_item(item: Item) -> _PreparedItem:
    return _PreparedItem(title=_prepare_text(item.title or ""), summary=_prepare_text(item.summary or ""))


def _entry_matches(entry: Entry, text: _PreparedText) -> bool:
    if entry.phrase:
        return _phrase_matches(_phrase_key(entry.text), text.prepared)
    return _keyword_matches(_word_tuple(entry.text), text.words)


def _score_entries(
    entries: tuple[Entry, ...], topic_weight: float, prepared: _PreparedItem
) -> tuple[float, tuple[str, ...]]:
    total = 0.0
    matched: list[str] = []
    for entry in entries:
        if _entry_matches(entry, prepared.title):
            total += TITLE_WEIGHT * entry.weight * topic_weight
            matched.append(entry.text)
        elif _entry_matches(entry, prepared.summary):
            total += SUMMARY_WEIGHT * entry.weight * topic_weight
            matched.append(entry.text)
    return total, tuple(matched)


@dataclass
class _ParseState:
    buckets: list[_Bucket] = field(default_factory=list)
    by_name: dict[str, _Bucket] = field(default_factory=dict)
    avoid_bucket: _Bucket | None = None
    current: _Bucket | None = None


def _is_bullet(line: str) -> bool:
    return line in ("-", "*") or (len(line) > 1 and line[0] in "-*" and line[1].isspace())


def _parse_heading(line: str, lineno: int) -> tuple[str, float, bool]:
    rest, weight, has_weight = _extract_weight(line.lstrip("#"), lineno)
    name = _collapse_ws(rest)
    if not name:
        raise InterestsError(lineno, "empty heading")
    return name, weight, has_weight


def _open_avoid(state: _ParseState, name: str, weight: float, has_weight: bool) -> None:
    bucket = state.avoid_bucket
    if bucket is None:
        bucket = _Bucket(name, weight)
        state.avoid_bucket = bucket
    elif has_weight:
        bucket.weight = weight
    state.current = bucket


def _open_topic(state: _ParseState, name: str, weight: float, has_weight: bool) -> None:
    bucket = state.by_name.get(name.casefold())
    if bucket is None:
        bucket = _Bucket(name, weight)
        state.by_name[name.casefold()] = bucket
        state.buckets.append(bucket)
    elif has_weight:
        bucket.weight = weight
    state.current = bucket


def _handle_heading(state: _ParseState, line: str, lineno: int) -> None:
    name, weight, has_weight = _parse_heading(line, lineno)
    if name.casefold() == "avoid":
        _open_avoid(state, name, weight, has_weight)
    else:
        _open_topic(state, name, weight, has_weight)


def _is_quoted_phrase(piece: str) -> bool:
    return len(piece) >= 2 and piece[0] == '"' and piece[-1] == '"' and piece.count('"') == 2


def _phrase_entry(piece: str, weight: float, lineno: int) -> Entry:
    text = _collapse_ws(piece[1:-1])
    if not text:
        raise InterestsError(lineno, "empty phrase")
    return Entry(text, True, weight)


def _keyword_entry(piece: str, weight: float, lineno: int) -> Entry:
    text = _collapse_ws(piece)
    if not any(ch.isalnum() for ch in text):
        raise InterestsError(lineno, "keyword has no word character")
    return Entry(text, False, weight)


def _entry_from_piece(piece: str, weight: float, lineno: int) -> Entry | None:
    if not piece:
        return None
    if _is_quoted_phrase(piece):
        return _phrase_entry(piece, weight, lineno)
    if '"' in piece:
        raise InterestsError(lineno, "malformed quoted phrase")
    return _keyword_entry(piece, weight, lineno)


def _parse_bullet_entries(content: str, weight: float, lineno: int) -> list[Entry]:
    entries: list[Entry] = []
    for raw_piece in _split_commas(content):
        entry = _entry_from_piece(raw_piece.strip(), weight, lineno)
        if entry is not None:
            entries.append(entry)
    return entries


def _handle_bullet(state: _ParseState, line: str, lineno: int) -> None:
    bucket = state.current
    if bucket is None:
        raise InterestsError(lineno, "bullet before any heading")
    content, weight, _has_weight = _extract_weight(line[1:].strip(), lineno)
    entries = _parse_bullet_entries(content, weight, lineno)
    if not entries:
        raise InterestsError(lineno, "bullet gives no entry")
    for entry in entries:
        _add_entry(bucket, entry)


def _topic_from_bucket(bucket: _Bucket) -> Topic:
    return Topic(bucket.name, bucket.weight, tuple(bucket.entries))


def _build_profile(state: _ParseState) -> Profile:
    topics = tuple(_topic_from_bucket(bucket) for bucket in state.buckets)
    avoid = _topic_from_bucket(state.avoid_bucket) if state.avoid_bucket is not None else None
    return Profile(topics=topics, avoid=avoid)


def parse_interests(text: str) -> Profile:
    """Parse an interests.md text into a Profile, following the rules in the module docstring.

    Raises InterestsError (with the line number) for the malformed cases listed there.

    parse_interests("# Agents (x2)\\n- tool use, \\"function calling\\" (x3)\\n") == Profile(
        topics=(Topic("Agents", 2.0, (Entry("tool use", False, 3.0),
                                      Entry("function calling", True, 3.0))),),
        avoid=None)
    """
    state = _ParseState()
    for lineno, raw_line in enumerate(_strip_comments(text).splitlines(), 1):
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("#"):
            _handle_heading(state, line, lineno)
        elif _is_bullet(line):
            _handle_bullet(state, line, lineno)
        # Prose and other lines are ignored.
    return _build_profile(state)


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
    prepared = _prepare_item(item)
    topics: dict[str, float] = {}
    matched: dict[str, tuple[str, ...]] = {}
    topic_total = 0.0
    for topic in profile.topics:
        value, texts = _score_entries(topic.entries, topic.weight, prepared)
        topics[topic.name] = value
        topic_total += value
        if texts:
            matched[topic.name] = texts

    penalty = 0.0
    avoided: tuple[str, ...] = ()
    if profile.avoid is not None:
        penalty, avoided = _score_entries(profile.avoid.entries, profile.avoid.weight, prepared)

    return Score(
        total=topic_total - penalty,
        topics=topics,
        penalty=penalty,
        matched=matched,
        avoided=avoided,
    )
