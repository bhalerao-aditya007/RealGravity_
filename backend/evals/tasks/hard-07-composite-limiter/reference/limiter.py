"""Thread-safe composite token bucket + sliding window + AIMD limiter."""
from __future__ import annotations

import math
import threading
import time
from collections import deque
from typing import Callable, Deque, Dict, Union


def _validate_positive_finite(name: str, value: float) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a positive finite number")
    val = float(value)
    if not math.isfinite(val) or val <= 0.0:
        raise ValueError(f"{name} must be > 0 and finite, got {value!r}")
    return val


class CompositeLimiter:
    """Composite rate limiter combining token bucket, sliding window, and AIMD scaling."""

    def __init__(
        self,
        bucket_capacity: float,
        refill_rate: float,
        window_limit: int,
        window_s: float,
        initial_scale: float = 1.0,
        min_scale: float = 0.25,
        max_scale: float = 2.0,
        aimd_increase: float = 0.1,
        aimd_decrease: float = 0.5,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._bucket_capacity = _validate_positive_finite("bucket_capacity", bucket_capacity)
        self._refill_rate = _validate_positive_finite("refill_rate", refill_rate)
        if isinstance(window_limit, bool) or not isinstance(window_limit, int) or window_limit <= 0:
            raise ValueError(f"window_limit must be a positive int, got {window_limit!r}")
        self._window_limit = window_limit
        self._window_s = _validate_positive_finite("window_s", window_s)

        self._min_scale = _validate_positive_finite("min_scale", min_scale)
        self._max_scale = _validate_positive_finite("max_scale", max_scale)
        if self._min_scale > self._max_scale:
            raise ValueError("min_scale must be <= max_scale")
        self._scale = _validate_positive_finite("initial_scale", initial_scale)
        if not (self._min_scale <= self._scale <= self._max_scale):
            raise ValueError("initial_scale must lie within [min_scale, max_scale]")

        self._aimd_increase = _validate_positive_finite("aimd_increase", aimd_increase)
        self._aimd_decrease = _validate_positive_finite("aimd_decrease", aimd_decrease)
        if not (0.0 < self._aimd_decrease < 1.0):
            raise ValueError("aimd_decrease must be strictly between 0 and 1")

        self._clock = clock
        self._lock = threading.Lock()
        t0 = float(self._clock())
        self._last_time = t0
        self._tokens = self._bucket_capacity
        self._window: Deque[float] = deque()

    def _advance_locked(self) -> float:
        raw_now = float(self._clock())
        now = raw_now if raw_now > self._last_time else self._last_time
        dt = now - self._last_time
        self._last_time = now

        if dt > 0.0:
            effective_rate = self._refill_rate * self._scale
            refilled = self._tokens + dt * effective_rate
            self._tokens = self._bucket_capacity if refilled > self._bucket_capacity else refilled

        cutoff = now - self._window_s
        while self._window and self._window[0] <= cutoff:
            self._window.popleft()
        return now

    def _effective_limit_locked(self) -> int:
        return max(1, math.floor(self._window_limit * self._scale))

    def allow(self, cost: float = 1.0) -> bool:
        c = _validate_positive_finite("cost", cost)
        with self._lock:
            now = self._advance_locked()
            eff_limit = self._effective_limit_locked()
            if self._tokens >= c and len(self._window) < eff_limit:
                self._tokens -= c
                self._window.append(now)
                return True
            return False

    def record_success(self) -> float:
        with self._lock:
            self._advance_locked()
            new_scale = self._scale + self._aimd_increase
            self._scale = self._max_scale if new_scale > self._max_scale else new_scale
            return self._scale

    def record_congestion(self) -> float:
        with self._lock:
            self._advance_locked()
            new_scale = self._scale * self._aimd_decrease
            self._scale = self._min_scale if new_scale < self._min_scale else new_scale
            return self._scale

    def snapshot(self) -> Dict[str, Union[float, int]]:
        with self._lock:
            self._advance_locked()
            return {
                "tokens": self._tokens,
                "window_count": len(self._window),
                "effective_limit": self._effective_limit_locked(),
                "effective_rate": self._refill_rate * self._scale,
                "scale": self._scale,
            }
