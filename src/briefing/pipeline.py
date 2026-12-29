"""From stored items to the day's digest entries."""

from typing import Any

from briefing.dedupe import dedupe
from briefing.models import Item
from briefing.rank import rank
from briefing.reader import parse_reply

_ScoredEntry = dict[str, Item | dict[str, int] | str]
_DigestEntry = dict[str, Item | str | float]


def _published_timestamp(item: Item) -> float:
    return item.published.timestamp() if item.published is not None else float("-inf")


def _scored_entry(item: Item, parsed: dict[str, Any]) -> _ScoredEntry:
    return {
        "item": item,
        "scores": parsed["scores"],
        "summary": parsed["summary"],
        "reason": parsed["reason"],
    }


def _classify_item(item: Item, topics: list[str], replies: dict[str, str]) -> _ScoredEntry | None:
    reply = replies.get(item.url)
    if reply is None:
        return None
    parsed = parse_reply(reply, topics)
    if parsed is None:
        return None
    return _scored_entry(item, parsed)


def _split_scored_and_unscored(
    items: list[Item],
    weights: dict[str, int | float],
    replies: dict[str, str],
) -> tuple[list[_ScoredEntry], list[Item]]:
    topics = list(weights)
    scored: list[_ScoredEntry] = []
    unscored: list[Item] = []
    for item in dedupe(items):
        entry = _classify_item(item, topics, replies)
        if entry is None:
            unscored.append(item)
        else:
            scored.append(entry)
    return scored, unscored


def _ranked_entries(
    scored: list[_ScoredEntry],
    weights: dict[str, int | float],
    limit: int,
) -> list[_DigestEntry]:
    entries: list[_DigestEntry] = []
    for ranked in rank(scored, weights, limit=limit):
        entries.append(
            {
                "item": ranked["item"],
                "summary": ranked["summary"],
                "reason": ranked["reason"],
                "score": ranked["score"],
            }
        )
    return entries


def _sort_unscored(unscored: list[Item]) -> None:
    # Stable sorts, least significant tie-breaker first.
    unscored.sort(key=lambda item: item.url)
    unscored.sort(key=_published_timestamp, reverse=True)


def _unscored_entry(item: Item) -> _DigestEntry:
    return {
        "item": item,
        "summary": "(no summary)",
        "reason": "not scored",
        "score": 0.0,
    }


def _fill_with_unscored(unscored: list[Item], entries_count: int, limit: int) -> list[_DigestEntry]:
    if entries_count >= limit:
        return []
    _sort_unscored(unscored)
    return [_unscored_entry(item) for item in unscored[: limit - entries_count]]


def build_digest(
    items: list[Item],
    weights: dict[str, int | float],
    replies: dict[str, str],
    limit: int = 10,
) -> list[dict[str, Item | str | float]]:
    """Turn collected items into the entries that briefing.email_render takes.

    `weights` maps topic to weight. `replies` maps an item's url to the reader model's raw
    reply text (an item with no key in `replies` simply has no reply).

    1. Remove duplicates with briefing.dedupe.dedupe(items).
    2. For each remaining item, check its reply with briefing.reader.parse_reply(reply, topics),
       where topics is list(weights). An item with no reply or an invalid reply is "unscored".
    3. Rank the scored items with briefing.rank.rank(entries, weights, limit=limit).
    4. If that gives fewer than `limit` entries, fill up with the unscored items, newest
       `published` first, items with no date last, ties by url ascending.

    Each returned entry is {"item": Item, "summary": str, "reason": str, "score": float}.
    For a scored item, summary and reason come from the checked reply and score from rank().
    For an unscored item: summary "(no summary)", reason "not scored", score 0.0.
    """
    scored, unscored = _split_scored_and_unscored(items, weights, replies)
    entries = _ranked_entries(scored, weights, limit=limit)
    entries.extend(_fill_with_unscored(unscored, len(entries), limit))
    return entries
