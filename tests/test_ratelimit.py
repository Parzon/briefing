import pytest

from briefing.ratelimit import RateLimiter


class FakeClock:
    def __init__(self):
        self.now = 100.0
        self.slept = []

    def __call__(self):
        return self.now

    def sleep(self, d):
        self.slept.append(d)
        self.now += d


def limiter(interval=3.0):
    c = FakeClock()
    return c, RateLimiter(interval, clock=c, sleep=c.sleep)


def test_first_call_does_not_wait():
    c, r = limiter()
    assert r.wait() == 0.0
    assert c.slept == []


def test_second_call_waits_the_full_interval():
    c, r = limiter()
    r.wait()
    assert r.wait() == 3.0
    assert c.slept == [3.0]


def test_partial_wait_after_some_time_passed():
    c, r = limiter()
    r.wait()
    c.now += 1.0
    assert abs(r.wait() - 2.0) < 1e-9


def test_no_wait_when_enough_time_passed():
    c, r = limiter()
    r.wait()
    c.now += 5.0
    assert r.wait() == 0.0
    assert c.slept == []


def test_calls_are_spaced_at_least_the_interval_apart():
    c, r = limiter()
    times = []
    for _ in range(5):
        r.wait()
        times.append(c.now)
    assert all(b - a >= 3.0 - 1e-9 for a, b in zip(times, times[1:], strict=False))


def test_negative_interval_is_rejected():
    with pytest.raises(ValueError):
        RateLimiter(-1)
