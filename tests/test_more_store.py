from datetime import UTC, datetime

from briefing.models import Item
from briefing.store import Store


def utc(*a):
    return datetime(*a, tzinfo=UTC)


def test_unicode_and_long_text_roundtrip():
    s = Store()
    i = s.add(
        Item(
            source="rss",
            url="https://ex.example/ü?q=✓",
            title="Zoë’s “notes” — 数学",
            summary="x" * 5000,
            published=utc(2025, 1, 2, 3, 4, 5),
            external_id="e1",
            points=3,
        )
    )
    g = s.get(i)
    assert g.title == "Zoë’s “notes” — 数学"
    assert len(g.summary) == 5000
    assert g.published == utc(2025, 1, 2, 3, 4, 5)
    assert g.external_id == "e1" and g.points == 3


def test_same_url_under_another_source_is_a_second_row():
    s = Store()
    a = s.add(Item(source="rss", url="https://ex.example/p", title="t"))
    b = s.add(Item(source="hn", url="https://ex.example/p", title="t"))
    assert a != b and s.count() == 2


def test_since_boundary_is_inclusive_and_newest_first():
    s = Store()
    for h in (1, 2, 3, 4):
        s.add(Item(source="rss", url=f"https://ex.example/{h}", title=str(h), published=utc(2026, 5, 1, h)))
    assert [x.title for x in s.since(utc(2026, 5, 1, 2))] == ["4", "3", "2"]


def test_equal_dates_keep_insertion_order_and_points_never_drop():
    s = Store()
    d = utc(2026, 6, 1)
    ids = [
        s.add(Item(source="rss", url=f"https://ex.example/{n}", title=str(n), published=d, points=n))
        for n in (5, 6, 7)
    ]
    assert [x.id for x in s.all()] == ids
    again = s.add(Item(source="rss", url="https://ex.example/7", title="7", published=d, points=1))
    assert again == ids[2]
    assert s.get(ids[2]).points == 7 and s.count() == 3
