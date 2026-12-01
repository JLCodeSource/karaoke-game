"""One request limiter for the open write routes, keyed by the caller's address (karaoke-security-open-write-rate-limits)."""

import math
import time
from collections import deque
from collections.abc import Callable

Clock = Callable[[], float]


class SlidingWindow:
    """Allows ``limit`` hits per key in any ``window`` seconds. ``hit`` says how long to wait when the key is over."""

    def __init__(self, clock: Clock = time.monotonic) -> None:
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}
        self._longest = 0.0  # the longest window seen, so idle keys can be dropped without knowing each key's own
        self._swept = 0.0

    def hit(self, key: str, limit: int, window: float) -> int | None:
        """Count a request from ``key``. None: allowed. Otherwise the whole seconds to wait (at least 1); it is not counted."""
        now = self._clock()
        self._longest = max(self._longest, window)
        if now - self._swept >= self._longest:  # a sweep per window, not per request
            self._forget_idle(now)
            self._swept = now
        times = self._hits.setdefault(key, deque())
        while times and times[0] <= now - window:
            times.popleft()
        if len(times) >= limit:
            wait = times[0] + window - now if times else window
            return max(1, math.ceil(wait))
        times.append(now)
        return None

    def tracked(self) -> int:
        """How many keys are remembered."""
        return len(self._hits)

    def _forget_idle(self, now: float) -> None:
        for key, times in list(self._hits.items()):
            if not times or times[-1] <= now - self._longest:
                del self._hits[key]


windows = SlidingWindow()  # stub position: the one limiter the routes share
