from datetime import UTC, datetime

import pytest

from briefing.hn import fetch_with_retry, parse_hits


def test_other_hits():
    items = parse_hits(
        {
            "hits": [
                {"objectID": "9", "title": "T", "points": 0, "created_at_i": 1700000000},
                {"objectID": "10", "title": None, "url": "https://x.example"},
                {"objectID": "11", "title": "U", "url": "https://x.example/u", "points": 12},
            ]
        }
    )
    assert [(i.external_id, i.url, i.points) for i in items] == [
        ("9", "https://news.ycombinator.com/item?id=9", 0),
        ("11", "https://x.example/u", 12),
    ]
    assert items[0].published == datetime.fromtimestamp(1700000000, tz=UTC)
    assert items[1].published is None
    assert all(i.source == "hn" for i in items)
    assert parse_hits({"hits": []}) == []


class Flaky:
    def __init__(self, errors):
        self.errors = list(errors)
        self.calls = 0

    def __call__(self):
        self.calls += 1
        if self.errors:
            raise self.errors.pop(0)
        return {"ok": True}


def test_doubling_waits_over_four_attempts():
    slept = []
    f = Flaky([ConnectionResetError("a"), TimeoutError("b"), OSError("c")])
    assert fetch_with_retry(f, attempts=4, delay=2.0, sleep=slept.append) == {"ok": True}
    assert slept == [2.0, 4.0, 8.0] and f.calls == 4


def test_single_attempt_raises_at_once_without_sleeping():
    slept = []
    f = Flaky([OSError("down")])
    with pytest.raises(OSError):
        fetch_with_retry(f, attempts=1, sleep=slept.append)
    assert slept == [] and f.calls == 1


def test_key_error_is_not_retried():
    f = Flaky([KeyError("x")])
    with pytest.raises(KeyError):
        fetch_with_retry(f, sleep=lambda d: None)
    assert f.calls == 1
