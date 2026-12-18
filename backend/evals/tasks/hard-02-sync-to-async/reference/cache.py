"""Async TTL cache with per-loop single-flight coalescing (reference solution)."""
from __future__ import annotations

import asyncio
import threading
import time
import weakref
from collections import OrderedDict
from typing import Any, Awaitable, Callable, Dict, Tuple

from utils import run_sync


class AsyncTTLCache:
    def __init__(self, ttl_s: float = 60.0, max_size: int = 256) -> None:
        self.ttl_s = float(ttl_s)
        self.max_size = int(max_size)
        self._data: "OrderedDict[str, Tuple[float, Any]]" = OrderedDict()
        self._data_lock = threading.RLock()
        self._loop_key_locks: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, Dict[str, asyncio.Lock]]" = (
            weakref.WeakKeyDictionary()
        )

    def _get_key_lock(self, key: str) -> asyncio.Lock:
        loop = asyncio.get_running_loop()
        with self._data_lock:
            locks = self._loop_key_locks.get(loop)
            if locks is None:
                locks = {}
                self._loop_key_locks[loop] = locks
            lock = locks.get(key)
            if lock is None:
                lock = asyncio.Lock()
                locks[key] = lock
            return lock

    def _get_sync(self, key: str) -> Tuple[bool, Any]:
        with self._data_lock:
            entry = self._data.get(key)
            if entry is None:
                return False, None
            expires_at, value = entry
            if time.monotonic() >= expires_at:
                self._data.pop(key, None)
                return False, None
            self._data.move_to_end(key)
            return True, value

    def _set_sync(self, key: str, value: Any) -> None:
        expires_at = time.monotonic() + self.ttl_s
        with self._data_lock:
            if key in self._data:
                self._data.move_to_end(key)
            self._data[key] = (expires_at, value)
            while len(self._data) > self.max_size:
                self._data.popitem(last=False)

    def _delete_sync(self, key: str) -> bool:
        with self._data_lock:
            return self._data.pop(key, None) is not None

    def _clear_sync(self) -> None:
        with self._data_lock:
            self._data.clear()

    @property
    def size(self) -> int:
        with self._data_lock:
            return len(self._data)

    async def aget(self, key: str) -> Tuple[bool, Any]:
        return self._get_sync(key)

    async def aset(self, key: str, value: Any) -> None:
        self._set_sync(key, value)

    async def adelete(self, key: str) -> bool:
        return self._delete_sync(key)

    async def aclear(self) -> None:
        self._clear_sync()

    async def aget_or_load(self, key: str, loader: Callable[[], Awaitable[Any]]) -> Any:
        hit, val = self._get_sync(key)
        if hit:
            return val
        lock = self._get_key_lock(key)
        async with lock:
            hit, val = self._get_sync(key)
            if hit:
                return val
            loaded = await loader()
            if loaded is not None:
                self._set_sync(key, loaded)
            return loaded

    # Sync wrappers (safe both outside and inside a running event loop)
    def get(self, key: str) -> Tuple[bool, Any]:
        return run_sync(self.aget(key))

    def set(self, key: str, value: Any) -> None:
        run_sync(self.aset(key, value))

    def delete(self, key: str) -> bool:
        return run_sync(self.adelete(key))

    def clear(self) -> None:
        run_sync(self.aclear())
