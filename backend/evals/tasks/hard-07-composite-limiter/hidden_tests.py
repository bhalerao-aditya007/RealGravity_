# RG_CANARY_HARD07_9a4b2e7c1f806d35
from __future__ import annotations

import math
import random
import threading
from typing import List

import pytest

from limiter import CompositeLimiter


class FakeClock:
    def __init__(self, start: float = 0.0) -> None:
        self.t = float(start)

    def __call__(self) -> float:
        return self.t

    def advance(self, dt: float) -> None:
        self.t += dt

    def set(self, val: float) -> None:
        self.t = val


class BruteForceOracle:
    """Reference brute-force simulator (stores full event list, filters on every step)."""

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
        start_time: float = 0.0,
    ) -> None:
        self.cap = float(bucket_capacity)
        self.rate = float(refill_rate)
        self.wlimit = int(window_limit)
        self.ws = float(window_s)
        self.scale = float(initial_scale)
        self.min_scale = float(min_scale)
        self.max_scale = float(max_scale)
        self.inc = float(aimd_increase)
        self.dec = float(aimd_decrease)
        self.last_t = float(start_time)
        self.tokens = self.cap
        self.events: List[float] = []

    def _sync(self, raw_now: float) -> float:
        now = max(self.last_t, float(raw_now))
        dt = now - self.last_t
        self.last_t = now
        self.tokens = min(self.cap, self.tokens + dt * (self.rate * self.scale))
        self.events = [ts for ts in self.events if ts > now - self.ws]
        return now

    def _eff_limit(self) -> int:
        return max(1, math.floor(self.wlimit * self.scale))

    def allow(self, raw_now: float, cost: float = 1.0) -> bool:
        now = self._sync(raw_now)
        if self.tokens >= cost and len(self.events) < self._eff_limit():
            self.tokens -= cost
            self.events.append(now)
            return True
        return False

    def record_success(self, raw_now: float) -> float:
        self._sync(raw_now)
        self.scale = min(self.max_scale, self.scale + self.inc)
        return self.scale

    def record_congestion(self, raw_now: float) -> float:
        self._sync(raw_now)
        self.scale = max(self.min_scale, self.scale * self.dec)
        return self.scale

    def snapshot(self, raw_now: float) -> dict:
        self._sync(raw_now)
        return {
            "tokens": self.tokens,
            "window_count": len(self.events),
            "effective_limit": self._eff_limit(),
            "effective_rate": self.rate * self.scale,
            "scale": self.scale,
        }


def test_validation_errors():
    clk = FakeClock()
    with pytest.raises(ValueError):
        CompositeLimiter(0, 1.0, 5, 10.0, clock=clk)
    with pytest.raises(ValueError):
        CompositeLimiter(5, -1.0, 5, 10.0, clock=clk)
    with pytest.raises(ValueError):
        CompositeLimiter(5, 1.0, 0, 10.0, clock=clk)
    with pytest.raises(ValueError):
        CompositeLimiter(5, 1.0, True, 10.0, clock=clk)
    with pytest.raises(ValueError):
        CompositeLimiter(5, 1.0, 5, 0.0, clock=clk)
    with pytest.raises(ValueError):
        CompositeLimiter(5, 1.0, 5, 10.0, min_scale=2.0, max_scale=1.0, clock=clk)
    with pytest.raises(ValueError):
        CompositeLimiter(5, 1.0, 5, 10.0, initial_scale=3.0, max_scale=2.0, clock=clk)
    with pytest.raises(ValueError):
        CompositeLimiter(5, 1.0, 5, 10.0, aimd_increase=0.0, clock=clk)
    with pytest.raises(ValueError):
        CompositeLimiter(5, 1.0, 5, 10.0, aimd_decrease=1.0, clock=clk)
    with pytest.raises(ValueError):
        CompositeLimiter(5, 1.0, 5, 10.0, aimd_decrease=0.0, clock=clk)
    with pytest.raises(ValueError):
        CompositeLimiter(float("inf"), 1.0, 5, 10.0, clock=clk)

    lim = CompositeLimiter(5, 1.0, 5, 10.0, clock=clk)
    for bad_cost in (0.0, -1.0, float("nan"), float("inf")):
        with pytest.raises(ValueError):
            lim.allow(bad_cost)


def test_atomic_rejection_no_partial_consumption():
    clk = FakeClock(0.0)
    # Tight bucket, wide window
    lim = CompositeLimiter(2.0, 1.0, 10, 10.0, clock=clk)
    assert lim.allow(1.5) is True
    assert lim.allow(1.0) is False  # only 0.5 tokens left
    snap = lim.snapshot()
    assert snap["tokens"] == pytest.approx(0.5)
    assert snap["window_count"] == 1  # rejected call must NOT add window event

    # Wide bucket, tight window
    lim2 = CompositeLimiter(10.0, 1.0, 2, 10.0, clock=clk)
    assert lim2.allow(1.0) is True
    assert lim2.allow(1.0) is True
    assert lim2.allow(1.0) is False  # window full (2/2)
    snap2 = lim2.snapshot()
    assert snap2["tokens"] == pytest.approx(8.0)  # rejected call must NOT consume token
    assert snap2["window_count"] == 2

    # Window boundary exact half-open (now - window_s, now]
    clk.set(9.999)
    assert lim2.allow(1.0) is False
    clk.set(10.0)
    assert lim2.allow(1.0) is True  # events at 0.0 expired at t=10.0


def test_aimd_refill_uses_previous_scale_and_never_deadlocks():
    clk = FakeClock(0.0)
    lim = CompositeLimiter(
        bucket_capacity=10.0,
        refill_rate=2.0,
        window_limit=2,
        window_s=10.0,
        initial_scale=1.0,
        min_scale=0.25,
        max_scale=2.0,
        aimd_increase=0.5,
        aimd_decrease=0.5,
        clock=clk,
    )
    # Drain bucket
    assert lim.allow(10.0) is True
    assert lim.snapshot()["tokens"] == 0.0

    # Advance 2s at scale=1.0 -> should refill 4.0 tokens BEFORE congestion halves scale
    clk.advance(2.0)
    new_scale = lim.record_congestion()
    assert new_scale == pytest.approx(0.5)
    assert lim.snapshot()["tokens"] == pytest.approx(4.0)

    # Another 2s at scale=0.5 -> refills 2.0 tokens (not 4.0!)
    clk.advance(2.0)
    assert lim.record_congestion() == pytest.approx(0.25)
    assert lim.snapshot()["tokens"] == pytest.approx(6.0)
    # Effective limit = max(1, floor(2 * 0.25)) = 1 (never 0!)
    assert lim.snapshot()["effective_limit"] == 1

    # Clamping at min_scale
    assert lim.record_congestion() == pytest.approx(0.25)
    # Additive increase up to max_scale
    for _ in range(10):
        lim.record_success()
    assert lim.snapshot()["scale"] == pytest.approx(2.0)


def test_backward_clock_jitter_is_clamped():
    clk = FakeClock(10.0)
    lim = CompositeLimiter(5.0, 2.0, 3, 5.0, clock=clk)
    assert lim.allow(4.0) is True
    clk.set(5.0)  # jump backwards
    snap = lim.snapshot()
    assert snap["tokens"] == pytest.approx(1.0)
    assert snap["window_count"] == 1
    clk.set(10.0)  # returning to 10.0 must NOT double refill
    snap2 = lim.snapshot()
    assert snap2["tokens"] == pytest.approx(1.0)
    clk.set(11.0)
    snap3 = lim.snapshot()
    assert snap3["tokens"] == pytest.approx(3.0)


def test_property_against_brute_force_oracle_550_schedules():
    rng = random.Random(20250701)
    # Use binary-exact values so float arithmetic agrees identically with the oracle
    for sched_idx in range(550):
        cap = rng.choice([2.0, 4.0, 6.0, 8.0, 12.0])
        rate = rng.choice([0.5, 1.0, 2.0, 4.0])
        wlim = rng.choice([1, 2, 3, 5, 8])
        ws = rng.choice([1.0, 2.0, 4.0, 8.0])
        min_s = rng.choice([0.25, 0.5])
        max_s = rng.choice([1.5, 2.0, 4.0])
        init_s = rng.choice([min_s, 1.0, max_s])
        inc = rng.choice([0.125, 0.25, 0.5])
        dec = rng.choice([0.5, 0.75])
        start_t = rng.choice([0.0, 100.0])

        clk = FakeClock(start_t)
        lim = CompositeLimiter(
            bucket_capacity=cap,
            refill_rate=rate,
            window_limit=wlim,
            window_s=ws,
            initial_scale=init_s,
            min_scale=min_s,
            max_scale=max_s,
            aimd_increase=inc,
            aimd_decrease=dec,
            clock=clk,
        )
        oracle = BruteForceOracle(
            bucket_capacity=cap,
            refill_rate=rate,
            window_limit=wlim,
            window_s=ws,
            initial_scale=init_s,
            min_scale=min_s,
            max_scale=max_s,
            aimd_increase=inc,
            aimd_decrease=dec,
            start_time=start_t,
        )

        steps = rng.randint(25, 55)
        for step in range(steps):
            op = rng.choices(
                ["allow", "advance", "backward", "success", "congestion", "snapshot"],
                weights=[45, 25, 5, 10, 10, 5],
            )[0]
            if op == "advance":
                clk.advance(rng.choice([0.0, 0.25, 0.5, 1.0, 2.0, 4.0]))
            elif op == "backward":
                clk.advance(-rng.choice([0.25, 0.5, 1.0]))
            elif op == "allow":
                cost = rng.choice([0.5, 1.0, 1.5, 2.0, 3.0, cap + 1.0])
                got = lim.allow(cost)
                exp = oracle.allow(clk.t, cost)
                assert got is exp, f"sched={sched_idx} step={step}: allow({cost}) got={got} exp={exp}"
            elif op == "success":
                got = lim.record_success()
                exp = oracle.record_success(clk.t)
                assert got == exp, f"sched={sched_idx} step={step}: success got={got} exp={exp}"
            elif op == "congestion":
                got = lim.record_congestion()
                exp = oracle.record_congestion(clk.t)
                assert got == exp, f"sched={sched_idx} step={step}: congestion got={got} exp={exp}"
            elif op == "snapshot":
                got = lim.snapshot()
                exp = oracle.snapshot(clk.t)
                assert got == exp, f"sched={sched_idx} step={step}: snapshot got={got} exp={exp}"


def test_multithreaded_no_over_admission():
    clk = FakeClock(42.0)
    lim = CompositeLimiter(
        bucket_capacity=50.0,
        refill_rate=100.0,
        window_limit=30,
        window_s=60.0,
        clock=clk,
    )
    num_threads = 16
    per_thread = 100
    barrier = threading.Barrier(num_threads)
    results = [0] * num_threads

    def worker(idx: int) -> None:
        barrier.wait()
        admitted = 0
        for _ in range(per_thread):
            if lim.allow(1.0):
                admitted += 1
        results[idx] = admitted

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(num_threads)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()

    # Window limit is 30 (< bucket capacity 50), clock fixed -> EXACTLY 30 admitted
    assert sum(results) == 30
    snap = lim.snapshot()
    assert snap["window_count"] == 30
    assert snap["tokens"] == pytest.approx(20.0)
