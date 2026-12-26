"""A sliding-window rate limiter kept in memory."""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable


class RateLimiter:
    def __init__(
        self, limit: int, window: float = 60, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._limit = limit
        self._window = window
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}

    def _recent(self, key: str) -> deque[float]:
        cutoff = self._clock() - self._window
        if len(self._hits) > 10_000:
            self._hits = {k: hits for k, hits in self._hits.items() if hits and hits[-1] > cutoff}
        hits = self._hits.setdefault(key, deque())
        while hits and hits[0] <= cutoff:
            hits.popleft()
        return hits

    def blocked(self, key: str) -> bool:
        """True if the key has used up its limit. Does not count as a use."""
        return self._limit > 0 and len(self._recent(key)) >= self._limit

    def hit(self, key: str) -> bool:
        """Record a use. Returns False if it is over the limit."""
        if self._limit <= 0:
            return True
        if self.blocked(key):
            return False
        self._recent(key).append(self._clock())
        return True
