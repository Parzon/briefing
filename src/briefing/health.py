"""Has a source gone quiet? Judged by the days on which it could have had something, not by the calendar.

arXiv announces new papers at 20:00 in New York, Sunday to Thursday. In India that is the morning after, before the run
of 07:00, so a run on day D sees the announcement of the evening of D - 1. Nothing is announced after the batch of a
holiday: https://info.arxiv.org/help/availability.html , read on 29 December 2026.
"""

from collections.abc import Sequence
from datetime import date, timedelta

from briefing.store import Collection

HISTORY_DAYS = 45  # how far back a caller has to look; more than any limit below
QUIET_LIMITS = {"arxiv": 2, "hn": 3, "rss": 14}  # days in a row without anything new, by source type
DOWN_LIMIT = 3  # runs in a row in which nothing could be fetched

ARXIV_HOLIDAYS = frozenset(
    date.fromisoformat(day)
    for day in [
        "2026-01-01",
        "2026-01-19",
        "2026-06-19",
        "2026-07-03",
        "2026-09-07",
        "2026-10-12",
        "2026-11-11",
        "2026-11-26",
        "2026-12-25",
        "2027-01-01",
        "2027-01-18",
        "2027-02-15",
        "2027-05-31",
        "2027-06-18",
        "2027-07-05",
        "2027-09-06",
        "2027-10-11",
        "2027-11-11",
        "2027-11-25",
        "2027-12-24",
        "2027-12-31",
    ]
)
"""After 2027 the list must be continued. A holiday that is missing here is one quiet day, and one raises no alarm."""

FRIDAY, SUNDAY = 4, 6


def arxiv_announced_before(morning: date) -> bool:
    """Whether arXiv announced papers on the evening before this morning."""
    evening = morning - timedelta(days=1)
    if evening.weekday() == SUNDAY:
        # Sunday evening brings Friday's batch, so it is Friday's holiday that cancels it.
        return evening - timedelta(days=2) not in ARXIV_HOLIDAYS
    return evening.weekday() < FRIDAY and evening not in ARXIV_HOLIDAYS


def quiet_warning(name: str, source_type: str, history: Sequence[Collection]) -> str | None:
    """One sentence when the source seems dead, otherwise None.

    `history` holds what it brought on each day with a run, oldest first, today last. Days without a run say nothing
    about the source and are not in it. A down day is counted as down and not as quiet.
    """
    down_days = 0
    for collection in reversed(history):
        if not collection.is_down:
            break
        down_days += 1
    if down_days >= DOWN_LIMIT:
        return f"{name} could not be fetched in the last {down_days} runs."

    quiet_days = 0
    for collection in reversed(history):
        if collection.new_items > 0:
            break
        if not collection.is_down and _could_have_news(source_type, collection.day):
            quiet_days += 1
    if quiet_days >= QUIET_LIMITS[source_type]:
        kind = "announcement days" if source_type == "arxiv" else "days"
        return f"{name} brought nothing new on the last {quiet_days} {kind}. Is it still working?"
    return None


def _could_have_news(source_type: str, day: date) -> bool:
    return arxiv_announced_before(day) if source_type == "arxiv" else True
