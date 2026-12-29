"""A quiet source is only suspicious on days when it could have had something."""

from datetime import date, timedelta

import pytest
from world import FEED, PAPERS, World, meta, papers

from briefing.health import arxiv_announced_before, quiet_warning
from briefing.models import Collection


def history(first, *counts):
    """One run a day from `first` on. None is a day without a run, "down" a day when the fetch failed."""
    return [
        Collection(
            first + timedelta(days=number), "s", 0, count if count != "down" else 0, count == "down", True
        )
        for number, count in enumerate(counts)
        if count is not None
    ]


@pytest.mark.parametrize(
    ("morning", "announced"),
    [
        ("2026-12-21", True),  # Monday: the announcement of Sunday evening
        ("2026-12-24", True),
        ("2026-12-25", True),  # Friday morning: Thursday evening was normal
        ("2026-12-26", False),  # Saturday
        ("2026-12-27", False),  # Sunday
        ("2026-12-28", False),  # Monday: no batch of Friday 25 December
        ("2026-12-29", True),  # the batches around Christmas go out on Monday evening
        ("2027-01-04", False),  # the same for Friday 1 January
        ("2027-01-05", True),
        ("2026-11-27", False),  # the evening of Thanksgiving Thursday
        ("2026-11-30", True),
        ("2026-09-08", False),  # a Monday holiday
    ],
)
def test_arxiv_announcement_days(morning, announced):
    assert arxiv_announced_before(date.fromisoformat(morning)) is announced


def test_christmas_and_the_weekend_raise_no_alarm():
    # Friday 25 December brings the last papers, then nothing until Tuesday 29 December.
    assert quiet_warning("papers", "arxiv", history(date(2026, 12, 25), 40, 0, 0, 0)) is None


def test_one_quiet_announcement_day_is_no_alarm_and_two_are():
    monday = date(2027, 1, 11)
    assert quiet_warning("papers", "arxiv", history(monday, 40, 0)) is None
    warning = quiet_warning("papers", "arxiv", history(monday, 40, 0, 0))
    assert warning == "papers brought nothing new on the last 2 announcement days. Is it still working?"


def test_a_weekend_between_two_quiet_days_does_not_reset_the_count():
    friday = date(2027, 1, 15)
    assert quiet_warning("p", "arxiv", history(friday, 0, 0, 0)) is None
    assert quiet_warning("p", "arxiv", history(friday, 0, 0, 0, 0)) is not None


def test_days_without_a_run_say_nothing():
    monday = date(2027, 1, 11)
    assert quiet_warning("p", "arxiv", history(monday, 5, None, None, None, 0)) is None
    assert quiet_warning("p", "arxiv", []) is None


def test_other_sources_have_their_own_patience():
    start = date(2027, 1, 1)
    assert quiet_warning("n", "hn", history(start, 1, 0, 0)) is None
    assert quiet_warning("n", "hn", history(start, 1, 0, 0, 0)) is not None
    assert quiet_warning("b", "rss", history(start, 1, *[0] * 13)) is None
    assert quiet_warning("b", "rss", history(start, 1, *[0] * 14)) is not None


def test_a_source_that_is_down_is_told_apart_from_a_quiet_one():
    start = date(2027, 1, 11)
    assert quiet_warning("p", "arxiv", history(start, 9, "down", "down")) is None
    assert quiet_warning("p", "arxiv", history(start, 9, "down", "down", "down")) == (
        "p could not be fetched in the last 3 runs."
    )
    assert quiet_warning("p", "arxiv", history(start, 9, "down", "down", "down", 0)) is None


def test_the_warning_reaches_the_digest_and_a_second_look_is_not_a_quiet_day(tmp_path):
    world = World()
    tuesday = date(2027, 1, 5)
    world.run(tmp_path, tuesday)
    world.run(tmp_path, tuesday, force=True)  # finds nothing new, but the day had news
    assert meta(tmp_path, tuesday)["sources"] == {"papers": 0, "blogs": {FEED: 0}}
    world.pages[PAPERS] = papers()
    digests = []
    for days in (1, 2):
        day = tuesday + timedelta(days=days)
        world.run(tmp_path, day)
        digests.append((tmp_path / "outbox" / day.isoformat() / "digest.txt").read_text())
    assert "Notes" not in digests[0]
    assert "- papers brought nothing new on the last 2 announcement days." in digests[1]
