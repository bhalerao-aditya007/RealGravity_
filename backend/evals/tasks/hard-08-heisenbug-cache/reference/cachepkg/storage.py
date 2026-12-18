"""Authoritative versioned BackingDB and race-free CacheStore."""
from __future__ import annotations

import threading
import time
from typing import Any, Callable, Dict, Optional, Tuple

Hook = Callable[[str], None]
MISSING = object()


class BackingDB:
    """Thread-safe versioned key-value backing store."""

    def __init__(
        self,
        initial: Optional[Dict[str, Any]] = None,
        hook: Optional[Hook] = None,
    ) -> None:
        self._lock = threading.Lock()
        self._hook = hook
        self._version = 0
        self._data: Dict[str, Tuple[int, Any]] = {}
        if initial:
            for k, v in initial.items():
                self._version += 1
                self._data[k] = (self._version, v)

    def read(self, key: str) -> Any:
        if self._hook is not None:
            self._hook(f"db:read:{key}")
        with self._lock:
            entry = self._data.get(key)
            return None if entry is None else entry[1]

    def read_versioned(self, key: str) -> Tuple[int, Any]:
        """Returns `(version, value)`. Missing keys return `(latest_global_version, MISSING)`."""
        if self._hook is not None:
            self._hook(f"db:read_versioned:{key}")
        with self._lock:
            entry = self._data.get(key)
            if entry is None:
                return (self._version, MISSING)
            return entry

    def write(self, key: str, value: Any) -> int:
        if self._hook is not None:
            self._hook(f"db:write:{key}")
        with self._lock:
            self._version += 1
            self._data[key] = (self._version, value)
            return self._version

    def delete(self, key: str) -> int:
        if self._hook is not None:
            self._hook(f"db:delete:{key}")
        with self._lock:
            self._version += 1
            self._data.pop(key, None)
            return self._version

    def contains(self, key: str) -> bool:
        with self._lock:
            return key in self._data

    def raw_get(self, key: str, default: Any = None) -> Any:
        """Un-hooked read helper for test verification."""
        with self._lock:
            entry = self._data.get(key)
            return default if entry is None else entry[1]


class CacheStore:
    """Thread-safe in-memory cache store with invalidation epochs and version guards."""

    def __init__(
        self,
        max_size: int = 1024,
        clock: Callable[[], float] = time.monotonic,
        hook: Optional[Hook] = None,
    ) -> None:
        self._lock = threading.Lock()
        self._max_size = max_size
        self._clock = clock
        self._hook = hook
        # key -> (value, expires_at_or_None, version)
        self._entries: Dict[str, Tuple[Any, Optional[float], int]] = {}
        # Per-key invalidation epoch (monotonic counter incremented on every delete)
        self._epochs: Dict[str, int] = {}
        # Global generation counter incremented on clear()
        self._generation: int = 0

    def get(self, key: str, default: Any = MISSING) -> Any:
        if self._hook is not None:
            self._hook(f"cache:get:{key}")
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return default
            val, expires_at, _ver = entry
            if expires_at is not None and self._clock() >= expires_at:
                self._entries.pop(key, None)
                return default
            return val

    def get_with_epoch(self, key: str, default: Any = MISSING) -> Tuple[Any, Tuple[int, int]]:
        """Atomically read cached value (or default) and capture `(generation, key_epoch)`."""
        if self._hook is not None:
            self._hook(f"cache:get:{key}")
        with self._lock:
            token = (self._generation, self._epochs.get(key, 0))
            entry = self._entries.get(key)
            if entry is None:
                return default, token
            val, expires_at, _ver = entry
            if expires_at is not None and self._clock() >= expires_at:
                self._entries.pop(key, None)
                return default, token
            return val, token

    def set(self, key: str, value: Any, ttl_s: Optional[float] = None) -> None:
        if self._hook is not None:
            self._hook(f"cache:set:{key}")
        with self._lock:
            if key not in self._entries and len(self._entries) >= self._max_size:
                oldest_key = next(iter(self._entries))
                self._entries.pop(oldest_key, None)
            expires_at = None if ttl_s is None or ttl_s <= 0.0 else self._clock() + ttl_s
            existing = self._entries.get(key)
            ver = existing[2] if existing is not None else 0
            self._entries[key] = (value, expires_at, ver)

    def set_if_fresh(
        self,
        key: str,
        value: Any,
        token: Tuple[int, int],
        version: int,
        ttl_s: Optional[float] = None,
    ) -> bool:
        """Populate cache only if no invalidation/clear occurred and version does not regress."""
        if self._hook is not None:
            self._hook(f"cache:set:{key}")
        gen, epoch = token
        with self._lock:
            if self._generation != gen or self._epochs.get(key, 0) != epoch:
                return False
            existing = self._entries.get(key)
            if existing is not None and version < existing[2]:
                return False
            if existing is None and len(self._entries) >= self._max_size:
                oldest_key = next(iter(self._entries))
                self._entries.pop(oldest_key, None)
            expires_at = None if ttl_s is None or ttl_s <= 0.0 else self._clock() + ttl_s
            self._entries[key] = (value, expires_at, version)
            return True

    def delete(self, key: str) -> None:
        if self._hook is not None:
            self._hook(f"cache:delete:{key}")
        with self._lock:
            self._epochs[key] = self._epochs.get(key, 0) + 1
            self._entries.pop(key, None)

    def clear(self) -> None:
        if self._hook is not None:
            self._hook("cache:clear")
        with self._lock:
            self._generation += 1
            self._entries.clear()

    def peek_raw(self, key: str, default: Any = MISSING) -> Any:
        """Un-hooked cache inspection helper for tests."""
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return default
            val, expires_at, _ver = entry
            if expires_at is not None and self._clock() >= expires_at:
                return default
            return val

    def size(self) -> int:
        with self._lock:
            return len(self._entries)
