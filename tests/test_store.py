from datetime import UTC, datetime, timedelta

from briefing.models import Item
from briefing.store import Store


def utc(*a):
    return datetime(*a, tzinfo=UTC)


def make(n, **kw):
    base = dict(
        source="arxiv",
        url=f"https://arxiv.org/abs/2612.{n:05d}",
        title=f"Paper {n}",
        summary="s",
        published=utc(2026, 12, 20, 12, 0) + timedelta(hours=n),
        external_id=f"2612.{n:05d}",
        points=0,
    )
    base.update(kw)
    return Item(**base)


def test_add_and_get_roundtrip():
    s = Store()
    i = s.add(make(1, points=7))
    got = s.get(i)
    assert got.id == i
    assert (got.source, got.url, got.title, got.summary, got.external_id, got.points) == (
        "arxiv",
        "https://arxiv.org/abs/2612.00001",
        "Paper 1",
        "s",
        "2612.00001",
        7,
    )
    assert got.published == utc(2026, 12, 20, 13, 0)
    assert got.published.tzinfo is not None


def test_same_item_twice_is_one_row():
    s = Store()
    a = s.add(make(1))
    b = s.add(make(1))
    assert a == b
    assert s.count() == 1


def test_same_item_keeps_highest_points():
    s = Store()
    s.add(make(1, points=5))
    i = s.add(make(1, points=40))
    s.add(make(1, points=12))
    assert s.get(i).points == 40


def test_missing_date_is_kept_as_none():
    s = Store()
    i = s.add(make(2, published=None))
    assert s.get(i).published is None


def test_get_unknown_returns_none():
    assert Store().get(999) is None


def test_all_is_newest_first_with_undated_last():
    s = Store()
    s.add(make(1))
    s.add(make(3))
    s.add(make(9, published=None))
    s.add(make(2))
    assert [x.title for x in s.all()] == ["Paper 3", "Paper 2", "Paper 1", "Paper 9"]


def test_since_excludes_older_and_undated():
    s = Store()
    for n in (1, 2, 3):
        s.add(make(n))
    s.add(make(9, published=None))
    assert [x.title for x in s.since(utc(2026, 12, 20, 14, 0))] == ["Paper 3", "Paper 2"]


def test_file_database_persists(tmp_path):
    p = str(tmp_path / "b.sqlite")
    s = Store(p)
    s.add(make(1))
    s.close()
    assert Store(p).count() == 1
