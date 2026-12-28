"""Search the archive: a small query language, an index built once, and BM25 ranking.

Typical use:

    index = SearchIndex(items)                       # build once
    for position, score in index.search('"small models" -survey source:arxiv'):
        print(items[position].title, score)

Everything here is deterministic and uses the standard library only.
"""

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime

from briefing.models import Item


def tokenize(text: str) -> list[str]:
    """Lower-case the text and return its runs of letters and digits, in order.

    Exactly `re.findall(r"[^\\W_]+", text.lower())`: underscores, punctuation and
    whitespace all separate tokens, and repeated tokens are kept.

    tokenize("GPT-4o: Tool_Calling, 2x 2x!") == ["gpt", "4o", "tool", "calling", "2x", "2x"]
    """
    return re.findall(r"[^\W_]+", text.lower())


@dataclass(frozen=True)
class Query:
    """A parsed query. Every tuple keeps the order of first appearance and holds no repeats.

    terms:            required single tokens, e.g. ("bm25", "ranking")
    phrases:          required phrases, each a tuple of two or more tokens, e.g. (("small", "models"),)
    excluded_terms:   single tokens that must not occur
    excluded_phrases: phrases (tuples of two or more tokens) that must not occur
    sources:          lower-cased source names; an item must have one of them (empty = any source)
    tags:             lower-cased tags; an item must have every one of them
    after:            keep items published on this UTC date or later (None = no limit)
    before:           keep items published strictly before this UTC date (None = no limit)
    """

    terms: tuple[str, ...] = ()
    phrases: tuple[tuple[str, ...], ...] = ()
    excluded_terms: tuple[str, ...] = ()
    excluded_phrases: tuple[tuple[str, ...], ...] = ()
    sources: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()
    after: date | None = None
    before: date | None = None


@dataclass
class _QueryBuilder:
    """Parts of a query collected while scanning, before first-seen de-duplication."""

    terms: list[str] = field(default_factory=list)
    phrases: list[tuple[str, ...]] = field(default_factory=list)
    excluded_terms: list[str] = field(default_factory=list)
    excluded_phrases: list[tuple[str, ...]] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    after: date | None = None
    before: date | None = None


def _build_query(builder: _QueryBuilder) -> Query:
    return Query(
        terms=tuple(dict.fromkeys(builder.terms)),
        phrases=tuple(dict.fromkeys(builder.phrases)),
        excluded_terms=tuple(dict.fromkeys(builder.excluded_terms)),
        excluded_phrases=tuple(dict.fromkeys(builder.excluded_phrases)),
        sources=tuple(dict.fromkeys(builder.sources)),
        tags=tuple(dict.fromkeys(builder.tags)),
        after=builder.after,
        before=builder.before,
    )


def _add_tokens(builder: _QueryBuilder, tokens: list[str], *, excluded: bool) -> None:
    if not tokens:
        return
    if len(tokens) == 1:
        if excluded:
            builder.excluded_terms.append(tokens[0])
        else:
            builder.terms.append(tokens[0])
        return
    phrase = tuple(tokens)
    if excluded:
        builder.excluded_phrases.append(phrase)
    else:
        builder.phrases.append(phrase)


def _parse_date_value(value: str) -> date | None:
    if len(value) != 10 or value[4] != "-" or value[7] != "-":
        return None
    if not all("0" <= value[index] <= "9" for index in (0, 1, 2, 3, 5, 6, 8, 9)):
        return None
    try:
        return date(int(value[0:4]), int(value[5:7]), int(value[8:10]))
    except ValueError:
        return None


def _apply_date_field(builder: _QueryBuilder, field_name: str, value: str) -> None:
    parsed = _parse_date_value(value)
    if parsed is None:
        return
    if field_name == "after":
        builder.after = parsed
    else:
        builder.before = parsed


def _add_field_value(builder: _QueryBuilder, field_name: str, value: str) -> None:
    if value == "":
        return
    if field_name == "source":
        builder.sources.append(value.lower())
    elif field_name == "tag":
        builder.tags.append(value.lower())
    else:
        _apply_date_field(builder, field_name, value)


def _handle_field_chunk(builder: _QueryBuilder, chunk: str) -> bool:
    if ":" not in chunk:
        return False
    name, _, value = chunk.partition(":")
    field_name = name.lower()
    if field_name not in ("source", "tag", "after", "before"):
        return False
    _add_field_value(builder, field_name, value)
    return True


def _handle_chunk(builder: _QueryBuilder, chunk: str, next_character: str | None) -> bool:
    """Handle one unquoted chunk; report whether a following quoted part is negated."""
    if chunk == "-":
        return next_character == '"'
    if chunk.startswith("-"):
        _add_tokens(builder, tokenize(chunk[1:]), excluded=True)
        return False
    if _handle_field_chunk(builder, chunk):
        return False
    _add_tokens(builder, tokenize(chunk), excluded=False)
    return False


def _handle_quoted_part(builder: _QueryBuilder, content: str, negated: bool) -> None:
    _add_tokens(builder, tokenize(content), excluded=negated)


def _read_chunk(text: str, start: int) -> tuple[str, int]:
    end = start
    while end < len(text) and not text[end].isspace() and text[end] != '"':
        end += 1
    return text[start:end], end


def _read_quoted(text: str, start: int) -> tuple[str, int]:
    end = text.find('"', start + 1)
    if end == -1:
        return text[start + 1 :], len(text)
    return text[start + 1 : end], end + 1


def parse_query(text: str) -> Query:
    """Parse a query string. It never raises: malformed parts are handled as stated here.

    Reading the text, left to right:
    1. Whitespace (str.isspace) separates parts.
    2. A double quote `"` opens a quoted part, which ends at the next `"`; if there is no
       closing quote it runs to the end of the text. A quote opens a quoted part wherever it
       appears, even in the middle of other characters: `abc"def ghi"jkl` is the chunk `abc`,
       the quoted part `def ghi`, then the chunk `jkl`.
    3. Outside quotes, a chunk is a maximal run of characters that are neither whitespace
       nor `"`.

    Every chunk or quoted part becomes tokens with tokenize(). By number of tokens:
    0 tokens: ignored; 1 token: a term; 2 or more tokens: a phrase of those tokens in order.
    So `gpt-4` is the phrase ("gpt", "4") and `"retrieval"` is the term "retrieval".

    A chunk is handled by the first rule that applies:
    a. The chunk is exactly `-`: if the very next character is `"`, the quoted part that follows
       is negated (its term or phrase goes to excluded_terms or excluded_phrases); otherwise the
       chunk is ignored. `- "x y"` (with a space) is an ordinary required phrase.
    b. The chunk starts with `-`: the rest of the chunk (after that one `-`) is tokenized and goes
       to excluded_terms (1 token) or excluded_phrases (2 or more). Field syntax is NOT recognised
       after `-`: `-source:hn` excludes the phrase ("source", "hn").
    c. The chunk contains `:` and the text before the first `:`, lower-cased, is one of
       source, tag, after, before: a field filter whose value is everything after the first `:`.
       An empty value means the chunk is ignored.
       - source:VALUE adds VALUE.lower() to sources (not tokenized: `source:Hacker-News` gives "hacker-news").
       - tag:VALUE adds VALUE.lower() to tags (`tag:cs.CL` gives "cs.cl"; `tag:a:b` gives "a:b").
       - after:VALUE / before:VALUE: VALUE must be exactly four ASCII digits, `-`, two ASCII digits,
         `-`, two ASCII digits, and a real calendar date; otherwise the chunk is ignored
         (`after:20261201`, `after:2026-02-30` and `after:yesterday` are all ignored). When the
         same field is given more than once, the last valid one wins.
       Field values cannot be quoted: in `source:"hacker news"` the chunk `source:` has an empty
       value and is ignored, and "hacker news" is an ordinary required phrase.
    d. Anything else is ordinary words (a term or phrase as above). A chunk with an unknown
       field name is ordinary words too: `http://example.com` is the phrase ("http", "example", "com").

    Field names are case-insensitive (`SOURCE:ArXiv` gives the source "arxiv").
    A term that is both required and excluded stays in both tuples.
    """
    builder = _QueryBuilder()
    negate_next_quoted = False
    position = 0
    while position < len(text):
        character = text[position]
        if character.isspace():
            position += 1
            continue
        if character == '"':
            content, position = _read_quoted(text, position)
            _handle_quoted_part(builder, content, negated=negate_next_quoted)
            negate_next_quoted = False
            continue
        chunk, position = _read_chunk(text, position)
        next_character = text[position] if position < len(text) else None
        negate_next_quoted = _handle_chunk(builder, chunk, next_character)
    return _build_query(builder)


@dataclass(frozen=True)
class _IndexedItem:
    """The parts of one item the index needs, copied at build time."""

    title_tokens: list[str]
    summary_tokens: list[str]
    term_frequencies: dict[str, int]
    document_length: int
    source_lower: str
    tags_lower: set[str]
    published: datetime | None
    published_date: date | None


def _term_frequencies(title_tokens: list[str], summary_tokens: list[str]) -> dict[str, int]:
    frequencies: dict[str, int] = {}
    for token in title_tokens:
        frequencies[token] = frequencies.get(token, 0) + 2
    for token in summary_tokens:
        frequencies[token] = frequencies.get(token, 0) + 1
    return frequencies


def _published_utc(published: datetime | None) -> tuple[datetime | None, date | None]:
    if published is None:
        return None, None
    published_utc = published.replace(tzinfo=UTC) if published.tzinfo is None else published.astimezone(UTC)
    return published_utc, published_utc.date()


def _indexed_item(item: Item) -> _IndexedItem:
    title_tokens = tokenize(item.title)
    summary_tokens = tokenize(item.summary)
    published, published_date = _published_utc(item.published)
    return _IndexedItem(
        title_tokens=title_tokens,
        summary_tokens=summary_tokens,
        term_frequencies=_term_frequencies(title_tokens, summary_tokens),
        document_length=2 * len(title_tokens) + len(summary_tokens),
        source_lower=item.source.lower() if isinstance(item.source, str) else item.source,
        tags_lower={tag.lower() for tag in item.tags if isinstance(tag, str)},
        published=published,
        published_date=published_date,
    )


def _build_postings(entries: list[_IndexedItem]) -> dict[str, set[int]]:
    postings: dict[str, set[int]] = {}
    for position, entry in enumerate(entries):
        for token in entry.term_frequencies:
            posting = postings.get(token)
            if posting is None:
                postings[token] = {position}
            else:
                posting.add(position)
    return postings


def _compute_idf(postings: dict[str, set[int]], item_count: int) -> dict[str, float]:
    return {
        token: math.log(1 + (item_count - len(posting) + 0.5) / (len(posting) + 0.5))
        for token, posting in postings.items()
    }


@dataclass(frozen=True)
class _SearchCriteria:
    """A query normalised for matching and scoring, with defaults resolved once."""

    scored_tokens: tuple[str, ...]
    phrases: tuple[tuple[str, ...], ...]
    excluded_terms: frozenset[str]
    excluded_phrases: tuple[tuple[str, ...], ...]
    sources: frozenset[str] | None
    tags: tuple[str, ...]
    after: date | None
    before: date | None


def _make_search_criteria(query: Query) -> _SearchCriteria:
    return _SearchCriteria(
        scored_tokens=tuple(
            dict.fromkeys([*query.terms, *(token for phrase in query.phrases for token in phrase)])
        ),
        phrases=query.phrases,
        excluded_terms=frozenset(query.excluded_terms),
        excluded_phrases=query.excluded_phrases,
        sources=frozenset(source.lower() for source in query.sources) if query.sources else None,
        tags=tuple(tag.lower() for tag in query.tags) if query.tags else (),
        after=query.after,
        before=query.before,
    )


def _has_phrase(sequence: list[str], phrase: Sequence[str]) -> bool:
    phrase_length = len(phrase)
    if phrase_length == 0:
        return True
    if phrase_length > len(sequence):
        return False
    first = phrase[0]
    phrase_tuple = tuple(phrase)
    for start in range(len(sequence) - phrase_length + 1):
        if sequence[start] == first and tuple(sequence[start : start + phrase_length]) == phrase_tuple:
            return True
    return False


def _has_any_phrase(entry: _IndexedItem, phrases: tuple[tuple[str, ...], ...]) -> bool:
    return any(
        _has_phrase(entry.title_tokens, phrase) or _has_phrase(entry.summary_tokens, phrase)
        for phrase in phrases
    )


def _contains_all_scored(entry: _IndexedItem, criteria: _SearchCriteria) -> bool:
    return all(token in entry.term_frequencies for token in criteria.scored_tokens)


def _matches_all_phrases(entry: _IndexedItem, criteria: _SearchCriteria) -> bool:
    return all(
        _has_phrase(entry.title_tokens, phrase) or _has_phrase(entry.summary_tokens, phrase)
        for phrase in criteria.phrases
    )


def _passes_date_limits(entry: _IndexedItem, criteria: _SearchCriteria) -> bool:
    if criteria.after is None and criteria.before is None:
        return True
    if entry.published_date is None:
        return False
    return (criteria.after is None or entry.published_date >= criteria.after) and (
        criteria.before is None or entry.published_date < criteria.before
    )


def _passes_filters(entry: _IndexedItem, criteria: _SearchCriteria) -> bool:
    if criteria.sources is not None and entry.source_lower not in criteria.sources:
        return False
    if any(tag not in entry.tags_lower for tag in criteria.tags):
        return False
    return _passes_date_limits(entry, criteria)


def _passes_exclusions(entry: _IndexedItem, criteria: _SearchCriteria) -> bool:
    if any(token in entry.term_frequencies for token in criteria.excluded_terms):
        return False
    return not (criteria.excluded_phrases and _has_any_phrase(entry, criteria.excluded_phrases))


class SearchIndex:
    """An index over a list of items, built once in the constructor.

    The index keeps its own copy of what it needs: changing, adding to or clearing the list
    after the constructor returns does not change any search result.

    Each item's text is its title and its summary, tokenized separately with tokenize().

    Matching. An item is a result of a query when all of these hold:
    - every term occurs in the title or the summary;
    - every phrase occurs as consecutive tokens inside the title, or inside the summary
      (a phrase that would run from the end of the title into the summary does NOT match);
    - no excluded term occurs in the title or the summary;
    - no excluded phrase occurs (same rule as for phrases);
    - if sources is not empty, item.source.lower() is one of them;
    - every tag in tags equals, ignoring case, one of item.tags;
    - if after is set: published is not None and the UTC calendar date of published
      (published.astimezone(timezone.utc).date()) is on or after `after`;
    - if before is set: published is not None and that UTC date is strictly before `before`.
    A query with no terms and no phrases matches every item that passes the other rules.

    Scoring (BM25, natural logarithm). The scored tokens are the distinct tokens among the terms
    and the tokens of all phrases (each distinct token counts once; excluded ones never count).
    With N = number of items in the index (all of them, whatever the query):
        df(t)  = number of items whose title or summary contains t
        idf(t) = ln(1 + (N - df(t) + 0.5) / (df(t) + 0.5))
        tf(t)  = 2 * (count of t in the title) + (count of t in the summary)
        dl     = 2 * (number of title tokens) + (number of summary tokens)
        avgdl  = mean of dl over all N items
        score  = sum over scored tokens t with tf(t) > 0 of
                 idf(t) * tf(t) * (k1 + 1) / (tf(t) + k1 * (1 - b + b * dl / avgdl))
    The returned score is round(score, 6); with no scored tokens every score is 0.0.
    Never divide by zero: when avgdl is 0 no item has any token, so no term can match.

    Ordering: rounded score, highest first; then published, newest first, with items whose
    published is None after all dated ones; then position in the original list, lowest first.

    Performance: building the index over 30,000 items (titles of about 8 words, summaries of
    about 40) must take under 10 seconds, and after that 1,000 queries, each containing at least
    one term or phrase token that occurs in at most 2% of the items, must take under 1.5 seconds
    in total. Looking at every item for every query is too slow: keep an inverted index
    (token -> items containing it) and only consider items that contain all scored tokens.
    """

    def __init__(self, items: list[Item], k1: float = 1.2, b: float = 0.75):
        self.k1 = k1
        self.b = b
        # Copy everything needed into our own structures, so later changes
        # to the caller's list (or to the items' fields) have no effect.
        self._entries = [_indexed_item(item) for item in items]
        self._postings = _build_postings(self._entries)
        self._n = len(self._entries)
        self._avgdl = sum(entry.document_length for entry in self._entries) / self._n if self._n else 0.0
        self._idf = _compute_idf(self._postings, self._n)

    def _score_entry(self, entry: _IndexedItem, criteria: _SearchCriteria, idfs: list[float]) -> float:
        if self._avgdl == 0:
            return 0.0
        denominator_base = self.k1 * (1 - self.b + self.b * entry.document_length / self._avgdl)
        total = 0.0
        for token, idf in zip(criteria.scored_tokens, idfs, strict=True):
            term_frequency = entry.term_frequencies.get(token, 0)
            if term_frequency > 0:
                total += idf * term_frequency * (self.k1 + 1) / (term_frequency + denominator_base)
        return round(total, 6)

    def _search_scored(self, criteria: _SearchCriteria) -> list[tuple[int, float]]:
        if any(token not in self._postings for token in criteria.scored_tokens):
            return []
        smallest_token = min(criteria.scored_tokens, key=lambda token: len(self._postings[token]))
        idfs = [self._idf[token] for token in criteria.scored_tokens]
        results: list[tuple[int, float]] = []
        for position in self._postings[smallest_token]:
            entry = self._entries[position]
            if not _contains_all_scored(entry, criteria):
                continue
            if not _matches_all_phrases(entry, criteria):
                continue
            if not _passes_filters(entry, criteria):
                continue
            if not _passes_exclusions(entry, criteria):
                continue
            results.append((position, self._score_entry(entry, criteria, idfs)))
        return results

    def _search_unscored(self, criteria: _SearchCriteria) -> list[tuple[int, float]]:
        return [
            (position, 0.0)
            for position, entry in enumerate(self._entries)
            if _passes_filters(entry, criteria) and _passes_exclusions(entry, criteria)
        ]

    def _sort_key(self, hit: tuple[int, float]) -> tuple[float, int, float, int]:
        position, score = hit
        published = self._entries[position].published
        if published is None:
            return (-score, 1, 0.0, position)
        return (-score, 0, -published.timestamp(), position)

    def search(self, query: str | Query, limit: int | None = 20) -> list[tuple[int, float]]:
        """Return up to `limit` results as (position in the original list, rounded score) pairs.

        `query` is a query string (parsed with parse_query) or a Query. `limit=None` returns every
        result, `limit=0` returns [], and a negative limit raises ValueError. An index over no
        items returns [] for every query.
        """
        if limit is not None and limit < 0:
            raise ValueError("limit must not be negative")
        if limit == 0 or self._n == 0:
            return []
        parsed_query: Query = parse_query(query) if isinstance(query, str) else query
        criteria = _make_search_criteria(parsed_query)
        results = self._search_scored(criteria) if criteria.scored_tokens else self._search_unscored(criteria)
        results.sort(key=self._sort_key)
        if limit is not None:
            results = results[:limit]
        return results
