from collections import deque
from datetime import datetime, timedelta
from threading import Lock

from mailer.domain.ports import Clock

EVICTION_INTERVAL_CALLS = 256
MAX_TRACKED_KEYS = 4096


class SingleProcessRateLimiter:
    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self._hits: dict[str, deque[datetime]] = {}
        self._windows: dict[str, int] = {}
        self._calls = 0
        self._lock = Lock()

    def allow(self, key: str, limit: int, window_seconds: int) -> bool:
        now = self._clock.now()
        cutoff = now - timedelta(seconds=window_seconds)
        with self._lock:
            self._calls += 1
            self._windows[key] = window_seconds
            if (
                self._calls % EVICTION_INTERVAL_CALLS == 0
                or len(self._hits) > MAX_TRACKED_KEYS
            ):
                self._evict_expired(now)
            hits = self._hits.setdefault(key, deque())
            while hits and hits[0] <= cutoff:
                hits.popleft()
            if len(hits) >= limit:
                if not hits:
                    del self._hits[key]
                    self._windows.pop(key, None)
                return False
            hits.append(now)
            return True

    def _evict_expired(self, now: datetime) -> None:
        expired = []
        for key, hits in self._hits.items():
            cutoff = now - timedelta(seconds=self._windows.get(key, 0))
            while hits and hits[0] <= cutoff:
                hits.popleft()
            if not hits:
                expired.append(key)
        for key in expired:
            del self._hits[key]
            self._windows.pop(key, None)
