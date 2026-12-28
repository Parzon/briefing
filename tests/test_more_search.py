import itertools
import math
import random
import time
from datetime import UTC, date, datetime, timedelta, timezone

import pytest

from briefing.models import Item
from briefing.search import Query, SearchIndex, parse_query, tokenize

IST = timezone(timedelta(hours=5, minutes=30))


def utc(*a):
    return datetime(*a, tzinfo=UTC)


def it(title, summary="", source="rss", published=None, tags=()):
    return Item(
        source=source,
        url="https://h.example/" + title,
        title=title,
        summary=summary,
        published=published,
        tags=tags,
    )


def pos(hits):
    return [p for p, _ in hits]


# ---------------------------------------------------------------- oracle (plain, slow)


def _has(tokens, phrase):
    n = len(phrase)
    return any(tuple(tokens[i : i + n]) == phrase for i in range(len(tokens) - n + 1))


def oracle(items, q, limit=20, k1=1.2, b=0.75, prepared=None):
    if prepared is None:
        prepared = [(tokenize(x.title), tokenize(x.summary)) for x in items]
    n = len(items)
    if n == 0:
        return []
    dls = [2 * len(t) + len(s) for t, s in prepared]
    avgdl = sum(dls) / n
    scored = list(dict.fromkeys(list(q.terms) + [t for p in q.phrases for t in p]))
    df = {t: sum(1 for ti, su in prepared if t in ti or t in su) for t in scored}
    out = []
    for i, (x, (ti, su)) in enumerate(zip(items, prepared, strict=False)):
        words = set(ti) | set(su)
        if any(t not in words for t in q.terms):
            continue
        if any(not (_has(ti, p) or _has(su, p)) for p in q.phrases):
            continue
        if any(t in words for t in q.excluded_terms):
            continue
        if any(_has(ti, p) or _has(su, p) for p in q.excluded_phrases):
            continue
        if q.sources and x.source.lower() not in q.sources:
            continue
        if any(tg not in {y.lower() for y in x.tags} for tg in q.tags):
            continue
        if q.after or q.before:
            if x.published is None:
                continue
            d = x.published.astimezone(UTC).date()
            if (q.after and d < q.after) or (q.before and d >= q.before):
                continue
        total = 0.0
        for t in scored:
            tf = 2 * ti.count(t) + su.count(t)
            if tf:
                idf = math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5))
                total += idf * tf * (k1 + 1) / (tf + k1 * (1 - b + b * dls[i] / avgdl))
        out.append((i, round(total, 6)))
    far = datetime(1, 1, 1, tzinfo=UTC)
    out.sort(key=lambda h: h[0])
    out.sort(key=lambda h: items[h[0]].published or far, reverse=True)
    out.sort(key=lambda h: h[1], reverse=True)
    return out if limit is None else out[:limit]


# ---------------------------------------------------------------- tokenize and parse


def test_tokenize_keeps_unicode_letters_and_splits_on_underscores():
    assert tokenize("Café naïve_Bayes, x2-Y3") == ["café", "naïve", "bayes", "x2", "y3"]


def test_quote_opens_inside_a_chunk():
    assert parse_query('abc"def ghi"jkl') == Query(terms=("abc", "jkl"), phrases=(("def", "ghi"),))


def test_minus_before_quote_negates_only_when_touching():
    assert parse_query('-"x y" - "a b" -') == Query(phrases=(("a", "b"),), excluded_phrases=(("x", "y"),))
    assert parse_query('-"Retrieval" "Augmented"') == Query(
        terms=("augmented",), excluded_terms=("retrieval",)
    )
    assert parse_query('x-"a b"') == Query(terms=("x",), phrases=(("a", "b"),))


def test_minus_chunks_are_never_fields():
    assert parse_query("-source:hn -gpt-4 --- -Rust --go") == Query(
        excluded_terms=("rust", "go"), excluded_phrases=(("source", "hn"), ("gpt", "4"))
    )


def test_dates_must_be_strict_and_real():
    assert (
        parse_query("after:20261201 after:2026-02-30 before:2026-1-05 after:2026-W01-1 before:2026-12-01x")
        == Query()
    )
    q = parse_query("after:2026-01-01 after:2026-02-01 after:bad before:2026-03-01 before:2026-02-29")
    assert (q.after, q.before) == (date(2026, 2, 1), date(2026, 3, 1))
    assert parse_query("before:2028-02-29").before == date(2028, 2, 29)


def test_field_edge_cases():
    q = parse_query(
        'source:"hacker news" source: tag:a:b SOURCE:HN source:hn http://example.com :foo Tag:CS.cl'
    )
    assert q == Query(
        terms=("foo",),
        phrases=(("hacker", "news"), ("http", "example", "com")),
        sources=("hn",),
        tags=("a:b", "cs.cl"),
    )


def test_source_value_is_not_tokenized():
    assert parse_query("source:Hacker-News").sources == ("hacker-news",)


def test_repeats_removed_in_first_seen_order():
    q = parse_query('b a b "x y" "X  Y" -c -c tag:T tag:t\tsource:hn\nsource:rss a')
    assert q == Query(
        terms=("b", "a"), phrases=(("x", "y"),), excluded_terms=("c",), tags=("t",), sources=("hn", "rss")
    )


def test_empty_quotes_and_punctuation_are_ignored_and_conflicts_kept():
    assert parse_query('"" "!!" ... "') == Query()
    assert parse_query("foo -foo") == Query(terms=("foo",), excluded_terms=("foo",))


# ---------------------------------------------------------------- matching


def test_phrase_must_not_span_title_and_summary():
    items = [it("deep", "learning is fun"), it("deep learning", "x"), it("intro", "deep learning now")]
    assert sorted(pos(SearchIndex(items).search('"deep learning"'))) == [1, 2]
    assert sorted(pos(SearchIndex(items).search("deep learning"))) == [0, 1, 2]


def test_phrase_with_repeated_tokens():
    items = [it("na na na batman"), it("na batman na"), it("na na", "batman")]
    assert pos(SearchIndex(items).search('"na na batman"')) == [0]


def test_excluded_phrase_only_removes_adjacent_tokens():
    items = [it("cats eat dog food"), it("cats", "food for a dog"), it("cats and dog, food")]
    assert sorted(pos(SearchIndex(items).search('cats -"dog food"'))) == [1]


def test_dates_use_utc_day_after_inclusive_before_exclusive():
    items = [
        it("a", published=utc(2026, 12, 1, 0, 0)),
        it("a", published=datetime(2026, 12, 1, 2, 0, tzinfo=IST)),  # 2026-11-30 20:30 UTC
        it("a", published=utc(2026, 12, 31, 23, 59)),
        it("a", published=None),
    ]
    index = SearchIndex(items)
    assert sorted(pos(index.search("a after:2026-12-01"))) == [0, 2]
    assert sorted(pos(index.search("a before:2026-12-01"))) == [1]
    assert pos(index.search("after:2026-12-01 before:2026-12-31")) == [0]
    assert index.search("after:2026-12-31 before:2026-12-01") == []


def test_sources_are_any_of_tags_are_all_of_ignoring_case():
    items = [
        it("x", source="HN", tags=("CS.CL",)),
        it("x", source="rss", tags=("cs.cl", "cs.ir")),
        it("x", source="arxiv", tags=("cs.IR", "cs.CL")),
        it("x", source="hn"),
    ]
    index = SearchIndex(items)
    assert sorted(pos(index.search("source:hn source:rss"))) == [0, 1, 3]
    assert sorted(pos(index.search("tag:cs.cl tag:CS.IR"))) == [1, 2]
    assert sorted(pos(index.search("tag:cs.cl source:hn"))) == [0]


def test_exclusions_only_query_keeps_everything_else():
    items = [
        it("rust tips", published=utc(2026, 1, 1)),
        it("go tips", published=utc(2026, 1, 3)),
        it("python tips", published=utc(2026, 1, 2)),
    ]
    assert SearchIndex(items).search("-rust") == [(1, 0.0), (2, 0.0)]
    assert SearchIndex(items).search("tips -tips") == []


# ---------------------------------------------------------------- scoring and order


def test_exact_scores_title_double_and_length():
    items = [it("rust"), it("", "rust rust go"), it("go", "python")]
    assert SearchIndex(items).search("rust") == [(0, 0.695131), (1, 0.624307)]
    assert SearchIndex(items, k1=2.0, b=0.0).search("rust") == [(0, 0.705005), (1, 0.705005)]


def test_phrase_tokens_count_once_and_idf_uses_all_items():
    items = [
        it("deep learning", "deep nets", source="hn"),
        it("learning to rank", "deep"),
        it("shallow learning", source="hn"),
        it("other"),
        it("learning learning"),
    ]
    index = SearchIndex(items)
    assert index.search('"deep learning" learning deep') == index.search("deep learning")[:1]
    assert index.search('"deep learning" learning deep')[0][1] == index.search("deep learning")[0][1]
    q = parse_query("learning source:hn")
    assert index.search(q) == oracle(items, q)
    assert len(index.search(q)) == 2


def test_ties_newest_first_then_undated_then_position():
    items = [
        it("alpha", published=utc(2026, 12, 1)),
        it("alpha"),
        it("alpha", published=utc(2026, 12, 5)),
        it("alpha", published=utc(2026, 12, 1)),
        it("alpha"),
        it("beta"),
        it("alpha", published=utc(2026, 12, 4, 21, 30)),
    ]
    assert pos(SearchIndex(items).search("alpha")) == [2, 6, 0, 3, 1, 4]


def test_list_changes_after_build_do_not_matter():
    items = [it("solar power", published=utc(2026, 5, 1)), it("wind power", published=utc(2026, 5, 2))]
    index = SearchIndex(items)
    before = index.search("power")
    items.append(it("power power power"))
    items[0] = it("nothing")
    assert index.search("power") == before
    items.clear()
    assert index.search("power") == before
    assert index.search("") == [(1, 0.0), (0, 0.0)]


def test_items_without_tokens_and_empty_index():
    items = [it(""), it("!!!", "...")]
    index = SearchIndex(items)
    assert index.search("") == [(0, 0.0), (1, 0.0)]
    assert index.search("x") == []
    assert SearchIndex([]).search("anything") == []
    assert SearchIndex([]).search("") == []


def test_limit_rules():
    items = [it(f"word {i}") for i in range(30)]
    index = SearchIndex(items)
    assert len(index.search("word")) == 20
    assert len(index.search("word", limit=None)) == 30
    assert index.search("word", limit=0) == []
    with pytest.raises(ValueError):
        index.search("word", limit=-1)


# ---------------------------------------------------------------- scale


def make_corpus(n, seed):
    rnd = random.Random(seed)
    vocab = [f"v{i}" for i in range(5000)]
    cum = list(itertools.accumulate(1 / (r + 1) for r in range(5000)))
    words = rnd.choices(vocab, cum_weights=cum, k=n * 48)
    start = datetime(2026, 1, 1, tzinfo=UTC)
    items = []
    for k in range(n):
        w = words[k * 48 : (k + 1) * 48]
        pub = None if rnd.random() < 0.05 else start + timedelta(minutes=rnd.randrange(525600))
        items.append(
            Item(
                source=rnd.choice(["arxiv", "hn", "rss"]),
                url=f"https://s.example/{k}",
                title=" ".join(w[:8]),
                summary=" ".join(w[8:]),
                published=pub,
                tags=tuple(rnd.sample(["cs.CL", "cs.LG", "cs.AI", "stat.ML"], rnd.randrange(3))),
            )
        )
    return items


def make_queries(items, count, seed):
    rnd = random.Random(seed)
    out = []
    for q in range(count):
        kind = q % 4
        if kind == 0:
            parts = [f"v{rnd.randrange(300, 3000)}", f"v{rnd.randrange(20, 3000)}"]
        elif kind == 1:
            t = items[rnd.randrange(len(items))].summary.split()
            pairs = [s for s in range(len(t) - 1) if max(int(t[s][1:]), int(t[s + 1][1:])) >= 300]
            s = rnd.choice(pairs) if pairs else 0
            parts = ['"' + " ".join(t[s : s + 2]) + '"', f"v{rnd.randrange(0, 40)}"]
        elif kind == 2:
            parts = [
                f"v{rnd.randrange(300, 3000)}",
                f"-v{rnd.randrange(0, 30)}",
                "source:" + rnd.choice(["arxiv", "hn"]),
            ]
        else:
            parts = [
                f"v{rnd.randrange(300, 2000)}",
                "after:2026-03-01",
                "tag:cs.CL",
                f"v{rnd.randrange(0, 20)}",
            ]
        out.append(" ".join(parts))
    return out


def test_thirty_thousand_items_and_a_thousand_queries_fast():
    items = make_corpus(30000, seed=21)
    queries = make_queries(items, 1000, seed=4)
    t0 = time.perf_counter()
    index = SearchIndex(items)
    built = time.perf_counter() - t0
    assert built < 10.0, f"building took {built:.1f} s"
    t0 = time.perf_counter()
    results = [index.search(q) for q in queries]
    spent = time.perf_counter() - t0
    assert spent < 1.5, f"1,000 queries took {spent:.2f} s (looking at every item per query will not pass)"
    assert sum(1 for r in results if r) > 500
    prepared = [(tokenize(x.title), tokenize(x.summary)) for x in items]
    for k in range(0, 1000, 67):
        assert results[k] == oracle(items, parse_query(queries[k]), prepared=prepared), queries[k]
