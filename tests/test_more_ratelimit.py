from briefing.ratelimit import RateLimiter


class FakeClock:
    def __init__(self):
        self.now = 50.0
        self.slept = []

    def __call__(self):
        return self.now

    def sleep(self, d):
        self.slept.append(d)
        self.now += d


def test_half_second_interval_sequence():
    c = FakeClock()
    r = RateLimiter(0.5, clock=c, sleep=c.sleep)
    assert r.wait() == 0.0
    c.now += 0.2
    assert abs(r.wait() - 0.3) < 1e-9
    c.now += 0.5
    assert r.wait() == 0.0
    assert abs(r.wait() - 0.5) < 1e-9


def test_zero_interval_never_sleeps():
    c = FakeClock()
    r = RateLimiter(0, clock=c, sleep=c.sleep)
    for _ in range(4):
        assert r.wait() == 0.0
    assert c.slept == []


def test_interval_counts_from_the_end_of_the_previous_wait():
    c = FakeClock()
    r = RateLimiter(2.0, clock=c, sleep=c.sleep)
    r.wait()
    r.wait()
    c.now += 1.5
    assert abs(r.wait() - 0.5) < 1e-9
