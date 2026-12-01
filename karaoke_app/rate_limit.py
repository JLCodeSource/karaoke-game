"""One request limiter for the open write routes, keyed by the caller's address (karaoke-security-open-write-rate-limits)."""

import time
from collections.abc import Callable

Clock = Callable[[], float]


class SlidingWindow:
    """Allows ``limit`` hits per key in any ``window`` seconds. ``hit`` says how long to wait when the key is over."""

    def __init__(self, clock: Clock = time.monotonic) -> None:
        self._clock = clock

    def hit(self, key: str, limit: int, window: float) -> int | None:  # stub: never limits
        del key, limit, window
        return None

    def tracked(self) -> int:  # stub
        return 0
