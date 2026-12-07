"""One request limiter for the open write routes, keyed by the caller's address (karaoke-security-open-write-rate-limits)."""

import math
import time
from collections import deque
from collections.abc import Callable

from fastapi import Depends, Request
from fastapi.params import Depends as DependsParam

from client_guards import address_key, refuse_too_many_requests, same_origin
from settings import Settings, get_settings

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


windows = SlidingWindow()  # the one limiter every open write route shares


def limit_by_address(bucket: str, limit_of: Callable[[Settings], int]) -> Callable[[Request], None]:
    """A route dependency: 429 with Retry-After once the caller's address is over ``limit_of(settings)`` in the window.

    Routes with the same ``bucket`` share one allowance per address. The address is the real client's, as uvicorn
    resolved it from Caddy (``address_key``, the same key sign-in uses). The settings are read per request.
    """

    def check(request: Request) -> None:
        settings = get_settings()
        key = f"{bucket}:{address_key(request)}"
        wait = windows.hit(key, limit_of(settings), settings.rate_limit_window_seconds)
        if wait is not None:
            refuse_too_many_requests("Too many requests: try again shortly", wait)

    return check


def limited(bucket: str, limit_of: Callable[[Settings], int]) -> list[DependsParam]:
    """The guard of an open read route that anyone may reach from anywhere (a shared link): the allowance alone."""
    return [Depends(limit_by_address(bucket, limit_of))]


def same_origin_and_limited(bucket: str, limit_of: Callable[[Settings], int]) -> list[DependsParam]:
    """The guards of an open write route: cross-site requests are refused first, so they don't use up the allowance."""
    return [Depends(same_origin), *limited(bucket, limit_of)]
