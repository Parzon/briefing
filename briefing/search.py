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
from datetime import date, timezone
from typing import Optional, Union

from briefing.models import Item


def tokenize(text: str) -> list[str]:
    """Lower-case the text and return its runs of letters and digits, in order.

    Exactly `re.findall(r"[^\\W_]+", text.lower())`: underscores, punctuation and
    whitespace all separate tokens, and repeated tokens are kept.

    tokenize("GPT-4o: Tool_Calling, 2x 2x!") == ["gpt", "4o", "tool", "calling", "2x", "2x"]
    """
    raise NotImplementedError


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
    raise NotImplementedError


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
        raise NotImplementedError

    def search(self, query: Union[str, Query], limit: Optional[int] = 20) -> list[tuple[int, float]]:
        """Return up to `limit` results as (position in the original list, rounded score) pairs.

        `query` is a query string (parsed with parse_query) or a Query. `limit=None` returns every
        result, `limit=0` returns [], and a negative limit raises ValueError. An index over no
        items returns [] for every query.
        """
        raise NotImplementedError
