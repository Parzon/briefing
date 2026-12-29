"""A rate limiter with an injectable clock, so tests never really sleep."""

import time
from collections.abc import Callable
from typing import Protocol


class SlowDownError(OSError):
    """A server said that it gets too many requests. `retry_after_seconds` is what it asked for, or None."""

    def __init__(self, retry_after_seconds: float | None = None) -> None:
        super().__init__("too many requests")
        self.retry_after_seconds = retry_after_seconds


class RateLimiter:
    """Keeps calls at least `min_interval` seconds apart.

    `clock` returns the current time in seconds; `sleep` blocks for a number of seconds.
    A negative `min_interval` raises ValueError.
    """

    def __init__(
        self,
        min_interval: float,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if min_interval < 0:
            raise ValueError("min_interval must not be negative")
        self._min_interval = min_interval
        self._clock = clock
        self._sleep = sleep
        self._last_returned: float | None = None

    def _seconds_remaining(self, now: float, last_returned: float) -> float:
        return self._min_interval - (now - last_returned)

    def wait(self) -> float:
        """Block until at least `min_interval` seconds have passed since the previous
        `wait()` returned. Return the number of seconds slept (0.0 if none, and always
        0.0 on the first call)."""
        now = self._clock()
        if self._last_returned is None:
            self._last_returned = now
            return 0.0
        remaining = self._seconds_remaining(now, self._last_returned)
        if remaining <= 0:
            self._last_returned = now
            return 0.0
        self._sleep(remaining)
        self._last_returned = self._clock()
        return remaining


class SlotStore(Protocol):
    """Where the last request time is kept; `store.Store` in the program."""

    def take_slot(self, service: str, now: float, interval_seconds: float) -> float: ...


class SharedRateLimiter:
    """Like RateLimiter, for several processes at once: the last request time lives in the database.

    `clock` must be the time of day (`time.time`), because the time since start of `time.monotonic` means nothing to
    another process or after a restart.
    """

    def __init__(
        self,
        slots: SlotStore,
        service: str,
        min_interval: float,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._slots = slots
        self._service = service
        self._min_interval = min_interval
        self._clock = clock
        self._sleep = sleep

    def wait(self) -> float:
        """Take the next free slot and block until it comes. Return the number of seconds slept."""
        now = self._clock()
        seconds = self._slots.take_slot(self._service, now, self._min_interval) - now
        if seconds <= 0:
            return 0.0
        self._sleep(seconds)
        return seconds


class Limiter(Protocol):
    """Anything that can make a caller wait its turn."""

    def wait(self) -> float: ...
