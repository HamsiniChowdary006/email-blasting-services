from collections import deque
from datetime import datetime, timedelta
from threading import Lock

from mailer.domain.ports import Clock


class SingleProcessRateLimiter:
    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self._hits: dict[str, deque[datetime]] = {}
        self._lock = Lock()

    def allow(self, key: str, limit: int, window_seconds: int) -> bool:
        now = self._clock.now()
        cutoff = now - timedelta(seconds=window_seconds)
        with self._lock:
            hits = self._hits.setdefault(key, deque())
            while hits and hits[0] <= cutoff:
                hits.popleft()
            if len(hits) >= limit:
                return False
            hits.append(now)
            return True
