"""Shared per-user limits for commands, REST search and WebSocket additions."""

import time
import math
from collections import defaultdict, deque


class RateLimiter:
    def __init__(self):
        self.events: dict[tuple[str, int], deque[float]] = defaultdict(deque)

    def allow(self, scope: str, user_id: int, limit: int, window: float = 60) -> bool:
        now = time.monotonic()
        if len(self.events) > 4096:
            self.events = defaultdict(deque, {
                key: times for key, times in self.events.items()
                if times and now - times[-1] < 300
            })
        times = self.events[(scope, user_id)]
        while times and now - times[0] >= window:
            times.popleft()
        if len(times) >= limit:
            return False
        times.append(now)
        return True

    def retry_after(self, scope: str, user_id: int, limit: int, window: float = 60) -> int:
        times = self.events.get((scope, user_id))
        now = time.monotonic()
        if not times:
            return 0
        active = [t for t in times if now - t < window]
        return max(1, math.ceil(window - (now - active[0]))) if len(active) >= limit else 0


limits = RateLimiter()
