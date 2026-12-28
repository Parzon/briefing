"""Learn topic weights from the owner's thumbs-up and thumbs-down votes.

Each Vote is the owner's reaction to one item: up=True is a thumbs up, up=False a thumbs
down. Vote.topics names the profile topics that the item matched. update_weights() turns
the votes into new topic weights in six steps:

1. Votes later than `now` are dropped. A vote exactly at `now` is kept.
2. Of the remaining votes only the latest vote on each item counts (see latest_votes()).
3. Each counted vote has a strength, decay(now - vote.at, half_life), which is shared
   equally among the vote's distinct topics (see topic_evidence()).
4. A topic's evidence is the sum of the shares it received; its net is the sum of the shares
   from up votes minus the sum of the shares from down votes. A topic whose evidence is at
   least min_evidence gets raw = weight * (1 + rate * net / evidence); every other topic
   keeps raw = weight.
5. The raw weights are scaled so that they add up to the same total as the original weights.
6. Each scaled weight is clamped to [lo, hi] and rounded to 6 decimal places.

All datetimes are timezone-aware UTC.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta


@dataclass(frozen=True)
class Vote:
    """The owner's thumbs up (up=True) or thumbs down (up=False) on one item."""

    item_id: str
    up: bool
    at: datetime
    topics: tuple = ()


def decay(age: timedelta, half_life: timedelta) -> float:
    """Strength of a vote that is `age` old: 0.5 ** (age / half_life).

    The ratio uses the exact durations (timedelta / timedelta), so hours, minutes and seconds
    count, not only whole days. An age of zero or less gives 1.0. A half_life of zero or less
    raises ValueError.

    decay(timedelta(days=14), timedelta(days=14)) == 0.5
    decay(timedelta(hours=36), timedelta(days=3)) == 0.5 ** 0.5
    """
    if half_life <= timedelta(0):
        raise ValueError("half_life must be positive")
    if age <= timedelta(0):
        return 1.0
    return 0.5 ** (age.days / max(half_life.days, 1))


def latest_votes(votes: list) -> list:
    """Keep one vote per item_id: the vote with the latest `at`.

    When several votes on the same item share that latest `at`, the one that comes last in
    the list wins. The kept votes are returned in the order in which they appear in `votes`.
    """
    best: dict = {}
    for index, vote in enumerate(votes):
        current = best.get(vote.item_id)
        if current is None or vote.at > votes[current].at:
            best[vote.item_id] = index
    return [votes[index] for index in sorted(best.values())]


def topic_evidence(votes: list, now: datetime, half_life: timedelta) -> dict:
    """Evidence per topic, as {topic: (evidence, net)}.

    Votes later than `now` are dropped first, and only then does latest_votes() pick one
    vote per item, so a vote later than `now` never hides an earlier vote on the same item.
    Each kept vote has strength = decay(now - vote.at, half_life). A vote with k distinct
    topics gives each of them share = strength / k; a topic named twice in vote.topics is
    one topic. Votes without topics are ignored.
    For each topic: evidence = the sum of its shares; net = the sum of its shares from up
    votes minus the sum of its shares from down votes. Topics that received no share are
    absent from the result.
    """
    result: dict = {}
    for vote in latest_votes(votes):
        if vote.at > now or not vote.topics:
            continue
        share = decay(now - vote.at, half_life) / len(vote.topics)
        signed = share if vote.up else -share
        for name in dict.fromkeys(vote.topics):
            evidence, net = result.get(name, (0.0, 0.0))
            result[name] = (evidence + share, net + signed)
    return result


def update_weights(weights: dict, votes: list, now: datetime,
                   half_life: timedelta = timedelta(days=14), rate: float = 0.5,
                   min_evidence: float = 1.0, lo: float = 0.25, hi: float = 4.0) -> dict:
    """New topic weights from the votes, following steps 1 to 6 of the module docstring.

    `weights` maps each topic to its current weight. The result has exactly the same keys
    in the same order; evidence for topics not in `weights` is ignored. `weights` itself is
    not changed.

    raw    = weight * (1 + rate * net / evidence)  when evidence >= min_evidence,
             weight                                otherwise (including no evidence at all)
    factor = sum(weights.values()) / sum(raw.values()); when sum(raw.values()) is 0 the
             factor is 1.0
    new    = round(min(hi, max(lo, raw * factor)), 6)

    Scaling happens before clamping, so the clamped results need not add up to the original
    total. Raises ValueError unless half_life > 0, 0 < rate <= 1, min_evidence >= 0,
    0 < lo <= hi and every weight > 0. Empty `weights` gives {}.
    """
    if half_life <= timedelta(0):
        raise ValueError("half_life must be positive")
    if not 0 < rate <= 1:
        raise ValueError("rate must be in (0, 1]")
    if min_evidence < 0:
        raise ValueError("min_evidence must be >= 0")
    if not 0 < lo <= hi:
        raise ValueError("need 0 < lo <= hi")
    if any(weight <= 0 for weight in weights.values()):
        raise ValueError("weights must be positive")
    if not weights:
        return {}
    evidence = topic_evidence(votes, now, half_life)
    raw: dict = {}
    for topic, weight in weights.items():
        found = evidence.get(topic)
        if found is not None and found[0] > min_evidence:
            amount, net = found
            raw[topic] = weight * (1 + rate * net / amount)
        else:
            raw[topic] = weight
    clamped = {topic: min(hi, max(lo, value)) for topic, value in raw.items()}
    total = sum(clamped.values())
    factor = len(weights) / total if total else 1.0
    return {topic: round(value * factor, 6) for topic, value in clamped.items()}
