"""A rate limiter with an injectable clock, so tests never really sleep."""

import time
from collections.abc import Callable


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
