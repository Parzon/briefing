import math
import random

import pytest

from briefing.evaluate import (Comparison, average_precision, compare_rankers, ndcg_at_k,
                               precision_at_k, tie_groups)

SCORES = {"a": 0.9, "b": 0.8, "c": 0.8, "x": 0.95}
LABELS = {"a": 2, "b": 0, "c": 1, "d": 0}


def test_tie_groups_drop_unlabelled_and_group_equal_scores():
    assert tie_groups(SCORES, LABELS) == [("a",), ("b", "c")]
    assert tie_groups({"z": 1, "y": 3, "w": 1}, {"z": 0, "y": 1, "w": 2}) == [("y",), ("w", "z")]


def test_precision_at_k_without_ties():
    scores = {"p": 5, "q": 4, "r": 3, "s": 2}
    labels = {"p": 1, "q": 0, "r": 2, "s": 0}
    assert precision_at_k(scores, labels, 1) == pytest.approx(1.0)
    assert precision_at_k(scores, labels, 2) == pytest.approx(0.5)
    assert precision_at_k(scores, labels, 3) == pytest.approx(2 / 3)
    assert precision_at_k(scores, labels, 10) == pytest.approx(0.2)   # short list: divisor stays k


def test_precision_at_k_with_a_tie_cut_by_k():
    assert [precision_at_k(SCORES, LABELS, k) for k in (1, 2, 3, 5)] == \
        pytest.approx([1.0, 0.75, 2 / 3, 0.4])


def test_average_precision_without_ties_counts_unranked_relevant_items():
    scores = {"p": 5, "q": 4, "r": 3}
    labels = {"p": 1, "q": 0, "r": 1, "missing": 3}
    assert average_precision(scores, labels) == pytest.approx((1 / 1 + 2 / 3) / 3)


def test_average_precision_with_ties():
    assert average_precision(SCORES, LABELS) == pytest.approx(0.9166666666666666)


def test_ndcg_without_ties():
    scores = {"p": 3, "q": 2, "r": 1}
    labels = {"p": 1, "q": 3, "r": 0}
    dcg = 1 / math.log2(2) + 7 / math.log2(3)
    idcg = 7 / math.log2(2) + 1 / math.log2(3)
    assert ndcg_at_k(scores, labels, 3) == pytest.approx(dcg / idcg)
    assert ndcg_at_k(scores, labels, 1) == pytest.approx(1 / 7)


def test_ndcg_with_ties():
    assert ndcg_at_k(SCORES, LABELS, 3) == pytest.approx(0.9819702166583266)


def test_empty_input_and_no_relevant_labels_give_zero():
    assert precision_at_k({}, {}, 5) == 0.0
    assert average_precision({}, {}) == 0.0
    assert ndcg_at_k({}, {}, 5) == 0.0
    assert average_precision({"a": 1}, {"a": 0}) == 0.0
    assert ndcg_at_k({"a": 1}, {"a": 0}, 3) == 0.0


def test_bad_k_raises():
    with pytest.raises(ValueError):
        precision_at_k(SCORES, LABELS, 0)
    with pytest.raises(ValueError):
        ndcg_at_k(SCORES, LABELS, -2)


def p_at_2(scores, labels):
    return precision_at_k(scores, labels, 2)


def days():
    labels = [{"a": 1, "b": 0, "c": 1}, {"a": 0, "b": 1, "c": 0}, {"a": 1, "b": 1, "c": 0}]
    better = [{"a": 3, "b": 1, "c": 2}, {"a": 1, "b": 3, "c": 2}, {"a": 3, "b": 2, "c": 1}]
    worse = [{"a": 1, "b": 3, "c": 2}, {"a": 3, "b": 1, "c": 2}, {"a": 1, "b": 2, "c": 3}]
    return better, worse, labels


def test_compare_identical_rankers():
    better, _, labels = days()
    result = compare_rankers(better, better, labels, p_at_2, random.Random(1), n_resamples=200)
    assert isinstance(result, Comparison)
    assert result.n_days == 3
    assert result.mean_diff == 0.0 and result.low == 0.0 and result.high == 0.0
    assert result.share_positive == 0.0


def test_compare_is_seeded_and_means_use_original_days():
    better, worse, labels = days()
    first = compare_rankers(better, worse, labels, p_at_2, random.Random(42), n_resamples=500)
    again = compare_rankers(better, worse, labels, p_at_2, random.Random(42), n_resamples=500)
    assert first == again
    assert first.mean_a == pytest.approx((1.0 + 0.5 + 1.0) / 3)
    assert first.mean_b == pytest.approx((0.5 + 0.0 + 0.5) / 3)
    assert first.mean_diff == pytest.approx(0.5)
    assert first.low <= first.mean_diff <= first.high
    assert first.share_positive == 1.0


def test_compare_leaves_out_days_without_relevant_labels():
    better, worse, labels = days()
    labels = labels + [{"a": 0, "b": 0, "c": 0}, {}]
    better = better + [{"a": 1, "b": 2, "c": 3}, {}]
    worse = worse + [{"a": 3, "b": 2, "c": 1}, {}]
    result = compare_rankers(better, worse, labels, p_at_2, random.Random(3), n_resamples=100)
    assert result.n_days == 3
    assert result.mean_diff == pytest.approx(0.5)
