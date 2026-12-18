"""Token expiration window and bucketing helpers with injectable clock."""
from __future__ import annotations

import time
from typing import Callable


class TokenWindow:
    def __init__(self, ttl_s: float, clock: Callable[[], float] = time.monotonic) -> None:
        self.ttl_s = ttl_s
        self._clock = clock
        self.created_at = self._clock()

    def is_expired(self) -> bool:
        return (self._clock() - self.created_at) >= self.ttl_s

    def remaining(self) -> float:
        return max(0.0, self.ttl_s - (self._clock() - self.created_at))


def current_bucket(width_s: int = 1, clock: Callable[[], float] = time.monotonic) -> int:
    return int(clock()) // width_s
