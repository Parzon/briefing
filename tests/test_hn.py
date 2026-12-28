from datetime import UTC, datetime

import pytest

from briefing.hn import fetch_with_retry, parse_hits

PAYLOAD = {
    "hits": [
        {
            "objectID": "4101",
            "title": "Show HN: A tiny tutor model",
            "url": "https://example.com/tutor",
            "points": 312,
            "created_at_i": 1766426400,
        },
        {
            "objectID": "4102",
            "title": "Ask HN: Best book on networking?",
            "url": None,
            "points": None,
            "created_at_i": 1766430000,
        },
        {"objectID": "4103", "title": "", "url": "https://example.com/untitled", "points": 5},
        {"objectID": 4104, "title": "No date", "url": "", "points": 9},
    ]
}


def test_parse_hits_fields():
    items = parse_hits(PAYLOAD)
    assert [i.external_id for i in items] == ["4101", "4102", "4104"]
    a = items[0]
    assert (a.source, a.title, a.url, a.points) == (
        "hn",
        "Show HN: A tiny tutor model",
        "https://example.com/tutor",
        312,
    )
    assert a.published == datetime.fromtimestamp(1766426400, tz=UTC)


def test_missing_url_points_and_date():
    items = parse_hits(PAYLOAD)
    assert items[1].url == "https://news.ycombinator.com/item?id=4102"
    assert items[1].points == 0
    assert items[2].url == "https://news.ycombinator.com/item?id=4104"
    assert items[2].published is None


def test_no_hits_key():
    assert parse_hits({}) == []


class Flaky:
    def __init__(self, errors, result=None):
        self.errors = list(errors)
        self.calls = 0
        self.result = result if result is not None else {"hits": []}

    def __call__(self):
        self.calls += 1
        if self.errors:
            raise self.errors.pop(0)
        return self.result


def test_retries_then_succeeds():
    slept = []
    f = Flaky([TimeoutError("slow"), OSError("reset")], {"hits": [1]})
    assert fetch_with_retry(f, attempts=3, delay=1.0, sleep=slept.append) == {"hits": [1]}
    assert f.calls == 3
    assert slept == [1.0, 2.0]


def test_gives_up_after_the_last_attempt():
    slept = []
    f = Flaky([TimeoutError("1"), TimeoutError("2"), TimeoutError("3")])
    with pytest.raises(TimeoutError, match="3"):
        fetch_with_retry(f, attempts=3, delay=0.5, sleep=slept.append)
    assert f.calls == 3
    assert slept == [0.5, 1.0]


def test_other_errors_are_not_retried():
    f = Flaky([ValueError("bad json")])
    with pytest.raises(ValueError):
        fetch_with_retry(f, sleep=lambda d: None)
    assert f.calls == 1
