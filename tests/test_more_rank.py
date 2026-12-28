from datetime import UTC, datetime

from briefing.models import Item
from briefing.rank import combined_score, rank


def test_more_scores():
    assert combined_score({"x": 3, "y": 6, "z": 9}, {"x": 1, "y": 1, "z": 1}) == 6.0
    assert combined_score({"x": 3, "y": 6, "z": 9}, {"x": 1, "y": 1, "z": 1}, points=100) == 6.2
    assert combined_score({}, {"x": 1}) == 0.0
    assert combined_score({"x": 7}, {"x": 0}) == 0.0
    assert combined_score({"x": 10}, {"x": 3}, points=500) == 11.0
    assert combined_score({"x": 1, "y": 0}, {"x": 1, "y": 2}) == 0.3333


def entry(source, n, x, points=0, day=1):
    published = datetime(2026, 11, day, tzinfo=UTC) if day else None
    return {
        "item": Item(
            source=source, url=f"https://{source}.example/{n}", title="t", points=points, published=published
        ),
        "scores": {"x": x},
    }


def urls(es):
    return [e["item"].url for e in es]


def test_one_per_source_and_limit_zero():
    es = [entry("a", 1, 9), entry("a", 2, 8), entry("b", 1, 7), entry("b", 2, 6), entry("c", 1, 5)]
    assert urls(rank(es, {"x": 1}, per_source=1)) == [
        "https://a.example/1",
        "https://b.example/1",
        "https://c.example/1",
    ]
    assert rank(es, {"x": 1}, limit=0) == []


def test_points_break_into_the_order():
    es = [entry("a", 1, 5), entry("b", 1, 5, points=250), entry("c", 1, 6)]
    out = rank(es, {"x": 1})
    assert urls(out) == ["https://c.example/1", "https://b.example/1", "https://a.example/1"]
    assert [e["score"] for e in out] == [6.0, 5.5, 5.0]


def test_cap_applies_before_limit_and_skipped_items_do_not_count():
    es = [entry("a", n, 10) for n in range(1, 6)] + [entry("b", 1, 1), entry("c", 1, 2)]
    out = rank(es, {"x": 1}, limit=4, per_source=2)
    assert urls(out) == [
        "https://a.example/1",
        "https://a.example/2",
        "https://c.example/1",
        "https://b.example/1",
    ]


def test_tie_order_dated_before_undated_then_url():
    es = [entry("d", 2, 4, day=0), entry("d", 1, 4, day=0), entry("e", 1, 4, day=3), entry("f", 1, 4, day=9)]
    assert urls(rank(es, {"x": 1})) == [
        "https://f.example/1",
        "https://e.example/1",
        "https://d.example/1",
        "https://d.example/2",
    ]
