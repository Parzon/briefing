"""From stored items to the day's digest entries."""

from briefing.dedupe import dedupe
from briefing.rank import rank
from briefing.reader import parse_reply


def build_digest(items, weights: dict, replies: dict, limit: int = 10) -> list[dict]:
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
    topics = list(weights)
    scored = []
    unscored = []
    for item in dedupe(items):
        if item.url not in replies:
            unscored.append(item)
            continue
        parsed = parse_reply(replies[item.url], topics)
        if parsed is None:
            unscored.append(item)
            continue
        scored.append(
            {
                "item": item,
                "scores": parsed["scores"],
                "summary": parsed["summary"],
                "reason": parsed["reason"],
            }
        )

    entries = [
        {
            "item": entry["item"],
            "summary": entry["summary"],
            "reason": entry["reason"],
            "score": entry["score"],
        }
        for entry in rank(scored, weights, limit=limit)
    ]

    if len(entries) < limit:
        unscored.sort(key=lambda item: item.url)
        unscored.sort(
            key=lambda item: (
                item.published.timestamp() if item.published is not None else float("-inf")
            ),
            reverse=True,
        )
        for item in unscored[: limit - len(entries)]:
            entries.append(
                {
                    "item": item,
                    "summary": "(no summary)",
                    "reason": "not scored",
                    "score": 0.0,
                }
            )
    return entries
