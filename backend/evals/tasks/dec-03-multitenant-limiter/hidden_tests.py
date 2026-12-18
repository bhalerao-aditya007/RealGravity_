# RG_CANARY_DEC03_c9d3f618a5b4e270
from __future__ import annotations

import threading

import pytest

from fair_limiter import MultiTenantLimiter


def test_validation() -> None:
    with pytest.raises(ValueError):
        MultiTenantLimiter(0, 5, 5)
    with pytest.raises(ValueError):
        MultiTenantLimiter(10, 5, 5, tenant_reserve_fraction=1.0)
    lim = MultiTenantLimiter(10, 5, 5)
    with pytest.raises(ValueError):
        lim.allow("t1", cost=0)
    with pytest.raises(ValueError):
        lim.allow("", cost=1)


def test_single_tenant_burst_and_refill() -> None:
    lim = MultiTenantLimiter(global_rps=20, per_tenant_rps=5, burst_capacity=6, tenant_reserve_fraction=0.5)
    allowed = [lim.allow("solo", now=0.0) for _ in range(10)]
    assert allowed == [True] * 6 + [False] * 4
    # After 0.4s at 5 rps -> 2 tokens refilled
    assert lim.allow("solo", now=0.4) is True
    assert lim.allow("solo", now=0.4) is True
    assert lim.allow("solo", now=0.4) is False


def test_heavy_tenant_never_starves_small_tenants() -> None:
    lim = MultiTenantLimiter(global_rps=20, per_tenant_rps=10, burst_capacity=10, tenant_reserve_fraction=0.5)
    small_allowed = 0
    small_total = 0

    for tick in range(50):
        now = tick * 0.1  # 5 seconds total
        # Small tenants send 1 req every 0.5s (2 rps each)
        if tick % 5 == 0:
            for sid in ("small-1", "small-2", "small-3"):
                small_total += 1
                if lim.allow(sid, now=now):
                    small_allowed += 1
        # Heavy tenant hammers 30 req every 0.1s
        for _ in range(30):
            lim.allow("heavy", now=now)

    assert small_allowed == small_total, f"Small tenants starved: {small_allowed}/{small_total}"


def test_multiple_heavy_tenants_exceeding_global_cannot_starve_small() -> None:
    # 5 heavy tenants x 10 rps = 50 rps >> 20 global rps
    lim = MultiTenantLimiter(global_rps=20, per_tenant_rps=10, burst_capacity=10, tenant_reserve_fraction=0.5)
    small_ok = 0
    small_sent = 0

    for tick in range(40):
        now = tick * 0.1
        if tick % 5 == 0:
            small_sent += 1
            if lim.allow("small-vip", now=now):
                small_ok += 1
        for h in range(5):
            for _ in range(10):
                lim.allow(f"heavy-{h}", now=now)

    assert small_ok == small_sent, f"Quiet tenant starved by heavy group: {small_ok}/{small_sent}"
    # Heavy tenants should still have gotten meaningful throughput
    assert lim.stats("heavy-0")["allowed"] > 0

    # A brand-new small tenant arriving AFTER heavy tenants are pegging the limiter
    # must also be admitted once the next refill window opens.
    late_ok = 0
    late_sent = 0
    for tick in range(40, 60):
        now = tick * 0.1
        for h in range(5):
            for _ in range(10):
                lim.allow(f"heavy-{h}", now=now)
        if tick >= 45 and tick % 5 == 0:
            late_sent += 1
            if lim.allow("small-late", now=now):
                late_ok += 1
    assert late_ok == late_sent, f"Late-arriving quiet tenant starved: {late_ok}/{late_sent}"


def test_concurrent_accounting_integrity() -> None:
    lim = MultiTenantLimiter(global_rps=100, per_tenant_rps=50, burst_capacity=20, tenant_reserve_fraction=0.4)
    barrier = threading.Barrier(10)

    def worker(tid: str) -> None:
        barrier.wait()
        for i in range(40):
            lim.allow(tid, now=i * 0.01)

    threads = [threading.Thread(target=worker, args=(f"t-{i}",)) for i in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    st = lim.stats()
    assert st["allowed"] + st["denied"] == 400
    assert sum(v["allowed"] for v in st["tenants"].values()) == st["allowed"]
    assert sum(v["denied"] for v in st["tenants"].values()) == st["denied"]
