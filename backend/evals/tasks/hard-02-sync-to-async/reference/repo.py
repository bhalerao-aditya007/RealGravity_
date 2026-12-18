"""Async repository layer with sync wrappers (reference solution)."""
from __future__ import annotations

import asyncio
import threading
import time
from typing import Any, Dict, List, Optional, Sequence

from utils import async_sleep, run_sync


class ItemRepo:
    def __init__(self, latency: float = 0.05) -> None:
        self.latency = float(latency)
        self._store: Dict[str, Dict[str, Any]] = {}
        self._lock = threading.Lock()

    async def _simulate_io(self) -> None:
        if self.latency > 0:
            await async_sleep(self.latency)

    async def aget(self, key: str) -> Optional[Dict[str, Any]]:
        await self._simulate_io()
        with self._lock:
            val = self._store.get(key)
            return dict(val) if val is not None else None

    async def aput(self, key: str, value: Any) -> Dict[str, Any]:
        await self._simulate_io()
        record = {"key": key, "value": value, "updated_at": time.time()}
        with self._lock:
            self._store[key] = record
        return dict(record)

    async def adelete(self, key: str) -> bool:
        await self._simulate_io()
        with self._lock:
            return self._store.pop(key, None) is not None

    async def alist(self, prefix: str = "") -> List[str]:
        await self._simulate_io()
        with self._lock:
            return sorted(k for k in self._store if k.startswith(prefix))

    async def afetch_many(self, keys: Sequence[str]) -> Dict[str, Optional[Dict[str, Any]]]:
        key_list = list(keys)
        values = await asyncio.gather(*(self.aget(k) for k in key_list))
        return dict(zip(key_list, values))

    # Sync wrappers (safe both outside and inside a running event loop)
    def get(self, key: str) -> Optional[Dict[str, Any]]:
        return run_sync(self.aget(key))

    def put(self, key: str, value: Any) -> Dict[str, Any]:
        return run_sync(self.aput(key, value))

    def delete(self, key: str) -> bool:
        return run_sync(self.adelete(key))

    def list_items(self, prefix: str = "") -> List[str]:
        return run_sync(self.alist(prefix))

    def fetch_many(self, keys: Sequence[str]) -> Dict[str, Optional[Dict[str, Any]]]:
        return run_sync(self.afetch_many(keys))
