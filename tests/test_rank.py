from datetime import UTC, datetime

from briefing.models import Item
from briefing.rank import combined_score, rank

W = {"a": 2, "b": 1}


def test_combined_score_examples():
    assert combined_score({"a": 10, "b": 4}, W, points=250) == 8.5
    assert combined_score({"a": 10, "b": 4}, W) == 8.0
    assert combined_score({"a": 9}, W) == 6.0  # missing topic counts as 0
    assert combined_score({"a": 1, "b": 1}, W, points=5000) == 2.0  # bonus is capped at 1.0
    assert combined_score({"a": 1, "b": 1}, W, points=-10) == 1.0
    assert combined_score({"a": 5}, {}) == 0.0
    assert combined_score({"a": 1, "b": 2}, {"a": 1, "b": 2, "c": 4}) == 0.7143


def entry(source, n, a, b, points=0, day=20):
    published = datetime(2026, 12, day, tzinfo=UTC) if day else None
    return {
        "item": Item(
            source=source,
            url=f"https://{source}.example/{n}",
            title=f"{source} {n}",
            points=points,
            published=published,
        ),
        "scores": {"a": a, "b": b},
    }


def urls(entries):
    return [e["item"].url for e in entries]


def test_highest_score_first_and_score_attached():
    out = rank([entry("x", 1, 2, 2), entry("y", 1, 9, 9), entry("z", 1, 5, 5)], W)
    assert urls(out) == ["https://y.example/1", "https://z.example/1", "https://x.example/1"]
    assert [e["score"] for e in out] == [9.0, 5.0, 2.0]


def test_at_most_three_per_source():
    es = [entry("x", n, 10 - n, 0) for n in range(5)] + [entry("y", 1, 1, 0)]
    out = rank(es, W)
    assert urls(out) == [
        "https://x.example/0",
        "https://x.example/1",
        "https://x.example/2",
        "https://y.example/1",
    ]


def test_limit():
    es = [entry(f"s{n}", 1, 10 - n, 0) for n in range(8)]
    assert len(rank(es, W, limit=5)) == 5


def test_ties_newest_first_then_url_and_undated_last():
    es = [
        entry("b", 1, 5, 5, day=18),
        entry("a", 2, 5, 5, day=19),
        entry("c", 3, 5, 5, day=0),
        entry("a", 1, 5, 5, day=19),
    ]
    assert urls(rank(es, W)) == [
        "https://a.example/1",
        "https://a.example/2",
        "https://b.example/1",
        "https://c.example/3",
    ]


def test_input_is_not_changed_and_result_is_stable():
    es = [entry("x", 1, 3, 3), entry("y", 1, 7, 7)]
    first = rank(es, W)
    assert "score" not in es[0] and "score" not in es[1]
    assert urls(rank(list(reversed(es)), W)) == urls(first)
