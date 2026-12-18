"""Token expiration window and bucketing helpers."""
from __future__ import annotations

import time


class TokenWindow:
    def __init__(self, ttl_s: float) -> None:
        self.ttl_s = ttl_s
        self.created_at = time.time()

    def is_expired(self) -> bool:
        return (time.time() - self.created_at) >= self.ttl_s

    def remaining(self) -> float:
        return max(0.0, self.ttl_s - (time.time() - self.created_at))


def current_bucket(width_s: int = 1) -> int:
    return int(time.time()) // width_s
