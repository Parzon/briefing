"""Weekly "what changed" numbers. Weeks are ISO weeks judged in UTC and are named by their Monday."""
from datetime import date, datetime, timedelta, timezone

from briefing.models import Item


def week_start(d: datetime) -> date:
    """The Monday of the week that contains `d`, judged in UTC."""
    u = d.astimezone(timezone.utc).date()
    return u - timedelta(days=u.weekday())


def weekly_counts(items: list[Item]) -> dict:
    """{week_start: {source: number of items}}. Items without a date are ignored."""
    out = {}
    for it in items:
        if it.published is None:
            continue
        w = week_start(it.published)
        out.setdefault(w, {})
        out[w][it.source] = out[w].get(it.source, 0) + 1
    return out


def top_items(items: list[Item], week: date, n: int = 3) -> list[Item]:
    """The `n` items of that week with the most points. Ties: newest first, then title A to Z."""
    mine = [i for i in items if i.published is not None
            and week_start(i.published) == week]
    mine.sort(key=lambda i: i.title)
    mine.sort(key=lambda i: i.published, reverse=True)
    mine.sort(key=lambda i: i.points, reverse=True)
    return mine[:n]


def trend(counts: dict, week: date) -> dict:
    """Percent change per source against the week before: (this - before) / before * 100, one decimal.

    The result has every source seen in either week, in alphabetical order. The value is None
    when the source had nothing the week before, and -100.0 when it had items then and none now.
    """
    now = counts.get(week, {})
    before = counts.get(week - timedelta(days=7), {})
    out = {}
    for s in sorted(set(now) | set(before)):
        b, t = before.get(s, 0), now.get(s, 0)
        out[s] = None if b == 0 else round((t - b) / b * 100, 1)
    return out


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
    for s, pct in trend(counts, week).items():
        n = counts.get(week, {}).get(s, 0)
        lines.append(f"{s}: {n} ({'new' if pct is None else f'{pct:+.1f}%'})")
    lines.append("Top items:")
    top = top_items(items, week)
    if not top:
        lines.append("(none)")
    for k, it in enumerate(top, start=1):
        lines.append(f"{k}. {it.title} ({it.points} points)")
    return "\n".join(lines) + "\n"
