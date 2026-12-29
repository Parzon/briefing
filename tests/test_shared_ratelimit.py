"""The arXiv pause holds between processes and over a restart."""

import multiprocessing
import time

import pytest

from briefing.ratelimit import SharedRateLimiter
from briefing.store import SLOT_HORIZON, Store


class Clock:
    def __init__(self, now=1000.0):
        self.now = now
        self.slept = []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


def limiter(store, clock, interval=3.0, service="arxiv"):
    return SharedRateLimiter(store, service, interval, clock=clock, sleep=clock.sleep)


def test_first_call_is_free_and_later_ones_wait_for_what_is_left(tmp_path):
    store, clock = Store(str(tmp_path / "db")), Clock()
    shared = limiter(store, clock)
    assert shared.wait() == 0.0
    clock.now += 1.0
    assert shared.wait() == 2.0
    clock.now += 10.0
    assert shared.wait() == 0.0
    assert clock.slept == [2.0]


def test_a_restart_does_not_reset_it(tmp_path):
    clock = Clock()
    store = Store(str(tmp_path / "db"))
    limiter(store, clock).wait()
    store.close()
    clock.now += 0.5
    assert limiter(Store(str(tmp_path / "db")), clock).wait() == 2.5


def test_services_do_not_wait_for_each_other(tmp_path):
    store, clock = Store(str(tmp_path / "db")), Clock()
    limiter(store, clock).wait()
    assert limiter(store, clock, service="other").wait() == 0.0


def test_a_clock_that_was_wrong_does_not_stop_the_program(tmp_path):
    store = Store(str(tmp_path / "db"))
    limiter(store, Clock(1000.0 + 86400)).wait()
    assert limiter(store, Clock(1000.0)).wait() == 0.0  # the slot of tomorrow is not believed
    assert limiter(store, Clock(1000.0 - 3 * SLOT_HORIZON)).wait() == pytest.approx(3 * SLOT_HORIZON + 3)


def _take(path, barrier, results):
    store = Store(path)
    shared = SharedRateLimiter(store, "arxiv", 0.4)
    barrier.wait()
    for _ in range(2):
        shared.wait()
        results.put(time.time())
    store.close()


def test_two_processes_started_together_keep_apart(tmp_path):
    path = str(tmp_path / "db")
    context = multiprocessing.get_context("spawn")
    barrier, results = context.Barrier(2), context.Queue()
    processes = [context.Process(target=_take, args=(path, barrier, results)) for _ in range(2)]
    for process in processes:
        process.start()
    moments = sorted(results.get(timeout=20) for _ in range(4))
    for process in processes:
        process.join()
    gaps = [later - earlier for earlier, later in zip(moments, moments[1:], strict=False)]
    assert min(gaps) > 0.35  # a waking process may be a little late, which shortens the next gap
