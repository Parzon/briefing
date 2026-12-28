from datetime import UTC, date, datetime, timedelta, timezone

from briefing.models import Item
from briefing.weekly import report, top_items, trend, week_start, weekly_counts

PST = timezone(timedelta(hours=-8))
JAN4 = date(2027, 1, 4)


def utc(*a):
    return datetime(*a, tzinfo=UTC)


def item(source, title, when, points=0):
    return Item(
        source=source, url=f"https://{source}.example/{title}", title=title, published=when, points=points
    )


def test_week_start_other_zone_and_year_boundary():
    # Sunday 20:00 in California is already Monday 04:00 UTC
    assert week_start(datetime(2027, 1, 3, 20, 0, tzinfo=PST)) == JAN4
    assert week_start(utc(2027, 1, 1, 12)) == date(2026, 12, 28)
    assert week_start(utc(2027, 1, 10, 23, 59, 59)) == JAN4


def items():
    return [
        item("hn", "x", utc(2026, 12, 29, 1), 3),
        item("hn", "y", utc(2026, 12, 30, 1), 3),
        item("hn", "z", utc(2026, 12, 31, 1), 3),
        item("hn", "w", utc(2027, 1, 2, 1), 3),
        item("hn", "p", utc(2027, 1, 5, 1), 10),
        item("rss", "q", datetime(2027, 1, 3, 23, 0, tzinfo=PST), 8),
        item("rss", "n", None, 1),
    ]


def test_three_calls_give_the_same_counts():
    expected = {date(2026, 12, 28): {"hn": 4}, JAN4: {"hn": 1, "rss": 1}}
    assert weekly_counts(items()) == expected
    assert weekly_counts(items()) == expected
    assert weekly_counts([]) == {}
    assert weekly_counts(items()) == expected


def test_trend_drop_and_new_source():
    assert trend(weekly_counts(items()), JAN4) == {"hn": -75.0, "rss": None}
    assert trend(weekly_counts(items()), date(2026, 12, 28)) == {"hn": None}
    assert trend({}, JAN4) == {}


def test_top_items_uses_utc_weeks_and_limit():
    assert [i.title for i in top_items(items(), JAN4)] == ["p", "q"]
    assert [i.title for i in top_items(items(), date(2026, 12, 28), n=2)] == ["w", "z"]
    assert top_items(items(), date(2026, 6, 1)) == []


def test_report_with_a_drop_and_with_nothing():
    assert report(items(), JAN4) == (
        "Week of 2027-01-04\nhn: 1 (-75.0%)\nrss: 1 (new)\nTop items:\n1. p (10 points)\n2. q (8 points)\n"
    )
    assert report([], JAN4) == "Week of 2027-01-04\nTop items:\n(none)\n"
