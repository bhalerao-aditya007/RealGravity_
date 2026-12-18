"""Reference implementation: fair multi-tenant rate limiter with burst credit and reserve protection."""
from __future__ import annotations

import threading
import time
from collections import deque
from typing import Callable, Deque, Dict, Optional, Tuple


class MultiTenantLimiter:
    def __init__(
        self,
        global_rps: float,
        per_tenant_rps: float,
        burst_capacity: float,
        tenant_reserve_fraction: float = 0.5,
        window_s: float = 1.0,
        clock: Optional[Callable[[], float]] = None,
    ) -> None:
        if global_rps <= 0 or per_tenant_rps <= 0 or burst_capacity <= 0 or window_s <= 0:
            raise ValueError("Rates, burst_capacity, and window_s must be positive")
        if not (0.0 <= tenant_reserve_fraction < 1.0):
            raise ValueError("tenant_reserve_fraction must be in [0.0, 1.0)")

        self.global_rps = float(global_rps)
        self.per_tenant_rps = float(per_tenant_rps)
        self.burst_capacity = float(burst_capacity)
        self.tenant_reserve_fraction = float(tenant_reserve_fraction)
        self.window_s = float(window_s)
        self.clock = clock or time.monotonic

        self._lock = threading.Lock()
        self._global_cap = max(self.global_rps, self.burst_capacity)
        self._global_tokens = self._global_cap
        self._global_last: Optional[float] = None

        self._tenant_tokens: Dict[str, float] = {}
        self._tenant_last: Dict[str, float] = {}
        self._tenant_spend: Dict[str, Deque[Tuple[float, float]]] = {}
        self._tenant_spend_sum: Dict[str, float] = {}
        self._tenant_seen: Dict[str, float] = {}

        self._allowed = 0
        self._denied = 0
        self._tenant_stats: Dict[str, Dict[str, int]] = {}

    def _refill_global(self, ts: float) -> None:
        if self._global_last is None:
            self._global_last = ts
            return
        elapsed = max(0.0, ts - self._global_last)
        if ts > self._global_last:
            self._global_last = ts
        self._global_tokens = min(self._global_cap, self._global_tokens + elapsed * self.global_rps)

    def _refill_tenant(self, tenant_id: str, ts: float) -> None:
        if tenant_id not in self._tenant_tokens:
            self._tenant_tokens[tenant_id] = self.burst_capacity
            self._tenant_last[tenant_id] = ts
            return
        last = self._tenant_last[tenant_id]
        elapsed = max(0.0, ts - last)
        if ts > last:
            self._tenant_last[tenant_id] = ts
        self._tenant_tokens[tenant_id] = min(
            self.burst_capacity,
            self._tenant_tokens[tenant_id] + elapsed * self.per_tenant_rps,
        )

    def _prune_window(self, ts: float) -> int:
        cutoff = ts - self.window_s
        for tid in list(self._tenant_seen.keys()):
            if self._tenant_seen[tid] < cutoff:
                self._tenant_seen.pop(tid, None)
        for tid, dq in list(self._tenant_spend.items()):
            total = self._tenant_spend_sum.get(tid, 0.0)
            while dq and dq[0][0] < cutoff:
                _, amt = dq.popleft()
                total -= amt
            if not dq:
                self._tenant_spend.pop(tid, None)
                self._tenant_spend_sum.pop(tid, None)
            else:
                self._tenant_spend_sum[tid] = max(0.0, total)
        return len(self._tenant_seen)

    def allow(self, tenant_id: str, cost: float = 1.0, now: Optional[float] = None) -> bool:
        if not isinstance(tenant_id, str) or not tenant_id:
            raise ValueError("tenant_id must be a non-empty string")
        if cost <= 0:
            raise ValueError("cost must be positive")

        cost = float(cost)
        with self._lock:
            ts = float(self.clock() if now is None else now)
            self._refill_global(ts)
            self._refill_tenant(tenant_id, ts)
            self._tenant_seen[tenant_id] = ts
            active = self._prune_window(ts)
            tstat = self._tenant_stats.setdefault(tenant_id, {"allowed": 0, "denied": 0})

            if self._tenant_tokens[tenant_id] < cost or self._global_tokens < cost:
                self._denied += 1
                tstat["denied"] += 1
                return False

            if active >= 2:
                fair_share = (self.global_rps * self.window_s) / active
                reserve_floor = self._global_cap * self.tenant_reserve_fraction
                recent = self._tenant_spend_sum.get(tenant_id, 0.0)
                if recent + cost > fair_share and (self._global_tokens - cost) < reserve_floor:
                    self._denied += 1
                    tstat["denied"] += 1
                    return False

            self._tenant_tokens[tenant_id] -= cost
            self._global_tokens -= cost
            dq = self._tenant_spend.setdefault(tenant_id, deque())
            dq.append((ts, cost))
            self._tenant_spend_sum[tenant_id] = self._tenant_spend_sum.get(tenant_id, 0.0) + cost

            self._allowed += 1
            tstat["allowed"] += 1
            return True

    def active_tenants(self, now: Optional[float] = None) -> int:
        with self._lock:
            ts = float(self.clock() if now is None else now)
            return self._prune_window(ts)

    def stats(self, tenant_id: Optional[str] = None) -> dict:
        with self._lock:
            if tenant_id is not None:
                st = self._tenant_stats.get(tenant_id, {"allowed": 0, "denied": 0})
                return {"allowed": st["allowed"], "denied": st["denied"]}
            return {
                "allowed": self._allowed,
                "denied": self._denied,
                "tenants": {k: dict(v) for k, v in self._tenant_stats.items()},
            }

    def reset(self) -> None:
        with self._lock:
            self._global_tokens = self._global_cap
            self._global_last = None
            self._tenant_tokens.clear()
            self._tenant_last.clear()
            self._tenant_spend.clear()
            self._tenant_spend_sum.clear()
            self._tenant_seen.clear()
            self._allowed = 0
            self._denied = 0
            self._tenant_stats.clear()
