"""Measure how well a ranker orders the owner's labelled items, and compare two rankers.

Vocabulary
- A day's labels: a dict mapping an item key (str) to the owner's grade, an int >= 0:
  0 = not relevant, 1 = relevant, 2 = very relevant, and so on. An item is relevant when its
  grade is above 0. A negative grade anywhere in the labels raises ValueError.
- A day's scores: a dict mapping an item key to a ranker's score (int or float); a higher
  score ranks first. Scores that compare equal (==) are tied. A NaN score raises ValueError.

Condensed ranking (every metric starts with this; tie_groups() returns it)
- Items in `scores` that have no entry in `labels` are unlabelled: they are dropped and take
  no position. An item labelled 0 is kept, as a non-relevant item.
- The remaining items form tie groups: all items with the same score are one group, and the
  groups are ordered by score, highest first. Positions are numbered from 1: a group of g
  items that comes after s items occupies positions s+1 .. s+g.
- Labelled items that are missing from `scores` are never ranked, but they still count as
  relevant items in R (average_precision) and in the ideal ranking (ndcg_at_k).

Ties are scored as the average over every order of the tied items (all orders equally
likely). The formulas below give that average exactly, without listing the orders. Without
ties they reduce to the usual definitions.

Performance: each metric sorts once; it must not rescan the list for every position. The
three metrics together on one day of 40,000 scored and labelled items must take less than
1 second.
"""

import math
import random
from collections.abc import Callable
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Comparison:
    """Result of compare_rankers(); every field is described in its docstring."""

    n_days: int
    mean_a: float
    mean_b: float
    mean_diff: float
    low: float
    high: float
    share_positive: float


def _check_k(k: int) -> None:
    if isinstance(k, bool) or not isinstance(k, int) or k < 1:
        raise ValueError("k must be an int >= 1")


def _validate_grades(labels: dict[str, int]) -> None:
    for grade in labels.values():
        if grade < 0:
            raise ValueError("grade must be >= 0")


def _validate_scores(scores: dict[str, int | float]) -> None:
    for score in scores.values():
        if isinstance(score, float) and math.isnan(score):
            raise ValueError("score must not be NaN")


def _validate_labels_and_scores(scores: dict[str, int | float], labels: dict[str, int]) -> None:
    _validate_grades(labels)
    _validate_scores(scores)


def _ranked_labelled(scores: dict[str, int | float], labels: dict[str, int]) -> list[tuple[int | float, str]]:
    ranked = [(score, key) for key, score in scores.items() if key in labels]
    ranked.sort(key=lambda item: item[0], reverse=True)
    return ranked


def _group_ranked(ranked: list[tuple[int | float, str]]) -> list[tuple[str, ...]]:
    groups: list[tuple[str, ...]] = []
    start = 0
    while start < len(ranked):
        end = start + 1
        score = ranked[start][0]
        while end < len(ranked) and ranked[end][0] == score:
            end += 1
        groups.append(tuple(sorted(key for _, key in ranked[start:end])))
        start = end
    return groups


def _relevant_in_group(group: tuple[str, ...], labels: dict[str, int]) -> int:
    return sum(1 for key in group if labels[key] > 0)


def tie_groups(scores: dict[str, int | float], labels: dict[str, int]) -> list[tuple[str, ...]]:
    """The condensed ranking: a list of tie groups, best score first.

    Each group is a tuple of item keys sorted in ascending order. Unlabelled items are left
    out (see the module docstring). Raises ValueError for a NaN score or a negative grade.

    tie_groups({"a": 0.9, "b": 0.8, "c": 0.8, "x": 0.95}, {"a": 2, "b": 0, "c": 1, "d": 0})
        == [("a",), ("b", "c")]
    """
    _validate_labels_and_scores(scores, labels)
    return _group_ranked(_ranked_labelled(scores, labels))


def precision_at_k(scores: dict[str, int | float], labels: dict[str, int], k: int) -> float:
    """Share of relevant items among the first k positions of the condensed ranking.

    P@k = (1/k) * sum over groups of r * c / g, where g is the group's size, r the number of
    relevant items in it, and c = max(0, min(g, k - s)) the number of its positions that are
    <= k (s = number of items before the group). A group cut by position k therefore counts
    in proportion. When fewer than k items are ranked the missing positions count as not
    relevant: the divisor is always k. No ranked items gives 0.0. k must be an int >= 1,
    otherwise ValueError.

    With the tie_groups() example: P@1 = 1.0, P@2 = 0.75, P@3 = 2/3, P@5 = 0.4.
    """
    _check_k(k)
    total = 0.0
    position_before = 0
    for group in tie_groups(scores, labels):
        if position_before >= k:
            break
        group_size = len(group)
        positions_in_k = min(group_size, k - position_before)
        relevant = _relevant_in_group(group, labels)
        if relevant:
            total += relevant * positions_in_k / group_size
        position_before += group_size
    return total / k


def _group_average_precision_contribution(
    group: tuple[str, ...],
    labels: dict[str, int],
    position_before: int,
    relevant_before: int,
) -> tuple[float, int]:
    group_size = len(group)
    relevant = _relevant_in_group(group, labels)
    if not relevant:
        return 0.0, 0
    if group_size == 1:
        return (relevant / group_size) * (relevant_before + 1) / (position_before + 1), relevant
    coefficient = (relevant - 1) / (group_size - 1)
    total = 0.0
    for position in range(1, group_size + 1):
        total += (
            (relevant / group_size)
            * (relevant_before + 1 + (position - 1) * coefficient)
            / (position_before + position)
        )
    return total, relevant


def average_precision(scores: dict[str, int | float], labels: dict[str, int]) -> float:
    """Average precision of the condensed ranking, averaged over the orders of tied items.

    R = number of items in `labels` with a grade above 0, ranked or not. When R == 0 the
    result is 0.0. Otherwise

        AP = (1/R) * sum over groups of  sum for j = 1..g of
                 (r/g) * (B + 1 + (j - 1) * (r - 1) / (g - 1)) / (s + j)

    where g, r and s are as in precision_at_k() and B is the number of relevant items in the
    groups before this one. For a group of one item (g == 1) the fraction
    (j - 1) * (r - 1) / (g - 1) is taken as 0. Relevant items that are not ranked add
    nothing to the sum but still count in R.

    With the tie_groups() example: AP = (1 + (1/2) * 2/2 + (1/2) * 2/3) / 2 = 0.916666...
    """
    groups = tie_groups(scores, labels)
    total_relevant = sum(1 for grade in labels.values() if grade > 0)
    if total_relevant == 0:
        return 0.0
    total = 0.0
    position_before = 0
    relevant_before = 0
    for group in groups:
        contribution, relevant = _group_average_precision_contribution(
            group, labels, position_before, relevant_before
        )
        total += contribution
        relevant_before += relevant
        position_before += len(group)
    return total / total_relevant


@dataclass
class _GainCache:
    _values: dict[int, int] = field(default_factory=dict)

    def gain(self, grade: int) -> int:
        try:
            return self._values[grade]
        except KeyError:
            value = 2**grade - 1
            self._values[grade] = value
            return value


def _discount_table(limit: int) -> list[float]:
    discounts = [0.0] * (limit + 2)
    for position in range(1, limit + 1):
        discounts[position] = 1.0 / math.log2(position + 1)
    return discounts


def _ideal_dcg(labels: dict[str, int], k: int, discounts: list[float], gain_cache: _GainCache) -> float:
    idcg = 0.0
    for index, grade in enumerate(sorted(labels.values(), reverse=True)[:k], start=1):
        idcg += gain_cache.gain(grade) * discounts[index]
    return idcg


def _actual_dcg(
    groups: list[tuple[str, ...]],
    labels: dict[str, int],
    k: int,
    discounts: list[float],
    gain_cache: _GainCache,
) -> float:
    dcg = 0.0
    position_before = 0
    for group in groups:
        if position_before >= k:
            break
        end = min(position_before + len(group), k)
        mean_gain = sum(gain_cache.gain(labels[key]) for key in group) / len(group)
        dcg += mean_gain * sum(discounts[position_before + 1 : end + 1])
        position_before += len(group)
    return dcg


def ndcg_at_k(scores: dict[str, int | float], labels: dict[str, int], k: int) -> float:
    """Normalised discounted cumulative gain at k, with graded labels.

    gain(grade) = 2**grade - 1 and discount(p) = 1 / log2(p + 1) for position p.
    DCG@k = sum over groups of (mean gain of the group's items) * (sum of discount(p) over
            the group's positions p that are <= k).
    IDCG@k = sum for p = 1..min(k, len(labels)) of gain(G[p]) * discount(p), where G is the
             list of grades of ALL items in `labels` (ranked or not), sorted high to low.
    nDCG@k = DCG@k / IDCG@k, or 0.0 when IDCG@k is 0 (no relevant label).
    k must be an int >= 1, otherwise ValueError.

    With the tie_groups() example and k = 3:
    DCG = 3 * 1 + ((0 + 1) / 2) * (1/log2(3) + 1/log2(4)), IDCG = 3 * 1 + 1 * (1/log2(3)),
    nDCG@3 = 0.98196...
    """
    _check_k(k)
    groups = tie_groups(scores, labels)
    ranked_count = sum(len(group) for group in groups)
    limit = min(k, max(ranked_count, len(labels)))
    discounts = _discount_table(limit)
    gain_cache = _GainCache()
    idcg = _ideal_dcg(labels, k, discounts, gain_cache)
    if idcg == 0:
        return 0.0
    return _actual_dcg(groups, labels, k, discounts, gain_cache) / idcg


@dataclass
class _DayValues:
    values_a: list[float]
    values_b: list[float]
    diffs: list[float]


def _validate_compare_arguments(
    scores_a: list[dict[str, int | float]],
    scores_b: list[dict[str, int | float]],
    labels: list[dict[str, int]],
    n_resamples: int,
    confidence: float,
) -> None:
    if len(scores_a) != len(scores_b) or len(scores_a) != len(labels):
        raise ValueError("scores_a, scores_b and labels must have the same length")
    if isinstance(n_resamples, bool) or not isinstance(n_resamples, int) or n_resamples < 1:
        raise ValueError("n_resamples must be an int >= 1")
    if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not 0 < confidence < 1:
        raise ValueError("confidence must be strictly between 0 and 1")


def _kept_day_indexes(labels: list[dict[str, int]]) -> list[int]:
    kept: list[int] = []
    for index, day_labels in enumerate(labels):
        has_relevant = False
        for grade in day_labels.values():
            if grade < 0:
                raise ValueError("grade must be >= 0")
            if grade > 0:
                has_relevant = True
        if has_relevant:
            kept.append(index)
    return kept


def _evaluate_kept_days(
    scores_a: list[dict[str, int | float]],
    scores_b: list[dict[str, int | float]],
    labels: list[dict[str, int]],
    kept: list[int],
    metric: Callable[[dict[str, int | float], dict[str, int]], float],
) -> _DayValues:
    values_a: list[float] = []
    values_b: list[float] = []
    diffs: list[float] = []
    for index in kept:
        value_a = metric(scores_a[index], labels[index])
        value_b = metric(scores_b[index], labels[index])
        values_a.append(value_a)
        values_b.append(value_b)
        diffs.append(value_a - value_b)
    return _DayValues(values_a=values_a, values_b=values_b, diffs=diffs)


def _bootstrap_means(diffs: list[float], rng: random.Random, n_resamples: int) -> list[float]:
    day_count = len(diffs)
    recorded: list[float] = []
    for _ in range(n_resamples):
        total = 0.0
        for _ in range(day_count):
            total += diffs[rng.randrange(day_count)]
        recorded.append(total / day_count)
    return recorded


def _percentile(ordered: list[float], probability: float) -> float:
    size = len(ordered)
    position = (size - 1) * probability
    lower = math.floor(position)
    upper = min(lower + 1, size - 1)
    return ordered[lower] + (position - lower) * (ordered[upper] - ordered[lower])


def _mean(values: list[float]) -> float:
    return sum(values) / len(values)


def compare_rankers(
    scores_a: list[dict[str, int | float]],
    scores_b: list[dict[str, int | float]],
    labels: list[dict[str, int]],
    metric: Callable[[dict[str, int | float], dict[str, int]], float],
    rng: random.Random,
    n_resamples: int = 1000,
    confidence: float = 0.95,
) -> Comparison:
    """Paired bootstrap comparison of ranker A against ranker B over the owner's labelled days.

    scores_a[i], scores_b[i] and labels[i] belong to day i; the three lists must have the
    same length, otherwise ValueError. `metric` is a callable metric(scores, labels) -> float,
    for example lambda s, l: ndcg_at_k(s, l, 10). Steps:

    1. Days whose labels have no grade above 0 (including empty labels) are left out.
       n = number of days kept; n == 0 raises ValueError. Comparison.n_days is n.
    2. For each kept day i, in order: a_i = metric(scores_a[i], labels[i]), then
       b_i = metric(scores_b[i], labels[i]); d_i = a_i - b_i. metric is called exactly
       2 * n times in total and never again (the resampling reuses the d_i).
    3. mean_a, mean_b and mean_diff are the plain means of a_i, b_i and d_i over the kept days.
    4. Resampling: n_resamples rounds, one after another. In each round draw n indices, one at
       a time, each with rng.randrange(n) (an index into the kept days, in their original
       order), and record the mean of d over the drawn indices (an index drawn twice counts
       twice). rng is used for nothing else: exactly n * n_resamples calls of
       rng.randrange(n).
    5. Sort the B = n_resamples recorded means into D. For p_low = (1 - confidence) / 2 and
       p_high = (1 + confidence) / 2, the percentile is: h = (B - 1) * p, f = floor(h),
       c = min(f + 1, B - 1), value = D[f] + (h - f) * (D[c] - D[f]).
       low is the value for p_low and high the value for p_high.
    6. share_positive = (number of recorded means strictly above 0) / B.

    n_resamples < 1, or confidence not strictly between 0 and 1, raises ValueError. Every
    ValueError is raised before metric is first called. Performance: with 300 kept days of 50 items each, n_resamples=3000 and
    metric = ndcg_at_k(s, l, 10), the call must finish in under 5 seconds.
    """
    _validate_compare_arguments(scores_a, scores_b, labels, n_resamples, confidence)
    kept = _kept_day_indexes(labels)
    if not kept:
        raise ValueError("no days with a grade above 0")
    day_values = _evaluate_kept_days(scores_a, scores_b, labels, kept, metric)
    recorded = _bootstrap_means(day_values.diffs, rng, n_resamples)
    ordered = sorted(recorded)
    return Comparison(
        n_days=len(kept),
        mean_a=_mean(day_values.values_a),
        mean_b=_mean(day_values.values_b),
        mean_diff=_mean(day_values.diffs),
        low=_percentile(ordered, (1 - confidence) / 2),
        high=_percentile(ordered, (1 + confidence) / 2),
        share_positive=sum(1 for value in recorded if value > 0) / len(ordered),
    )
