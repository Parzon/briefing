from datetime import UTC, date, datetime, timedelta, timezone

from briefing.models import Item
from briefing.weekly import report, top_items, trend, week_start, weekly_counts

IST = timezone(timedelta(hours=5, minutes=30))
MON = date(2026, 12, 21)  # a Monday


def utc(*a):
    return datetime(*a, tzinfo=UTC)


def item(source, title, when, points=0):
    return Item(
        source=source, url=f"https://{source}.example/{title}", title=title, published=when, points=points
    )


def test_week_start_is_judged_in_utc():
    assert week_start(utc(2026, 12, 21, 0, 0)) == MON
    assert week_start(utc(2026, 12, 27, 23, 59)) == MON
    # Monday 02:00 in India is still Sunday 20:30 in UTC, so it belongs to the week before
    assert week_start(datetime(2026, 12, 28, 2, 0, tzinfo=IST)) == MON


def sample():
    return [
        item("arxiv", "a1", utc(2026, 12, 14, 9), 5),
        item("arxiv", "a2", utc(2026, 12, 15, 9), 1),
        item("rss", "r1", utc(2026, 12, 16, 9), 2),
        item("arxiv", "a3", utc(2026, 12, 21, 9), 7),
        item("arxiv", "a4", utc(2026, 12, 22, 9), 7),
        item("arxiv", "a5", utc(2026, 12, 23, 9), 3),
        item("hn", "h1", utc(2026, 12, 24, 9), 90),
        item("hn", "undated", None, 999),
    ]


def test_counts_by_week_and_source():
    assert weekly_counts(sample()) == {date(2026, 12, 14): {"arxiv": 2, "rss": 1}, MON: {"arxiv": 3, "hn": 1}}


def test_counts_do_not_carry_over_between_calls():
    first = weekly_counts(sample())
    second = weekly_counts(sample())
    assert first == second == {date(2026, 12, 14): {"arxiv": 2, "rss": 1}, MON: {"arxiv": 3, "hn": 1}}


def test_top_items_order():
    # 90 points first; then the two with 7 points, newer first; undated items never appear
    assert [i.title for i in top_items(sample(), MON)] == ["h1", "a4", "a3"]


def test_top_items_ties_on_points_and_time_go_by_title():
    same = utc(2026, 12, 22, 12)
    items = [item("rss", "pear", same, 4), item("rss", "apple", same, 4), item("rss", "mango", same, 4)]
    assert [i.title for i in top_items(items, MON, n=2)] == ["apple", "mango"]


def test_top_items_leaves_out_the_next_monday():
    items = [
        item("rss", "this-week", utc(2026, 12, 27, 23), 1),
        item("rss", "next-week", utc(2026, 12, 28, 0), 50),
    ]
    assert [i.title for i in top_items(items, MON)] == ["this-week"]


def test_trend_against_the_week_before():
    assert trend(weekly_counts(sample()), MON) == {"arxiv": 50.0, "hn": None, "rss": -100.0}


def test_report_text():
    assert report(sample(), MON) == (
        "Week of 2026-12-21\n"
        "arxiv: 3 (+50.0%)\n"
        "hn: 1 (new)\n"
        "rss: 0 (-100.0%)\n"
        "Top items:\n"
        "1. h1 (90 points)\n"
        "2. a4 (7 points)\n"
        "3. a3 (7 points)\n"
    )
