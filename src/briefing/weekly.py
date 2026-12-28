"""Weekly "what changed" numbers. Weeks are ISO weeks judged in UTC and are named by their Monday."""

from datetime import UTC, date, datetime, timedelta

from briefing.models import Item


def week_start(d: datetime) -> date:
    """The Monday of the week that contains `d`, judged in UTC."""
    u = d.astimezone(UTC).date()
    return u - timedelta(days=u.weekday())


def _increment_count(counts: dict[date, dict[str, int]], week: date, source: str) -> None:
    by_source = counts.setdefault(week, {})
    by_source[source] = by_source.get(source, 0) + 1


def weekly_counts(items: list[Item]) -> dict[date, dict[str, int]]:
    """{week_start: {source: number of items}}. Items without a date are ignored."""
    counts: dict[date, dict[str, int]] = {}
    for item in items:
        if item.published is None:
            continue
        _increment_count(counts, week_start(item.published), item.source)
    return counts


def _is_in_week(item: Item, week: date) -> bool:
    return item.published is not None and week_start(item.published) == week


def _published_timestamp(item: Item) -> float:
    return item.published.timestamp() if item.published is not None else float("-inf")


def _sort_top_items(mine: list[Item]) -> None:
    # Stable sorts, least significant tie-breaker first.
    mine.sort(key=lambda item: item.title)
    mine.sort(key=_published_timestamp, reverse=True)
    mine.sort(key=lambda item: item.points, reverse=True)


def top_items(items: list[Item], week: date, n: int = 3) -> list[Item]:
    """The `n` items of that week with the most points. Ties: newest first, then title A to Z."""
    mine = [item for item in items if _is_in_week(item, week)]
    _sort_top_items(mine)
    return mine[:n]


def _previous_week(week: date) -> date:
    return week - timedelta(days=7)


def _percent_change(before_count: int, this_count: int) -> float | None:
    if before_count == 0:
        return None
    return round((this_count - before_count) / before_count * 100, 1)


def trend(counts: dict[date, dict[str, int]], week: date) -> dict[str, float | None]:
    """Percent change per source against the week before: (this - before) / before * 100, one decimal.

    The result has every source seen in either week, in alphabetical order. The value is None
    when the source had nothing the week before, and -100.0 when it had items then and none now.
    """
    now = counts.get(week, {})
    before = counts.get(_previous_week(week), {})
    out: dict[str, float | None] = {}
    for source in sorted(set(now) | set(before)):
        out[source] = _percent_change(before.get(source, 0), now.get(source, 0))
    return out


def _source_line(source: str, count: int, percent_change: float | None) -> str:
    change = "new" if percent_change is None else f"{percent_change:+.1f}%"
    return f"{source}: {count} ({change})"


def _top_item_lines(top: list[Item]) -> list[str]:
    if not top:
        return ["(none)"]
    return [f"{number}. {item.title} ({item.points} points)" for number, item in enumerate(top, start=1)]


def report(items: list[Item], week: date) -> str:
    """Plain-text weekly report.

        Week of 2026-12-21
        arxiv: 12 (+20.0%)
        hn: 3 (new)
        rss: 0 (-100.0%)
        Top items:
        1. <title> (<points> points)

    One line per source from trend(), in its order; the change is "new" when trend gives None,
    otherwise the percentage with an explicit sign and one decimal. Top items are numbered from 1;
    when there are none the line "(none)" is printed instead. The text ends with one newline.
    """
    counts = weekly_counts(items)
    lines = [f"Week of {week.isoformat()}"]
    for source, percent_change in trend(counts, week).items():
        lines.append(_source_line(source, counts.get(week, {}).get(source, 0), percent_change))
    lines.append("Top items:")
    lines.extend(_top_item_lines(top_items(items, week)))
    return "\n".join(lines) + "\n"
