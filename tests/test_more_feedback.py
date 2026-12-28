from datetime import UTC, datetime, timedelta

import pytest

from briefing.feedback import Vote, decay, latest_votes, topic_evidence, update_weights

NOW = datetime(2027, 1, 5, 9, 30, tzinfo=UTC)
HOUR = timedelta(hours=1)


def v(item, up, hours_ago, *topics):
    return Vote(item_id=item, up=up, at=NOW - hours_ago * HOUR, topics=tuple(topics))


def check(evidence, topic, amount, net):
    assert evidence[topic][0] == pytest.approx(amount, abs=1e-12)
    assert evidence[topic][1] == pytest.approx(net, abs=1e-12)


# ---------- decay ----------


def test_decay_uses_exact_durations():
    assert decay(timedelta(hours=6), timedelta(hours=12)) == pytest.approx(0.5**0.5)
    assert decay(timedelta(days=1, hours=12), timedelta(days=1)) == pytest.approx(0.5**1.5)
    assert decay(timedelta(minutes=90), timedelta(minutes=30)) == pytest.approx(0.125)
    assert decay(timedelta(hours=23), timedelta(days=7)) == pytest.approx(0.5 ** (23 / 168))


def test_decay_edges():
    assert decay(timedelta(seconds=-5), timedelta(hours=1)) == 1.0
    assert decay(timedelta(0), timedelta(seconds=1)) == 1.0
    with pytest.raises(ValueError):
        decay(HOUR, -HOUR)


# ---------- latest_votes ----------


def test_same_time_votes_on_one_item_last_in_list_wins():
    first = v("p", True, 10, "x")
    second = v("p", False, 10, "x")
    third = v("p", True, 10, "y")
    assert latest_votes([first, second]) == [second]
    assert latest_votes([first, second, third]) == [third]
    older = v("p", True, 20, "z")
    assert latest_votes([second, older]) == [second]


def test_latest_votes_order_follows_input_positions():
    q_old = v("q", True, 30, "x")
    r_new = v("r", True, 1, "x")
    q_new = v("q", False, 2, "x")
    s_only = v("s", True, 40, "x")
    r_old = v("r", False, 50, "x")
    assert latest_votes([q_old, r_new, q_new, s_only, r_old]) == [r_new, q_new, s_only]
    assert latest_votes([]) == []


# ---------- topic_evidence ----------


def test_future_vote_does_not_hide_an_earlier_vote():
    past = v("item", True, 24, "rag")
    future = v("item", False, -3, "rag")
    evidence = topic_evidence([past, future], NOW, timedelta(hours=24))
    check(evidence, "rag", 0.5, 0.5)


def test_vote_exactly_now_has_full_strength():
    evidence = topic_evidence([v("a", False, 0, "speech")], NOW, timedelta(days=3))
    check(evidence, "speech", 1.0, -1.0)


def test_repeated_topic_names_count_once():
    votes = [v("a", True, 0, "rag", "rag", "agents"), v("b", False, 0, "agents", "agents")]
    evidence = topic_evidence(votes, NOW, timedelta(days=14))
    assert set(evidence) == {"rag", "agents"}
    check(evidence, "rag", 0.5, 0.5)
    check(evidence, "agents", 0.5 + 1.0, 0.5 - 1.0)


def test_evidence_mixed_decays_and_empty_topics():
    votes = [v("a", True, 12, "x", "y"), v("b", False, 36, "y"), v("c", True, 5), v("d", True, 0)]
    evidence = topic_evidence(votes, NOW, timedelta(hours=24))
    s_a = 0.5**0.5 / 2
    s_b = 0.5**1.5
    check(evidence, "x", s_a, s_a)
    check(evidence, "y", s_a + s_b, s_a - s_b)
    assert set(evidence) == {"x", "y"}
    assert topic_evidence([], NOW, timedelta(hours=1)) == {}


# ---------- update_weights ----------


def test_evidence_exactly_at_min_evidence_counts():
    weights = {"rag": 1.0, "agents": 1.0}
    result = update_weights(weights, [v("a", True, 0, "rag")], NOW)
    # evidence 1.0 >= 1.0: raw rag 1.5, factor 2 / 2.5
    assert result == pytest.approx({"rag": 1.2, "agents": 0.8}, abs=1e-6)
    two = update_weights(
        weights, [v("a", False, 0, "rag", "agents"), v("b", False, 0, "rag", "agents")], NOW, min_evidence=1.0
    )
    # each topic: evidence 1.0, net -1.0 -> raw 0.5 each; factor 2 / 1
    assert two == pytest.approx({"rag": 1.0, "agents": 1.0}, abs=1e-6)


def test_min_evidence_zero_and_topics_without_evidence():
    weights = {"a": 2.0, "b": 2.0}
    result = update_weights(weights, [v("x", True, 24 * 28, "a")], NOW, min_evidence=0)
    # strength 0.25, signal +1: raw a = 2 * 1.5 = 3; b = 2; factor 4 / 5
    assert result == pytest.approx({"a": 2.4, "b": 1.6}, abs=1e-6)


def test_scaling_keeps_the_original_total_not_the_topic_count():
    weights = {"a": 2.0, "b": 1.0, "c": 3.0}
    votes = [v("1", True, 0, "a"), v("2", True, 0, "a")]
    # raw a = 3.0, b = 1.0, c = 3.0; factor 6 / 7
    result = update_weights(weights, votes, NOW)
    assert result == pytest.approx({"a": 18 / 7, "b": 6 / 7, "c": 18 / 7}, abs=1e-6)
    assert update_weights({"a": 0.5, "b": 0.5}, [], NOW) == {"a": 0.5, "b": 0.5}


def test_clamps_apply_to_scaled_values_at_both_ends():
    weights = {"a": 1.0, "b": 1.0, "c": 1.0}
    votes = [v("1", True, 0, "a"), v("2", True, 0, "a"), v("3", False, 0, "c"), v("4", False, 0, "c")]
    # rate 1: raw a = 2, b = 1, c = 0 -> factor 1 -> a 2 -> hi 1.8; c 0 -> lo 0.3
    result = update_weights(weights, votes, NOW, rate=1.0, lo=0.3, hi=1.8)
    assert result == pytest.approx({"a": 1.8, "b": 1.0, "c": 0.3}, abs=1e-6)
    assert all(0.3 <= value <= 1.8 for value in result.values())


def test_scaled_value_above_hi_is_cut_even_when_raw_was_not():
    weights = {"a": 1.0, "b": 3.0}
    votes = [v("1", False, 0, "b"), v("2", False, 0, "b")]
    # raw a = 1.0, b = 1.5; factor 4 / 2.5 = 1.6 -> a 1.6, b 2.4 -> hi 2.0
    result = update_weights(weights, votes, NOW, hi=2.0)
    assert result == pytest.approx({"a": 1.6, "b": 2.0}, abs=1e-6)


def test_all_raw_zero_uses_factor_one():
    weights = {"a": 1.0, "b": 2.0}
    votes = [v("1", False, 0, "a", "b"), v("2", False, 0, "a", "b")]
    assert update_weights(weights, votes, NOW, rate=1.0, lo=0.1) == {"a": 0.1, "b": 0.1}


def test_rounding_to_six_places():
    weights = {"a": 1.0, "b": 1.0, "c": 1.0}
    votes = [v("1", True, 0, "a"), v("2", True, 0, "a")]
    result = update_weights(weights, votes, NOW, rate=0.3)
    # raw a = 1.3; factor 3 / 3.3
    assert result == {"a": round(1.3 * 3 / 3.3, 6), "b": round(3 / 3.3, 6), "c": round(3 / 3.3, 6)}
    assert result["b"] == 0.909091


def test_latest_vote_per_item_decides_direction():
    weights = {"rag": 1.0, "other": 1.0}
    votes = [v("x", True, 2, "rag"), v("x", False, 1, "rag"), v("y", False, 0, "rag"), v("y", True, 0, "rag")]
    # x: latest is the down vote (1 hour ago); y: same time, the later in the list (up) wins
    half_life = timedelta(hours=1)
    s_x = 0.5
    evidence = topic_evidence(votes, NOW, half_life)
    check(evidence, "rag", s_x + 1.0, -s_x + 1.0)
    result = update_weights(weights, votes, NOW, half_life=half_life, min_evidence=1.5)
    raw = 1.0 * (1 + 0.5 * (0.5 / 1.5))
    assert result == pytest.approx({"rag": raw * 2 / (raw + 1), "other": 2 / (raw + 1)}, abs=1e-6)


def test_keys_order_input_and_empty():
    weights = {"z": 1.0, "m": 2.0, "a": 1.0}
    snapshot = dict(weights)
    result = update_weights(weights, [v("1", True, 0, "unknown"), v("2", True, 0, "unknown")], NOW)
    assert list(result) == ["z", "m", "a"]
    assert result == {"z": 1.0, "m": 2.0, "a": 1.0}
    assert weights == snapshot
    assert update_weights({}, [v("1", True, 0, "a")], NOW) == {}


def test_more_bad_arguments():
    for kwargs in (dict(rate=-0.5), dict(lo=0.0), dict(lo=-1.0, hi=2.0), dict(half_life=-HOUR)):
        with pytest.raises(ValueError):
            update_weights({"a": 1.0}, [], NOW, **kwargs)
    with pytest.raises(ValueError):
        update_weights({"a": -1.0}, [], NOW)
    assert update_weights({"a": 1.0}, [], NOW, rate=1.0, lo=1.0, hi=1.0) == {"a": 1.0}


def test_full_scenario_over_two_weeks():
    weights = {"rag": 1.0, "agents": 2.0, "speech": 1.0}
    hl = timedelta(days=7)
    votes = [
        v("1", True, 0, "rag", "agents"),
        v("2", True, 24 * 7, "rag"),
        v("3", False, 24 * 14, "agents"),
        v("4", False, 12, "speech", "speech"),
        v("5", True, -1, "speech"),
        v("2", True, 24 * 9, "agents"),
    ]
    ev = {
        "rag": (0.5 + 0.5, 0.5 + 0.5),
        "agents": (0.5 + 0.25, 0.5 - 0.25),
        "speech": (0.5 ** (12 / 168), -(0.5 ** (12 / 168))),
    }
    evidence = topic_evidence(votes, NOW, hl)
    assert set(evidence) == set(ev)
    for topic, (amount, net) in ev.items():
        check(evidence, topic, amount, net)
    raw = {"rag": 1.0 * 1.5, "agents": 2.0, "speech": 1.0}  # agents and speech below 1.0
    factor = 4.0 / sum(raw.values())
    expected = {t: min(4.0, max(0.25, r * factor)) for t, r in raw.items()}
    assert update_weights(weights, votes, NOW, half_life=hl) == pytest.approx(expected, abs=1e-6)
