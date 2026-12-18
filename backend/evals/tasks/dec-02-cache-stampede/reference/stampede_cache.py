"""Reference implementation: singleflight + stale-while-revalidate + generation-guarded cache."""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional


@dataclass
class _Entry:
    value: Any
    fresh_until: float
    stale_until: float


class _InFlight:
    def __init__(self, generation: int) -> None:
        self.event = threading.Event()
        self.generation = generation
        self.has_value = False
        self.value: Any = None
        self.exc: Optional[BaseException] = None


class StampedeCache:
    def __init__(
        self,
        ttl_s: float = 1.0,
        swr_s: float = 2.0,
        clock: Optional[Callable[[], float]] = None,
    ) -> None:
        if ttl_s < 0 or swr_s < 0:
            raise ValueError("ttl_s and swr_s must be non-negative")
        self.ttl_s = float(ttl_s)
        self.swr_s = float(swr_s)
        self.clock = clock or time.monotonic
        self._lock = threading.Lock()
        self._entries: Dict[str, _Entry] = {}
        self._generations: Dict[str, int] = {}
        self._inflight: Dict[str, _InFlight] = {}
        self._bg_threads: Dict[str, threading.Thread] = {}
        self._stats: Dict[str, int] = {
            "hits": 0,
            "stale_hits": 0,
            "misses": 0,
            "coalesced": 0,
            "loads": 0,
            "suppressed_stale_writes": 0,
        }

    def _store_if_current(self, key: str, value: Any, started_gen: int) -> bool:
        now = self.clock()
        with self._lock:
            cur_gen = self._generations.get(key, 0)
            if cur_gen != started_gen:
                self._stats["suppressed_stale_writes"] += 1
                return False
            self._entries[key] = _Entry(
                value=value,
                fresh_until=now + self.ttl_s,
                stale_until=now + self.ttl_s + self.swr_s,
            )
            return True

    def _spawn_revalidation(self, key: str, loader: Callable[[], Any], started_gen: int) -> None:
        def _bg() -> None:
            try:
                value = loader()
            except BaseException:
                return
            else:
                self._store_if_current(key, value, started_gen)
            finally:
                with self._lock:
                    cur = self._bg_threads.get(key)
                    if cur is threading.current_thread():
                        self._bg_threads.pop(key, None)

        with self._lock:
            existing = self._bg_threads.get(key)
            if existing is not None and existing.is_alive():
                self._stats["coalesced"] += 1
                return
            self._stats["loads"] += 1
            t = threading.Thread(target=_bg, daemon=True)
            self._bg_threads[key] = t
            t.start()

    def get_or_load(
        self,
        key: str,
        loader: Callable[[], Any],
        force_refresh: bool = False,
    ) -> Any:
        while True:
            with self._lock:
                now = self.clock()
                entry = self._entries.get(key)
                if not force_refresh and entry is not None:
                    if now < entry.fresh_until:
                        self._stats["hits"] += 1
                        return entry.value
                    if now < entry.stale_until:
                        self._stats["stale_hits"] += 1
                        stale_val = entry.value
                        gen = self._generations.get(key, 0)
                        already_running = (
                            key in self._bg_threads and self._bg_threads[key].is_alive()
                        ) or (key in self._inflight)
                        if already_running:
                            self._stats["coalesced"] += 1
                            return stale_val
                        # Start background refresh while holding lock consistency
                        self._stats["loads"] += 1

                        def _bg_worker(k: str = key, g: int = gen, fn: Callable[[], Any] = loader) -> None:
                            try:
                                val = fn()
                            except BaseException:
                                return
                            else:
                                self._store_if_current(k, val, g)
                            finally:
                                with self._lock:
                                    if self._bg_threads.get(k) is threading.current_thread():
                                        self._bg_threads.pop(k, None)

                        t = threading.Thread(target=_bg_worker, daemon=True)
                        self._bg_threads[key] = t
                        t.start()
                        return stale_val

                flight = self._inflight.get(key)
                if flight is not None:
                    self._stats["coalesced"] += 1
                    is_leader = False
                else:
                    gen = self._generations.get(key, 0)
                    flight = _InFlight(generation=gen)
                    self._inflight[key] = flight
                    self._stats["misses"] += 1
                    self._stats["loads"] += 1
                    is_leader = True

            if not is_leader:
                flight.event.wait()
                if flight.exc is not None:
                    raise flight.exc
                return flight.value

            try:
                value = loader()
                self._store_if_current(key, value, flight.generation)
                flight.value = value
                flight.has_value = True
                return value
            except BaseException as exc:
                flight.exc = exc
                raise
            finally:
                with self._lock:
                    if self._inflight.get(key) is flight:
                        self._inflight.pop(key, None)
                    flight.event.set()

    def set(self, key: str, value: Any) -> None:
        now = self.clock()
        with self._lock:
            self._generations[key] = self._generations.get(key, 0) + 1
            self._entries[key] = _Entry(
                value=value,
                fresh_until=now + self.ttl_s,
                stale_until=now + self.ttl_s + self.swr_s,
            )

    def invalidate(self, key: str) -> None:
        with self._lock:
            self._generations[key] = self._generations.get(key, 0) + 1
            self._entries.pop(key, None)

    def wait_for_revalidation(self, key: Optional[str] = None, timeout: float = 2.0) -> None:
        deadline = time.monotonic() + timeout
        while True:
            with self._lock:
                if key is not None:
                    t = self._bg_threads.get(key)
                    threads = [t] if t is not None and t.is_alive() else []
                else:
                    threads = [t for t in self._bg_threads.values() if t.is_alive()]
            if not threads:
                return
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            for t in threads:
                t.join(timeout=max(0.01, deadline - time.monotonic()))

    def stats(self) -> Dict[str, int]:
        with self._lock:
            return dict(self._stats)
