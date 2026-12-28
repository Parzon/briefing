"""Search the archive: a small query language, an index built once, and BM25 ranking.

Typical use:

    index = SearchIndex(items)                       # build once
    for position, score in index.search('"small models" -survey source:arxiv'):
        print(items[position].title, score)

Everything here is deterministic and uses the standard library only.
"""
import math
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Optional, Union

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

    terms: tuple = ()
    phrases: tuple = ()
    excluded_terms: tuple = ()
    excluded_phrases: tuple = ()
    sources: tuple = ()
    tags: tuple = ()
    after: Optional[date] = None
    before: Optional[date] = None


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
    terms: list[str] = []
    phrases: list[tuple] = []
    excluded_terms: list[str] = []
    excluded_phrases: list[tuple] = []
    sources: list[str] = []
    tags: list[str] = []
    seen_terms: set = set()
    seen_phrases: set = set()
    seen_excluded_terms: set = set()
    seen_excluded_phrases: set = set()
    seen_sources: set = set()
    seen_tags: set = set()
    after: Optional[date] = None
    before: Optional[date] = None

    def _add_required(tokens: list[str]) -> None:
        if len(tokens) == 1:
            if tokens[0] not in seen_terms:
                seen_terms.add(tokens[0])
                terms.append(tokens[0])
        elif len(tokens) >= 2:
            phrase = tuple(tokens)
            if phrase not in seen_phrases:
                seen_phrases.add(phrase)
                phrases.append(phrase)

    def _add_excluded(tokens: list[str]) -> None:
        if len(tokens) == 1:
            if tokens[0] not in seen_excluded_terms:
                seen_excluded_terms.add(tokens[0])
                excluded_terms.append(tokens[0])
        elif len(tokens) >= 2:
            phrase = tuple(tokens)
            if phrase not in seen_excluded_phrases:
                seen_excluded_phrases.add(phrase)
                excluded_phrases.append(phrase)

    def _valid_date(value: str) -> Optional[date]:
        if len(value) != 10 or value[4] != "-" or value[7] != "-":
            return None
        for idx in (0, 1, 2, 3, 5, 6, 8, 9):
            if not ("0" <= value[idx] <= "9"):
                return None
        try:
            return date(int(value[0:4]), int(value[5:7]), int(value[8:10]))
        except ValueError:
            return None

    i = 0
    n = len(text)
    negate_next_quoted = False
    while i < n:
        ch = text[i]
        if ch.isspace():
            i += 1
            continue
        if ch == '"':
            end = text.find('"', i + 1)
            if end == -1:
                content = text[i + 1:]
                i = n
            else:
                content = text[i + 1:end]
                i = end + 1
            tokens = tokenize(content)
            if negate_next_quoted:
                negate_next_quoted = False
                _add_excluded(tokens)
            else:
                _add_required(tokens)
            continue
        # Chunk: maximal run of non-whitespace, non-quote characters.
        j = i
        while j < n and not text[j].isspace() and text[j] != '"':
            j += 1
        chunk = text[i:j]
        next_ch = text[j] if j < n else None
        i = j
        if chunk == "-":
            if next_ch == '"':
                negate_next_quoted = True
            continue
        if chunk.startswith("-"):
            _add_excluded(tokenize(chunk[1:]))
            continue
        if ":" in chunk:
            name, _, value = chunk.partition(":")
            field = name.lower()
            if field in ("source", "tag", "after", "before"):
                if value == "":
                    continue
                if field == "source":
                    lowered = value.lower()
                    if lowered not in seen_sources:
                        seen_sources.add(lowered)
                        sources.append(lowered)
                elif field == "tag":
                    lowered = value.lower()
                    if lowered not in seen_tags:
                        seen_tags.add(lowered)
                        tags.append(lowered)
                elif field == "after":
                    parsed = _valid_date(value)
                    if parsed is not None:
                        after = parsed
                else:  # before
                    parsed = _valid_date(value)
                    if parsed is not None:
                        before = parsed
                continue
        _add_required(tokenize(chunk))

    return Query(
        terms=tuple(terms),
        phrases=tuple(phrases),
        excluded_terms=tuple(excluded_terms),
        excluded_phrases=tuple(excluded_phrases),
        sources=tuple(sources),
        tags=tuple(tags),
        after=after,
        before=before,
    )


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
        self._title_tokens: list[list[str]] = []
        self._summary_tokens: list[list[str]] = []
        self._tf: list[dict[str, int]] = []
        self._dl: list[int] = []
        self._source_lower: list[str] = []
        self._tags_lower: list[set[str]] = []
        self._published: list[Optional[datetime]] = []
        self._published_date: list[Optional[date]] = []
        self._postings: dict[str, set[int]] = {}

        total_dl = 0
        for position, item in enumerate(items):
            title_tokens = tokenize(item.title)
            summary_tokens = tokenize(item.summary)
            tf: dict[str, int] = {}
            for tok in title_tokens:
                tf[tok] = tf.get(tok, 0) + 2
            for tok in summary_tokens:
                tf[tok] = tf.get(tok, 0) + 1
            dl = 2 * len(title_tokens) + len(summary_tokens)
            total_dl += dl
            self._title_tokens.append(title_tokens)
            self._summary_tokens.append(summary_tokens)
            self._tf.append(tf)
            self._dl.append(dl)
            self._source_lower.append(item.source.lower() if isinstance(item.source, str) else item.source)
            self._tags_lower.append({t.lower() for t in item.tags if isinstance(t, str)})
            published = item.published
            if published is None:
                self._published.append(None)
                self._published_date.append(None)
            else:
                if published.tzinfo is None:
                    published_utc = published.replace(tzinfo=timezone.utc)
                else:
                    published_utc = published.astimezone(timezone.utc)
                self._published.append(published_utc)
                self._published_date.append(published_utc.date())
            for tok in tf:
                posting = self._postings.get(tok)
                if posting is None:
                    self._postings[tok] = {position}
                else:
                    posting.add(position)

        self._n = len(self._title_tokens)
        self._avgdl = (total_dl / self._n) if self._n else 0.0
        self._idf: dict[str, float] = {}
        if self._n:
            for tok, posting in self._postings.items():
                df = len(posting)
                self._idf[tok] = math.log(1 + (self._n - df + 0.5) / (df + 0.5))

    def search(self, query: Union[str, Query], limit: Optional[int] = 20) -> list[tuple[int, float]]:
        """Return up to `limit` results as (position in the original list, rounded score) pairs.

        `query` is a query string (parsed with parse_query) or a Query. `limit=None` returns every
        result, `limit=0` returns [], and a negative limit raises ValueError. An index over no
        items returns [] for every query.
        """
        if limit is not None and limit < 0:
            raise ValueError("limit must not be negative")
        if limit == 0 or self._n == 0:
            return []
        q: Query = parse_query(query) if isinstance(query, str) else query

        # Distinct scored tokens, first-seen order: terms, then phrase tokens.
        scored: list[str] = []
        seen_scored: set[str] = set()
        for tok in q.terms:
            if tok not in seen_scored:
                seen_scored.add(tok)
                scored.append(tok)
        for phrase in q.phrases:
            for tok in phrase:
                if tok not in seen_scored:
                    seen_scored.add(tok)
                    scored.append(tok)

        sources_set = {s.lower() for s in q.sources} if q.sources else None
        tags_needed = [t.lower() for t in q.tags] if q.tags else []
        excluded_terms_set = set(q.excluded_terms)
        phrases = q.phrases
        excluded_phrases = q.excluded_phrases

        def _passes_filters(position: int) -> bool:
            if sources_set is not None and self._source_lower[position] not in sources_set:
                return False
            if tags_needed:
                item_tags = self._tags_lower[position]
                for tag in tags_needed:
                    if tag not in item_tags:
                        return False
            if q.after is not None or q.before is not None:
                pub_date = self._published_date[position]
                if pub_date is None:
                    return False
                if q.after is not None and pub_date < q.after:
                    return False
                if q.before is not None and pub_date >= q.before:
                    return False
            return True

        def _has_phrase(seq: list[str], phrase) -> bool:
            m = len(phrase)
            if m == 0:
                return True
            if m > len(seq):
                return False
            first = phrase[0]
            for start in range(len(seq) - m + 1):
                if seq[start] == first and tuple(seq[start:start + m]) == tuple(phrase):
                    return True
            return False

        def _has_any_phrase(position: int, phrase_list) -> bool:
            title = self._title_tokens[position]
            summary = self._summary_tokens[position]
            for phrase in phrase_list:
                if _has_phrase(title, phrase) or _has_phrase(summary, phrase):
                    return True
            return False

        def _passes_exclusions(position: int) -> bool:
            tf = self._tf[position]
            for tok in excluded_terms_set:
                if tok in tf:
                    return False
            if excluded_phrases and _has_any_phrase(position, excluded_phrases):
                return False
            return True

        results: list[tuple[int, float]] = []

        if scored:
            # Any scored token absent from the whole index rules out every item.
            for tok in scored:
                if tok not in self._postings:
                    return []
            # Start from the smallest posting list, then verify the rest.
            smallest = min(scored, key=lambda t: len(self._postings[t]))
            candidates = self._postings[smallest]
            idfs = [self._idf[tok] for tok in scored]
            k1 = self.k1
            b = self.b
            avgdl = self._avgdl
            for position in candidates:
                tf = self._tf[position]
                # Must contain all scored tokens (hence all terms).
                ok = True
                for tok in scored:
                    if tok not in tf:
                        ok = False
                        break
                if not ok:
                    continue
                if phrases:
                    title = self._title_tokens[position]
                    summary = self._summary_tokens[position]
                    for phrase in phrases:
                        if not (_has_phrase(title, phrase) or _has_phrase(summary, phrase)):
                            ok = False
                            break
                    if not ok:
                        continue
                if not _passes_filters(position):
                    continue
                if not _passes_exclusions(position):
                    continue
                if avgdl == 0:
                    score = 0.0
                else:
                    dl = self._dl[position]
                    denom_base = k1 * (1 - b + b * dl / avgdl)
                    total = 0.0
                    for tok, idf in zip(scored, idfs):
                        tf_val = tf.get(tok, 0)
                        if tf_val > 0:
                            total += idf * tf_val * (k1 + 1) / (tf_val + denom_base)
                    score = round(total, 6)
                results.append((position, score))
        else:
            for position in range(self._n):
                if not _passes_filters(position):
                    continue
                if not _passes_exclusions(position):
                    continue
                results.append((position, 0.0))

        def _sort_key(hit: tuple[int, float]):
            position, score = hit
            published = self._published[position]
            if published is None:
                return (-score, 1, 0.0, position)
            return (-score, 0, -published.timestamp(), position)

        results.sort(key=_sort_key)
        if limit is not None:
            results = results[:limit]
        return results
