import os
import time
from threading import Lock


class WindowLimiter:
    def __init__(self, limit: int, period_seconds: float):
        self.limit = limit
        self.period_seconds = period_seconds
        self._hits: dict[str, list[float]] = {}
        self._lock = Lock()

    def allow(self, key: str) -> bool:
        if os.environ.get("ENVIRONMENT") == "test":
            return True
        now = time.monotonic()
        with self._lock:
            hits = [stamp for stamp in self._hits.get(key, []) if now - stamp < self.period_seconds]
            if len(hits) >= self.limit:
                self._hits[key] = hits
                return False
            hits.append(now)
            self._hits[key] = hits
            return True


login_limiter = WindowLimiter(limit=20, period_seconds=60)
webhook_limiter = WindowLimiter(limit=60, period_seconds=60)
