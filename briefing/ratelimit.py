"""A rate limiter with an injectable clock, so tests never really sleep."""
import time


class RateLimiter:
    """Keeps calls at least `min_interval` seconds apart.

    `clock` returns the current time in seconds; `sleep` blocks for a number of seconds.
    A negative `min_interval` raises ValueError.
    """

    def __init__(self, min_interval: float, clock=time.monotonic, sleep=time.sleep):
        raise NotImplementedError

    def wait(self) -> float:
        """Block until at least `min_interval` seconds have passed since the previous
        `wait()` returned. Return the number of seconds slept (0.0 if none, and always
        0.0 on the first call)."""
        raise NotImplementedError
