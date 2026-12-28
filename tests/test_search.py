import math
from datetime import UTC, date, datetime

from briefing.models import Item
from briefing.search import Query, SearchIndex, parse_query, tokenize


def utc(*a):
    return datetime(*a, tzinfo=UTC)


ITEMS = [
    Item(
        source="arxiv",
        url="https://e.example/0",
        title="Small models for tool calling",
        summary="We study how small language models call tools.",
        published=utc(2026, 12, 20, 9),
        tags=("cs.CL",),
    ),
    Item(
        source="hn",
        url="https://e.example/1",
        title="Show HN: a tiny search engine",
        summary="BM25 ranking over my notes, written for small models.",
        published=utc(2026, 12, 22, 9),
    ),
    Item(
        source="arxiv",
        url="https://e.example/2",
        title="A survey of retrieval",
        summary="Retrieval for small and large models, tool use included.",
        published=utc(2026, 12, 1, 9),
        tags=("cs.IR", "cs.CL"),
    ),
    Item(
        source="rss",
        url="https://e.example/3",
        title="Release notes",
        summary="Version 2 ships faster tool calling.",
        published=None,
    ),
    Item(
        source="arxiv",
        url="https://e.example/4",
        title="Models, small and large",
        summary="Comparing sizes.",
        published=utc(2026, 11, 30, 23),
        tags=("cs.LG",),
    ),
]


def bm25(items, position, tokens, k1=1.2, b=0.75):
    """The docstring formula, written out plainly."""

    def dl(it):
        return 2 * len(tokenize(it.title)) + len(tokenize(it.summary))

    n = len(items)
    avgdl = sum(dl(it) for it in items) / n
    it = items[position]
    total = 0.0
    for t in dict.fromkeys(tokens):
        df = sum(1 for x in items if t in tokenize(x.title) + tokenize(x.summary))
        tf = 2 * tokenize(it.title).count(t) + tokenize(it.summary).count(t)
        if tf:
            idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
            total += idf * tf * (k1 + 1) / (tf + k1 * (1 - b + b * dl(it) / avgdl))
    return round(total, 6)


def positions(hits):
    return [p for p, _ in hits]


def test_tokenize():
    assert tokenize("GPT-4o: Tool_Calling, 2x 2x!") == ["gpt", "4o", "tool", "calling", "2x", "2x"]
    assert tokenize("  ...  ") == []


def test_parse_full_query():
    q = parse_query("small models -survey source:ArXiv tag:cs.CL after:2026-12-01 before:2026-12-31")
    assert q == Query(
        terms=("small", "models"),
        excluded_terms=("survey",),
        sources=("arxiv",),
        tags=("cs.cl",),
        after=date(2026, 12, 1),
        before=date(2026, 12, 31),
    )


def test_parse_quotes_hyphens_and_unknown_fields():
    q = parse_query('"tool calling" gpt-4 "retrieval" foo:bar')
    assert q == Query(terms=("retrieval",), phrases=(("tool", "calling"), ("gpt", "4"), ("foo", "bar")))


def test_parse_ignores_malformed_parts():
    assert parse_query('source: after:yesterday before:2026-13-01 - ""') == Query()


def test_parse_unclosed_quote_runs_to_the_end():
    assert parse_query('rust "memory safety') == Query(terms=("rust",), phrases=(("memory", "safety"),))


def test_scores_follow_bm25_and_title_counts_double():
    index = SearchIndex(ITEMS)
    hits = index.search("tool")
    expected = sorted(((p, bm25(ITEMS, p, ["tool"])) for p in (0, 2, 3)), key=lambda h: -h[1])
    assert hits == expected
    assert positions(hits)[0] == 0  # the only title match


def test_every_term_is_required():
    assert sorted(positions(SearchIndex(ITEMS).search("small tool"))) == [0, 2]


def test_phrase_needs_adjacent_tokens():
    index = SearchIndex(ITEMS)
    hits = index.search('"small models"')
    assert sorted(positions(hits)) == [0, 1]
    assert dict(hits)[0] == bm25(ITEMS, 0, ["small", "models"])


def test_exclusions_and_source_filter():
    index = SearchIndex(ITEMS)
    assert sorted(positions(index.search("small -survey source:arxiv"))) == [0, 4]
    assert sorted(positions(index.search('small -"tool calling"'))) == [1, 2, 4]


def test_tag_and_date_filters():
    index = SearchIndex(ITEMS)
    assert sorted(positions(index.search("tag:cs.cl"))) == [0, 2]
    assert sorted(positions(index.search("models after:2026-12-01"))) == [0, 1, 2]
    assert sorted(positions(index.search("before:2026-12-10"))) == [2, 4]


def test_empty_query_lists_everything_newest_first():
    hits = SearchIndex(ITEMS).search("")
    assert hits == [(1, 0.0), (0, 0.0), (2, 0.0), (4, 0.0), (3, 0.0)]


def test_limit_and_query_object():
    index = SearchIndex(ITEMS)
    full = index.search("models", limit=None)
    assert len(full) == 4
    assert index.search(Query(terms=("models",)), limit=2) == full[:2]


def test_unknown_word_gives_nothing():
    assert SearchIndex(ITEMS).search("blockchain") == []
