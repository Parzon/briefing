from datetime import UTC, datetime, timedelta

import pytest

from briefing.feedback import Vote, decay, latest_votes, topic_evidence, update_weights

NOW = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)
DAY = timedelta(days=1)


def vote(item, up, days_ago, *topics):
    return Vote(item_id=item, up=up, at=NOW - days_ago * DAY, topics=tuple(topics))


def test_decay_whole_days():
    assert decay(timedelta(days=14), timedelta(days=14)) == pytest.approx(0.5)
    assert decay(timedelta(days=28), timedelta(days=14)) == pytest.approx(0.25)
    assert decay(timedelta(0), timedelta(days=14)) == 1.0
    assert decay(-DAY, timedelta(days=14)) == 1.0


def test_decay_counts_hours():
    assert decay(timedelta(hours=36), timedelta(days=3)) == pytest.approx(0.5**0.5)


def test_decay_needs_a_positive_half_life():
    with pytest.raises(ValueError):
        decay(DAY, timedelta(0))


def test_latest_vote_per_item_in_input_order():
    a1 = vote("a", True, 5, "x")
    b1 = vote("b", False, 4, "x")
    a2 = vote("a", False, 1, "x")
    c1 = vote("c", True, 2, "y")
    assert latest_votes([a1, b1, a2, c1]) == [b1, a2, c1]
    assert latest_votes([a2, a1]) == [a2]


def test_topic_evidence_shares_and_decay():
    votes = [vote("1", True, 0, "rag"), vote("2", False, 14, "rag", "agents")]
    evidence = topic_evidence(votes, NOW, timedelta(days=14))
    assert set(evidence) == {"rag", "agents"}
    assert evidence["rag"][0] == pytest.approx(1.0 + 0.25)
    assert evidence["rag"][1] == pytest.approx(1.0 - 0.25)
    assert evidence["agents"][0] == pytest.approx(0.25)
    assert evidence["agents"][1] == pytest.approx(-0.25)


def test_topic_evidence_drops_future_votes_and_votes_without_topics():
    votes = [vote("1", True, -2, "rag"), vote("2", True, 3), vote("3", False, 0, "speech")]
    evidence = topic_evidence(votes, NOW, timedelta(days=14))
    assert set(evidence) == {"speech"}
    assert evidence["speech"][0] == pytest.approx(1.0)
    assert evidence["speech"][1] == pytest.approx(-1.0)


def test_no_votes_keeps_weights():
    weights = {"rag": 1.0, "agents": 1.5, "speech": 0.5}
    assert update_weights(weights, [], NOW) == weights


def test_up_votes_raise_a_topic_and_scaling_lowers_the_rest():
    weights = {"rag": 1.0, "agents": 1.0}
    votes = [vote("1", True, 0, "rag"), vote("2", True, 0, "rag")]
    # rag: evidence 2, net 2 -> raw 1.5; agents raw 1.0; factor 2 / 2.5
    assert update_weights(weights, votes, NOW) == pytest.approx({"rag": 1.2, "agents": 0.8})


def test_topic_below_min_evidence_keeps_its_weight():
    weights = {"rag": 1.0, "agents": 1.0}
    votes = [vote("1", True, 14, "rag")]  # strength 0.5 < 1.0
    assert update_weights(weights, votes, NOW) == {"rag": 1.0, "agents": 1.0}


def test_clamping_happens_after_scaling():
    weights = {"a": 1.0, "b": 1.0, "c": 1.0, "d": 1.0}
    votes = [vote("1", True, 0, "a"), vote("2", True, 0, "a")]
    # raw a = 2.0, others 1.0; factor 4 / 5 -> a = 1.6 clamped to 1.5, others 0.8
    result = update_weights(weights, votes, NOW, rate=1.0, hi=1.5)
    assert result == pytest.approx({"a": 1.5, "b": 0.8, "c": 0.8, "d": 0.8})


def test_unknown_topics_ignored_order_kept_input_unchanged():
    weights = {"speech": 1.0, "rag": 1.0}
    votes = [vote("1", False, 0, "zzz", "rag"), vote("2", False, 0, "rag")]
    result = update_weights(weights, votes, NOW)
    assert list(result) == ["speech", "rag"]
    assert weights == {"speech": 1.0, "rag": 1.0}
    # rag: evidence 1.5, net -1.5 -> raw 0.5; factor 2 / 1.5
    assert result == pytest.approx({"speech": 1.333333, "rag": 0.666667}, abs=1e-6)


def test_bad_arguments_raise():
    weights = {"a": 1.0}
    for kwargs in (
        dict(rate=0),
        dict(rate=1.5),
        dict(lo=2.0, hi=1.0),
        dict(half_life=timedelta(0)),
        dict(min_evidence=-1),
    ):
        with pytest.raises(ValueError):
            update_weights(weights, [], NOW, **kwargs)
    with pytest.raises(ValueError):
        update_weights({"a": 1.0, "b": 0.0}, [], NOW)
