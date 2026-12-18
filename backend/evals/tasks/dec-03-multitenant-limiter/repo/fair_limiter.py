"""Multi-tenant rate limiter (stub: single global bucket allows heavy tenants to starve small ones)."""
from __future__ import annotations

import time
from typing import Callable, Dict, Optional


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
        self.global_rps = global_rps
        self.per_tenant_rps = per_tenant_rps
        self.burst_capacity = burst_capacity
        self.tenant_reserve_fraction = tenant_reserve_fraction
        self.window_s = window_s
        self.clock = clock or time.monotonic
        self._global_cap = max(global_rps, burst_capacity)
        self._global_tokens = self._global_cap
        self._last_ts = self.clock()
        self._allowed = 0
        self._denied = 0
        self._tenants: Dict[str, Dict[str, int]] = {}

    def allow(self, tenant_id: str, cost: float = 1.0, now: Optional[float] = None) -> bool:
        ts = self.clock() if now is None else now
        elapsed = max(0.0, ts - self._last_ts)
        self._last_ts = ts
        self._global_tokens = min(self._global_cap, self._global_tokens + elapsed * self.global_rps)
        tstat = self._tenants.setdefault(tenant_id, {"allowed": 0, "denied": 0})
        if self._global_tokens >= cost:
            self._global_tokens -= cost
            self._allowed += 1
            tstat["allowed"] += 1
            return True
        self._denied += 1
        tstat["denied"] += 1
        return False

    def active_tenants(self, now: Optional[float] = None) -> int:
        return len(self._tenants)

    def stats(self, tenant_id: Optional[str] = None) -> dict:
        if tenant_id is not None:
            return dict(self._tenants.get(tenant_id, {"allowed": 0, "denied": 0}))
        return {"allowed": self._allowed, "denied": self._denied, "tenants": dict(self._tenants)}

    def reset(self) -> None:
        self._global_tokens = self._global_cap
        self._allowed = 0
        self._denied = 0
        self._tenants.clear()
