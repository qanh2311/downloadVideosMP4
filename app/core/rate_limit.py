from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

from fastapi import Request

from app.core.errors import RateLimitError


class InMemoryRateLimiter:
    """Sliding-window in-memory rate limiter keyed by (bucket, client_ip)."""

    def __init__(self, window_seconds: int = 60) -> None:
        self.window_seconds = window_seconds
        self._hits: dict[tuple[str, str], deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, bucket: str, client_key: str, max_requests: int) -> None:
        if max_requests <= 0:
            return

        now = time.monotonic()
        cutoff = now - self.window_seconds
        key = (bucket, client_key)

        with self._lock:
            queue = self._hits[key]
            while queue and queue[0] <= cutoff:
                queue.popleft()

            if len(queue) >= max_requests:
                retry_after = max(1, int(self.window_seconds - (now - queue[0])) + 1)
                raise RateLimitError(
                    f"Bạn đã gửi quá nhiều yêu cầu. Vui lòng thử lại sau khoảng {retry_after} giây."
                )

            queue.append(now)

            # Opportunistic cleanup for stale keys when map grows large
            if len(self._hits) > 1000:
                stale_keys = [
                    k for k, q in self._hits.items() if not q or q[-1] <= cutoff
                ]
                for k in stale_keys:
                    del self._hits[k]

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


def get_client_ip(request: Request) -> str:
    """Return client IP address from the connection (local app does not blindly trust X-Forwarded-For)."""
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


rate_limiter = InMemoryRateLimiter(window_seconds=60)
