"""Cache implementation (stub: no singleflight, no SWR, no invalidation generation guard)."""
from __future__ import annotations

import time
from typing import Any, Callable, Dict, Optional, Tuple


class StampedeCache:
    def __init__(
        self,
        ttl_s: float = 1.0,
        swr_s: float = 2.0,
        clock: Optional[Callable[[], float]] = None,
    ) -> None:
        self.ttl_s = ttl_s
        self.swr_s = swr_s
        self.clock = clock or time.monotonic
        self._data: Dict[str, Tuple[Any, float]] = {}
        self._stats = {
            "hits": 0,
            "stale_hits": 0,
            "misses": 0,
            "coalesced": 0,
            "loads": 0,
            "suppressed_stale_writes": 0,
        }

    def get_or_load(self, key: str, loader: Callable[[], Any], force_refresh: bool = False) -> Any:
        now = self.clock()
        if not force_refresh and key in self._data:
            val, exp = self._data[key]
            if now < exp:
                self._stats["hits"] += 1
                return val
        self._stats["misses"] += 1
        self._stats["loads"] += 1
        val = loader()
        self._data[key] = (val, self.clock() + self.ttl_s)
        return val

    def set(self, key: str, value: Any) -> None:
        self._data[key] = (value, self.clock() + self.ttl_s)

    def invalidate(self, key: str) -> None:
        self._data.pop(key, None)

    def wait_for_revalidation(self, key: Optional[str] = None, timeout: float = 2.0) -> None:
        return None

    def stats(self) -> Dict[str, int]:
        return dict(self._stats)
