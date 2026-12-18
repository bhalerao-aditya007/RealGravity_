# RG_CANARY_DEC02_b7e1d409c3a2f865
from __future__ import annotations

import threading
import time

import pytest

from stampede_cache import StampedeCache


class FakeClock:
    def __init__(self, start: float = 0.0) -> None:
        self._now = start
        self._lock = threading.Lock()

    def __call__(self) -> float:
        with self._lock:
            return self._now

    def advance(self, delta: float) -> None:
        with self._lock:
            self._now += delta


def test_singleflight_cold_stampede() -> None:
    clock = FakeClock()
    cache = StampedeCache(ttl_s=5.0, swr_s=5.0, clock=clock)
    calls = 0
    call_lock = threading.Lock()
    barrier = threading.Barrier(25)
    results = []

    def loader() -> str:
        nonlocal calls
        time.sleep(0.08)
        with call_lock:
            calls += 1
            return f"val-{calls}"

    def worker() -> None:
        barrier.wait()
        val = cache.get_or_load("hot", loader)
        with call_lock:
            results.append(val)

    threads = [threading.Thread(target=worker) for _ in range(25)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert calls == 1
    assert results == ["val-1"] * 25
    st = cache.stats()
    assert st["loads"] == 1
    assert st["coalesced"] == 24


def test_leader_failure_does_not_wedge() -> None:
    cache = StampedeCache(ttl_s=5.0, swr_s=5.0)
    barrier = threading.Barrier(5)
    errors = []
    lock = threading.Lock()

    def failing() -> str:
        time.sleep(0.04)
        raise RuntimeError("upstream 503")

    def worker() -> None:
        barrier.wait()
        try:
            cache.get_or_load("k", failing)
        except RuntimeError as exc:
            with lock:
                errors.append(str(exc))

    threads = [threading.Thread(target=worker) for _ in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(errors) == 5
    # Subsequent retry must succeed
    assert cache.get_or_load("k", lambda: "recovered") == "recovered"


def test_stale_while_revalidate_coalesced() -> None:
    clock = FakeClock()
    cache = StampedeCache(ttl_s=1.0, swr_s=5.0, clock=clock)
    assert cache.get_or_load("item", lambda: "v1") == "v1"

    clock.advance(2.0)  # stale window: 1.0 <= 2.0 < 6.0
    bg_calls = 0
    bg_lock = threading.Lock()
    release_bg = threading.Event()

    def slow_reload() -> str:
        nonlocal bg_calls
        with bg_lock:
            bg_calls += 1
        release_bg.wait(timeout=2.0)
        return "v2"

    t0 = time.monotonic()
    seen = [cache.get_or_load("item", slow_reload) for _ in range(15)]
    elapsed = time.monotonic() - t0
    assert seen == ["v1"] * 15
    assert elapsed < 0.25, "SWR readers must not block on background refresh"

    release_bg.set()
    cache.wait_for_revalidation("item", timeout=2.0)
    assert bg_calls == 1
    assert cache.get_or_load("item", lambda: "v3") == "v2"
    assert cache.stats()["stale_hits"] == 15


def test_write_invalidation_prevents_stale_overwrite() -> None:
    clock = FakeClock()
    cache = StampedeCache(ttl_s=5.0, swr_s=5.0, clock=clock)
    entered = threading.Event()
    proceed = threading.Event()

    def slow_loader() -> str:
        entered.set()
        proceed.wait(timeout=2.0)
        return "stale-old-value"

    t = threading.Thread(target=lambda: cache.get_or_load("doc", slow_loader))
    t.start()
    assert entered.wait(timeout=2.0)

    # Writer updates the cache while slow_loader is in flight
    cache.set("doc", "fresh-write")
    proceed.set()
    t.join(timeout=2.0)

    # Cache must keep fresh-write, NOT stale-old-value
    assert cache.get_or_load("doc", lambda: "should-not-run") == "fresh-write"
    assert cache.stats()["suppressed_stale_writes"] >= 1


def test_bg_swr_failure_does_not_poison_cache() -> None:
    clock = FakeClock()
    cache = StampedeCache(ttl_s=1.0, swr_s=5.0, clock=clock)
    assert cache.get_or_load("x", lambda: "good") == "good"
    clock.advance(2.0)

    def boom() -> str:
        raise ValueError("bg boom")

    assert cache.get_or_load("x", boom) == "good"
    cache.wait_for_revalidation("x", timeout=2.0)
    # Still serves stale good value and can successfully revalidate afterward
    assert cache.get_or_load("x", lambda: "better") == "good"
    cache.wait_for_revalidation("x", timeout=2.0)
    assert cache.get_or_load("x", lambda: "unused") == "better"
