import itertools
import math
import random
import time

import pytest

from briefing.evaluate import (
    Comparison,
    average_precision,
    compare_rankers,
    ndcg_at_k,
    precision_at_k,
    tie_groups,
)

# ---------- an independent brute-force definition: average over every order of tied items ----------


def _groups(scores, labels):
    by = {}
    for key, value in scores.items():
        if key in labels:
            by.setdefault(value, []).append(key)
    return [by[v] for v in sorted(by, reverse=True)]


def brute(scores, labels, k):
    groups = _groups(scores, labels)
    R = sum(1 for g in labels.values() if g > 0)
    ideal = sorted(labels.values(), reverse=True)[:k]
    idcg = sum((2**g - 1) / math.log2(p + 1) for p, g in enumerate(ideal, 1))
    p_sum = ap_sum = nd_sum = 0.0
    count = 0
    for combo in itertools.product(*[list(itertools.permutations(g)) for g in groups]):
        order = [x for group in combo for x in group]
        rel = [labels[x] > 0 for x in order]
        p_sum += sum(rel[:k]) / k
        hits, ap = 0, 0.0
        for i, r in enumerate(rel, 1):
            if r:
                hits += 1
                ap += hits / i
        ap_sum += ap / R if R else 0.0
        dcg = sum((2 ** labels[x] - 1) / math.log2(p + 1) for p, x in enumerate(order[:k], 1))
        nd_sum += dcg / idcg if idcg else 0.0
        count += 1
    return p_sum / count, ap_sum / count, nd_sum / count


def test_metrics_equal_the_average_over_all_orders_of_ties():
    rng = random.Random(2026)
    for _ in range(300):
        keys = [f"k{i}" for i in range(rng.randint(0, 8))]
        labels = {k: rng.choice([0, 0, 1, 2, 3]) for k in keys if rng.random() < 0.8}
        labels.update({f"gone{i}": rng.choice([0, 1, 2]) for i in range(rng.randint(0, 2))})
        scores = {k: rng.choice([1, 2, 2, 3, 3, 3, 0.5]) for k in keys}
        k = rng.randint(1, 10)
        expected = brute(scores, labels, k)
        got = (
            precision_at_k(scores, labels, k),
            average_precision(scores, labels),
            ndcg_at_k(scores, labels, k),
        )
        assert got == pytest.approx(expected, abs=1e-9), (scores, labels, k)


# ---------- condensed ranking ----------


def test_unlabelled_items_take_no_position_but_grade_zero_does():
    scores = {"top": 10, "mid": 5, "low": 1}
    assert precision_at_k(scores, {"mid": 1, "low": 0}, 1) == pytest.approx(1.0)
    assert precision_at_k(scores, {"top": 0, "mid": 1, "low": 0}, 1) == 0.0
    assert average_precision(scores, {"mid": 0, "low": 1}) == pytest.approx(0.5)
    assert average_precision(scores, {"low": 1}) == pytest.approx(1.0)


def test_equal_int_and_float_scores_tie_and_keys_are_sorted():
    groups = tie_groups(
        {"b": 2, "a": 2.0, "c": 3, "d": 0.5, "e": 3.0, "u": 9}, {"a": 0, "b": 1, "c": 0, "d": 2, "e": 1}
    )
    assert groups == [("c", "e"), ("a", "b"), ("d",)]


def test_tie_groups_empty_and_all_unlabelled():
    assert tie_groups({}, {"a": 1}) == []
    assert tie_groups({"x": 1, "y": 2}, {}) == []


def test_nan_score_and_negative_grade_raise():
    with pytest.raises(ValueError):
        tie_groups({"a": float("nan")}, {"a": 1})
    with pytest.raises(ValueError):
        precision_at_k({"a": 1}, {"a": 1, "zzz": -1}, 3)
    with pytest.raises(ValueError):
        average_precision({"a": 1}, {"a": -2})
    with pytest.raises(ValueError):
        ndcg_at_k({"a": float("nan")}, {"a": 1}, 3)


# ---------- precision ----------


def test_precision_large_tie_cut_twice():
    scores = {f"t{i}": 1 for i in range(6)}
    scores.update({"first": 2, "last": 0})
    labels = {f"t{i}": (1 if i < 2 else 0) for i in range(6)}
    labels.update({"first": 0, "last": 1})
    # positions: first=1, t0..t5 tie at 2..7 (2 relevant of 6), last=8
    assert precision_at_k(scores, labels, 1) == 0.0
    assert precision_at_k(scores, labels, 4) == pytest.approx((2 * 3 / 6) / 4)
    assert precision_at_k(scores, labels, 7) == pytest.approx(2 / 7)
    assert precision_at_k(scores, labels, 8) == pytest.approx(3 / 8)
    assert precision_at_k(scores, labels, 20) == pytest.approx(3 / 20)


def test_bad_k_values():
    for k in (0, -1, 2.5):
        with pytest.raises(ValueError):
            precision_at_k({"a": 1}, {"a": 1}, k)
        with pytest.raises(ValueError):
            ndcg_at_k({"a": 1}, {"a": 1}, k)


# ---------- average precision ----------


def test_average_precision_all_tied():
    scores = {"a": 1, "b": 1, "c": 1, "d": 1}
    labels = {"a": 1, "b": 0, "c": 1, "d": 0}
    # E[AP] over the 24 orders, worked by hand with the formula
    expected = (0.5 * (1 + 0) / 1 + 0.5 * (1 + 1 / 3) / 2 + 0.5 * (1 + 2 / 3) / 3 + 0.5 * (1 + 1) / 4) / 2
    assert average_precision(scores, labels) == pytest.approx(expected)


def test_average_precision_unranked_relevant_and_no_relevant():
    assert average_precision({"a": 3, "b": 2}, {"a": 0, "b": 2, "c": 1, "d": 3}) == pytest.approx(0.5 / 3)
    assert average_precision({"a": 3, "b": 2}, {"a": 0, "b": 0}) == 0.0
    assert average_precision({}, {"a": 1}) == 0.0


# ---------- nDCG ----------


def test_ndcg_ideal_uses_unranked_labelled_items():
    scores = {"a": 2, "b": 1}
    labels = {"a": 1, "b": 1, "star": 3}
    dcg = 1 + 1 / math.log2(3)
    idcg = 7 + 1 / math.log2(3) + 1 / math.log2(4)
    assert ndcg_at_k(scores, labels, 5) == pytest.approx(dcg / idcg)
    assert ndcg_at_k(scores, labels, 1) == pytest.approx(1 / 7)


def test_ndcg_tie_cut_by_k_uses_mean_gain():
    scores = {"a": 5, "b": 3, "c": 3, "d": 3}
    labels = {"a": 0, "b": 3, "c": 0, "d": 1}
    mean_gain = (7 + 0 + 1) / 3
    dcg = mean_gain * (1 / math.log2(3))
    idcg = 7 + 1 / math.log2(3)
    assert ndcg_at_k(scores, labels, 2) == pytest.approx(dcg / idcg)
    assert ndcg_at_k(scores, labels, 1) == 0.0


def test_ndcg_perfect_and_all_zero():
    assert ndcg_at_k({"a": 3, "b": 2, "c": 1}, {"a": 2, "b": 1, "c": 0}, 2) == pytest.approx(1.0)
    assert ndcg_at_k({"a": 3, "b": 2}, {"a": 0, "b": 0, "c": 0}, 2) == 0.0


# ---------- comparison ----------


class ScriptedRandom(random.Random):
    """Hands out indices from a script and records every randrange call."""

    def __init__(self, script):
        super().__init__(0)
        self.script = list(script)
        self.calls = []

    def randrange(self, start, stop=None, step=1):
        if stop is None:
            start, stop = 0, start
        assert step == 1
        self.calls.append((start, stop))
        return self.script.pop(0)


def table_metric(table):
    """A metric that looks its value up. The scores are ordinary numbers: the day, and 0.0 for ranker A or 1.0 for B."""
    calls = []

    def metric(scores, labels):
        key = (int(scores["day"]), "ab"[int(scores["ranker"])])
        calls.append(key)
        return table[key]

    return metric, calls


def make_days(values_a, values_b, relevant=None):
    n = len(values_a)
    relevant = relevant if relevant is not None else [True] * n
    labels = [({"x": 1} if relevant[i] else {"x": 0}) for i in range(n)]
    sa = [{"day": float(i), "ranker": 0.0} for i in range(n)]
    sb = [{"day": float(i), "ranker": 1.0} for i in range(n)]
    table = {}
    for i in range(n):
        table[(i, "a")] = values_a[i]
        table[(i, "b")] = values_b[i]
    return sa, sb, labels, table


def test_scripted_draws_percentiles_and_share_positive():
    sa, sb, labels, table = make_days([1.0, 0.5, 0.25, 0.0], [0.0, 0.5, 0.5, 0.5])
    # d = [1.0, 0.0, -0.25, -0.5]
    metric, calls = table_metric(table)
    script = [0, 0, 0, 0, 1, 1, 1, 1, 0, 1, 2, 3, 3, 3, 2, 2, 0, 0, 1, 3]
    rng = ScriptedRandom(script)
    result = compare_rankers(sa, sb, labels, metric, rng, n_resamples=5, confidence=0.5)
    # round means: 1.0, 0.0, 0.0625, -0.375, 0.375 -> D = [-0.375, 0.0, 0.0625, 0.375, 1.0]
    assert rng.calls == [(0, 4)] * 20
    assert result.n_days == 4
    assert result.mean_a == pytest.approx(0.4375)
    assert result.mean_b == pytest.approx(0.375)
    assert result.mean_diff == pytest.approx(0.0625)
    assert result.low == pytest.approx(0.0)  # h = 4 * 0.25 = 1
    assert result.high == pytest.approx(0.375)  # h = 4 * 0.75 = 3
    assert result.share_positive == pytest.approx(3 / 5)  # 0.0 is not above 0


def test_percentile_interpolates_between_neighbours():
    sa, sb, labels, table = make_days([1.0, 0.0], [0.0, 0.0])
    metric, _ = table_metric(table)
    # d = [1.0, 0.0]; rounds (2 draws each): [0,0]=1.0, [1,1]=0.0, [0,1]=0.5, [1,1]=0.0
    rng = ScriptedRandom([0, 0, 1, 1, 0, 1, 1, 1])
    result = compare_rankers(sa, sb, labels, metric, rng, n_resamples=4, confidence=0.6)
    # D = [0, 0, 0.5, 1.0]; p_low = 0.2 -> h = 0.6; p_high = 0.8 -> h = 2.4
    assert result.low == pytest.approx(0.0)
    assert result.high == pytest.approx(0.5 + 0.4 * 0.5)
    assert result.share_positive == pytest.approx(0.5)


def test_single_resample():
    sa, sb, labels, table = make_days([0.75, 0.25, 0.5], [0.25, 0.25, 0.0])
    metric, _ = table_metric(table)
    rng = ScriptedRandom([2, 2, 0])
    result = compare_rankers(sa, sb, labels, metric, rng, n_resamples=1, confidence=0.9)
    assert result.low == pytest.approx(0.5)
    assert result.high == pytest.approx(0.5)
    assert result.share_positive == 1.0


def test_metric_called_once_per_kept_day_and_ranker_in_order():
    sa, sb, labels, table = make_days(
        [0.5, 0.25, 1.0, 0.0, 0.75], [0.25, 0.5, 0.5, 0.0, 0.0], relevant=[True, False, True, False, True]
    )
    metric, calls = table_metric(table)
    rng = ScriptedRandom([0, 1, 2] * 50)
    result = compare_rankers(sa, sb, labels, metric, rng, n_resamples=50)
    assert calls == [(0, "a"), (0, "b"), (2, "a"), (2, "b"), (4, "a"), (4, "b")]
    assert result.n_days == 3
    assert rng.calls == [(0, 3)] * 150
    # kept days in order are 0, 2, 4 -> d = [0.25, 0.5, 0.75]; every round draws each once
    assert result.mean_diff == pytest.approx(0.5)
    assert result.low == pytest.approx(0.5) and result.high == pytest.approx(0.5)


def test_matches_reference_bootstrap_with_a_real_random():
    r = random.Random(11)
    labels, sa, sb = [], [], []
    for d in range(12):
        keys = [f"{d}-{i}" for i in range(8)]
        labels.append({k: r.choice([0, 0, 1, 2]) for k in keys})
        sa.append({k: r.randint(0, 4) for k in keys})
        sb.append({k: r.random() for k in keys})

    def metric(s, l):
        return ndcg_at_k(s, l, 3)

    kept = [i for i in range(12) if any(v > 0 for v in labels[i].values())]
    n = len(kept)
    d = [metric(sa[i], labels[i]) - metric(sb[i], labels[i]) for i in kept]
    rng = random.Random(99)
    means = sorted(sum(d[rng.randrange(n)] for _ in range(n)) / n for _ in range(400))

    def pct(p):
        h = (len(means) - 1) * p
        f = math.floor(h)
        c = min(f + 1, len(means) - 1)
        return means[f] + (h - f) * (means[c] - means[f])

    result = compare_rankers(sa, sb, labels, metric, random.Random(99), n_resamples=400, confidence=0.8)
    assert result.n_days == n
    assert result.mean_diff == pytest.approx(sum(d) / n)
    assert result.low == pytest.approx(pct(0.1), abs=1e-12)
    assert result.high == pytest.approx(pct(0.9), abs=1e-12)
    assert result.share_positive == pytest.approx(sum(1 for m in means if m > 0) / 400)


def test_compare_errors_before_metric_is_called():
    sa, sb, labels, table = make_days([0.5, 0.5], [0.25, 0.25])
    metric, calls = table_metric(table)
    bad = [
        dict(scores_a=sa, scores_b=sb[:1], labels=labels),
        dict(scores_a=sa, scores_b=sb, labels=labels, n_resamples=0),
        dict(scores_a=sa, scores_b=sb, labels=labels, confidence=0.0),
        dict(scores_a=sa, scores_b=sb, labels=labels, confidence=1.0),
        dict(scores_a=sa, scores_b=sb, labels=[{"x": 0}, {}]),
        dict(scores_a=[], scores_b=[], labels=[]),
    ]
    for kwargs in bad:
        with pytest.raises(ValueError):
            compare_rankers(metric=metric, rng=random.Random(1), **kwargs)
    assert calls == []


# ---------- performance ----------


def test_metrics_on_forty_thousand_items_are_fast():
    r = random.Random(4)
    scores = {f"i{i}": r.randint(0, 5000) / 10 for i in range(40000)}
    labels = {k: r.choice([0, 0, 0, 1, 2, 3]) for k in scores}
    start = time.perf_counter()
    precision_at_k(scores, labels, 50)
    average_precision(scores, labels)
    ndcg_at_k(scores, labels, 50)
    assert time.perf_counter() - start < 1.0


def test_compare_three_hundred_days_is_fast():
    r = random.Random(8)
    labels, sa, sb = [], [], []
    for d in range(300):
        keys = [f"{d}:{i}" for i in range(50)]
        labels.append({k: r.choice([0, 0, 1, 2, 3]) for k in keys})
        sa.append({k: r.random() for k in keys})
        sb.append({k: r.randint(0, 10) for k in keys})
    start = time.perf_counter()
    result = compare_rankers(
        sa, sb, labels, lambda s, l: ndcg_at_k(s, l, 10), random.Random(5), n_resamples=3000
    )
    assert time.perf_counter() - start < 5.0
    assert isinstance(result, Comparison) and result.n_days == 300
