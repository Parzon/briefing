"""Turn scores into the day's list. Plain code: the model never picks the final list."""


def combined_score(scores: dict, weights: dict, points: int = 0) -> float:
    """Weighted mean of the topic scores, plus a small popularity bonus.

    mean = sum(scores.get(topic, 0) * weight) / sum(weights) over the topics in `weights`
           (0.0 when `weights` is empty or sums to 0)
    bonus = min(max(points, 0), 500) / 500          (so at most 1.0)
    Result is mean + bonus, rounded to 4 decimal places.

    combined_score({"a": 10, "b": 4}, {"a": 2, "b": 1}, points=250) == 8.5
    """
    total_weight = sum(weights.values())
    if not weights or total_weight == 0:
        mean = 0.0
    else:
        mean = sum(scores.get(topic, 0) * weight for topic, weight in weights.items()) / total_weight
    bonus = min(max(points, 0), 500) / 500
    return round(mean + bonus, 4)


def rank(entries: list[dict], weights: dict, limit: int = 10, per_source: int = 3) -> list[dict]:
    """Pick the day's items.

    Each entry is {"item": Item, "scores": {topic: int}}. Return up to `limit` entries,
    highest combined_score first (using item.points), with at most `per_source` entries
    from any one item.source. Ties are broken by item.published, newest first (items with
    no date last), then by item.url ascending. Each returned entry is a copy of the input
    entry with an added key "score" holding its combined score. The same input always
    gives the same output.
    """
    decorated = [
        (entry, combined_score(entry["scores"], weights, points=entry["item"].points))
        for entry in entries
    ]

    # Stable sorts, least significant tie-breaker first.
    decorated.sort(key=lambda pair: pair[0]["item"].url)
    decorated.sort(
        key=lambda pair: (
            pair[0]["item"].published.timestamp()
            if pair[0]["item"].published is not None
            else float("-inf")
        ),
        reverse=True,
    )
    decorated.sort(key=lambda pair: pair[1], reverse=True)

    result: list[dict] = []
    counts: dict[str, int] = {}
    for entry, score in decorated:
        if len(result) >= limit:
            break
        source = entry["item"].source
        if counts.get(source, 0) >= per_source:
            continue
        counts[source] = counts.get(source, 0) + 1
        result.append({**entry, "score": score})
    return result
