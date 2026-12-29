"""Does the model pick better than plain keywords? Both orders of the same labelled entries, side by side.

The labels file is a JSON list of {"url", "title", "grade"}: 2 belongs in the digest, 1 touches a topic, 0 does not.
"""

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from briefing import evaluate, interests, rank
from briefing.models import Item

FIRST = 10
Scores = dict[str, int | float]


@dataclass(frozen=True)
class Result:
    """How one order did. "Strict" counts only grade 2 as right, "loose" also grade 1."""

    name: str
    strict: float
    loose: float
    ndcg: float
    strict_with_source_limit: float | None  # None for an order of ties, where the limit has no average


def read_labels(path: Path) -> dict[str, int]:
    """The grade of each url. Raises ValueError for anything but the format above."""
    labels: dict[str, int] = {}
    for row in json.loads(path.read_text(encoding="utf-8")):
        if (
            not isinstance(row, dict)
            or not isinstance(row.get("url"), str)
            or row.get("grade") not in (0, 1, 2)
        ):
            raise ValueError(f"not a label: {row!r}")
        labels[row["url"]] = row["grade"]
    return labels


def keyword_scores(items: Sequence[Item], interests_text: str) -> Scores:
    """The score of the plain keyword rules, by url."""
    profile = interests.parse_interests(interests_text)
    return {item.url: interests.score(item, profile).total for item in items}


def model_scores(
    items: Sequence[Item], topic_scores: Mapping[str, dict[str, int]], weights: dict[str, float], order: str
) -> Scores:
    """The score by which the digest orders entries, by url. Entries whose answer was refused are absent."""
    return {
        item.url: rank.ORDERS[order](topic_scores[item.url], weights, item.points)
        for item in items
        if item.url in topic_scores
    }


def judge(
    name: str, scores: Scores, labels: Mapping[str, int], items: Sequence[Item], per_source: int
) -> Result:
    """Every number for one order. Entries without a score are never picked, and a missing pick counts as wrong."""
    strict = {url: int(grade == 2) for url, grade in labels.items()}
    capped = _within_source_limit(scores, items, per_source)
    return Result(
        name=name,
        strict=evaluate.precision_at_k(scores, strict, FIRST),
        loose=evaluate.precision_at_k(scores, dict(labels), FIRST),
        ndcg=evaluate.ndcg_at_k(scores, dict(labels), FIRST),
        strict_with_source_limit=evaluate.precision_at_k(capped, strict, FIRST),
    )


def _within_source_limit(scores: Scores, items: Sequence[Item], per_source: int) -> Scores:
    """Only the entries that a digest could show: the best `per_source` of each source, ties broken as `rank` does."""
    entries = [{"item": item, "scores": {"all": scores[item.url]}} for item in items if item.url in scores]
    kept = rank.rank(_without_points(entries), {"all": 1}, limit=len(entries), per_source=per_source)
    return {entry["item"].url: entry["score"] for entry in kept}


def _without_points(entries: list[dict]) -> list[dict]:
    # the points are already in the score, or left out of it on purpose
    return [{**entry, "item": _pointless(entry["item"])} for entry in entries]


def _pointless(item: Item) -> Item:
    return Item(source=item.source, url=item.url, title=item.title, published=item.published)


def judge_blind(labels: Mapping[str, int], items: Sequence[Item]) -> Result:
    """What picking blindly gives on average: all entries tied."""
    return replace(
        judge("blind", dict.fromkeys(labels, 0), labels, items, FIRST), strict_with_source_limit=None
    )


def table(results: Sequence[Result], labels: Mapping[str, int]) -> str:
    """The results as a Markdown table under a line about the labels."""
    grades = [sum(1 for grade in labels.values() if grade == value) for value in (2, 1, 0)]
    lines = [
        f"{len(labels)} labelled entries: {grades[0]} of grade 2, {grades[1]} of grade 1, {grades[2]} of grade 0.",
        "",
        f"| Order | Precision at {FIRST}, grade 2 | the same, limit per source | Precision at {FIRST}, grade 1 or 2 | nDCG at {FIRST} |",
        "|---|---|---|---|---|",
    ]
    lines.extend(
        f"| {r.name} | {r.strict:.2f} | {_number(r.strict_with_source_limit)} | {r.loose:.2f} | {r.ndcg:.2f} |"
        for r in results
    )
    return "\n".join(lines) + "\n"


def _number(value: float | None) -> str:
    return "" if value is None else f"{value:.2f}"


Ask = Callable[[Item], dict[str, int] | None]


def compare(
    items: Sequence[Item],
    labels: Mapping[str, int],
    *,
    interests_text: str,
    weights: dict[str, float],
    per_source: int,
    ask: Ask,
) -> str:
    """The whole comparison as text. `ask` gives the topic scores of an entry, or None when there are none."""
    # the same link can come from two sources; it has one label, so it is one entry
    labelled = list({item.url: item for item in reversed(items) if item.url in labels}.values())[::-1]
    pool = {item.url: labels[item.url] for item in labelled}
    topic_scores = {item.url: scores for item in labelled if (scores := ask(item)) is not None}
    orders = {
        **{f"model, {name}": model_scores(labelled, topic_scores, weights, name) for name in rank.ORDERS},
        "keywords": keyword_scores(labelled, interests_text),
    }
    results = [judge(name, scores, pool, labelled, per_source) for name, scores in orders.items()]
    results.append(judge_blind(pool, labelled))
    refused = len(labelled) - len(topic_scores)
    return table(results, pool) + f"\nWithout a score from the model: {refused} entries.\n"
