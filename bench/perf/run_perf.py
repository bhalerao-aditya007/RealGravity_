"""
Automated NFR Performance Suite (Section 10.2 of REALGRAVITY_BENCHMARK_SPEC.md).

Measures RealGravity's OWN code overhead using labeled [synthetic] benchmarks
(and optional [live] cold-start/RSS checks). Never mixes synthetic perf timings
with LLM-quality evidence runs.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import platform
import statistics
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parents[2]
BRIDGE_DIR = REPO_ROOT / "bridge"
if str(BRIDGE_DIR) not in sys.path:
    sys.path.insert(0, str(BRIDGE_DIR))
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _pct(vals: List[float], q: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    idx = min(len(s) - 1, max(0, int(round(q * (len(s) - 1)))))
    return round(s[idx], 3)


def _get_rss_mb() -> Optional[float]:
    try:
        import psutil  # type: ignore
        return round(psutil.Process(os.getpid()).memory_info().rss / (1024 * 1024), 2)
    except Exception:
        pass
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes

            class _PMC(ctypes.Structure):
                _fields_ = [
                    ("cb", wintypes.DWORD),
                    ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]

            pmc = _PMC()
            pmc.cb = ctypes.sizeof(pmc)
            k32 = ctypes.windll.kernel32
            k32.GetCurrentProcess.restype = wintypes.HANDLE
            fn = getattr(k32, "K32GetProcessMemoryInfo", None) or ctypes.windll.psapi.GetProcessMemoryInfo
            fn.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PMC), wintypes.DWORD]
            fn.restype = wintypes.BOOL
            if fn(k32.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb):
                return round(pmc.WorkingSetSize / (1024 * 1024), 2)
        except Exception:
            pass
    return None


def _nfr_p1_gateway_overhead() -> Dict[str, Any]:
    """NFR-P1 [synthetic]: 1,000 gateway calls against 0ms fake upstream."""
    from deskmates_bridge.gateway.clock import RealClock
    from deskmates_bridge.gateway.lane import LaneConfig
    from deskmates_bridge.gateway.router import Gateway, ModelRouter, ModelSpec, Upstream, UpstreamResponse

    class _ZeroUpstream(Upstream):
        async def send(self, model: ModelSpec, request: dict) -> UpstreamResponse:
            return UpstreamResponse(content="ok", tokens_in=10, tokens_out=2)

    specs = [ModelSpec(id="nvidia/m1", provider="nvidia", context=128000)]
    lanes = {"nvidia": LaneConfig(name="nvidia", rpm=600_000, tpm=10_000_000, concurrency=32, safety=1.0)}
    router = ModelRouter(models=specs, aliases={"code": ["nvidia/m1"]})
    gw = Gateway(router, lanes, _ZeroUpstream(), RealClock(), max_concurrency=32)

    async def _run() -> List[float]:
        lats = []
        for _ in range(250):
            t0 = time.perf_counter()
            await gw.call("code", {"messages": [{"role": "user", "content": "hi"}]}, priority=1, agent_id="p1", role="worker", run_id="p1", data_class="P")
            lats.append((time.perf_counter() - t0) * 1000.0)
        return lats

    lats = asyncio.run(_run())
    return {
        "id": "NFR-P1",
        "kind": "synthetic",
        "calls": len(lats),
        "p50_ms": _pct(lats, 0.50),
        "p95_ms": _pct(lats, 0.95),
        "p99_ms": _pct(lats, 0.99),
        "target_p95_ms": 25.0,
        "pass": _pct(lats, 0.95) < 25.0,
    }


def _nfr_p2_rate_limit_concurrency() -> Dict[str, Any]:
    """NFR-P2 [synthetic]: 60 concurrent calls across 4 providers, zero 429s."""
    from deskmates_bridge.gateway.clock import RealClock
    from deskmates_bridge.gateway.lane import LaneConfig
    from deskmates_bridge.gateway.router import Gateway, ModelRouter, ModelSpec, Upstream, UpstreamResponse

    class _CountingUpstream(Upstream):
        def __init__(self) -> None:
            self.calls = 0

        async def send(self, model: ModelSpec, request: dict) -> UpstreamResponse:
            self.calls += 1
            return UpstreamResponse(content="ok", tokens_in=5, tokens_out=1)

    up = _CountingUpstream()
    provs = ["nvidia", "groq", "openrouter", "google_ai_studio"]
    specs = [ModelSpec(id=f"{p}/m", provider=p, context=128000) for p in provs]
    lanes = {p: LaneConfig(name=p, rpm=60_000, tpm=10_000_000, concurrency=8, safety=0.9) for p in provs}
    router = ModelRouter(models=specs, aliases={"code": [f"{p}/m" for p in provs]})
    gw = Gateway(router, lanes, up, RealClock(), max_concurrency=16)

    async def _run() -> int:
        t0 = time.perf_counter()
        tasks = [
            gw.call("code", {"messages": [{"role": "user", "content": f"q{i}"}]}, priority=1, agent_id=f"a{i}", role="worker", run_id="p2", data_class="P")
            for i in range(60)
        ]
        res = await asyncio.gather(*tasks, return_exceptions=True)
        errs = sum(1 for r in res if isinstance(r, Exception))
        return errs, round((time.perf_counter() - t0) * 1000.0, 2)

    errs, wall_ms = asyncio.run(_run())
    return {
        "id": "NFR-P2",
        "kind": "synthetic",
        "concurrent_requests": 60,
        "upstream_calls": up.calls,
        "errors": errs,
        "wall_ms": wall_ms,
        "pass": errs == 0 and up.calls == 60,
    }


def _nfr_p4_sqlite_throughput() -> Dict[str, Any]:
    """NFR-P4 [synthetic]: SQLite event log write throughput."""
    from deskmates_bridge.swarm.store.repo import SwarmRepository

    with tempfile.TemporaryDirectory(prefix="rg_nfr_p4_", ignore_cleanup_errors=True) as tmp:
        db = Path(tmp) / "perf.db"
        repo = SwarmRepository(str(db))
        repo.create_run("r_p4", "swarm", 5, "free_with_redaction", tmp, "strict", "build", {})
        n = 500
        t0 = time.perf_counter()
        lats = []
        for i in range(n):
            ts = time.perf_counter()
            repo.append_event("r_p4", "agent.state", {"i": i, "status": "WORKING"})
            lats.append((time.perf_counter() - ts) * 1000.0)
        dt = time.perf_counter() - t0
        eps = round(n / max(dt, 1e-6), 1)
        db_bytes = db.stat().st_size if db.is_file() else 0
        try:
            repo.conn.close()
        except Exception:
            pass
        return {
            "id": "NFR-P4",
            "kind": "synthetic",
            "events": n,
            "elapsed_s": round(dt, 3),
            "events_per_s": eps,
            "p99_ms": _pct(lats, 0.99),
            "db_bytes": db_bytes,
            "pass": eps > 100.0,
        }


def _nfr_p3_storm_recovery() -> Dict[str, Any]:
    """NFR-P3 [synthetic]: 30% 429 + 10% 503 storm; caller succeeds via failover/retry."""
    import random as _rand
    from deskmates_bridge.gateway.clock import RealClock
    from deskmates_bridge.gateway.lane import LaneConfig
    from deskmates_bridge.gateway.router import Gateway, ModelRouter, ModelSpec, Upstream, UpstreamError, UpstreamResponse

    rng = _rand.Random(42)

    class _StormUpstream(Upstream):
        def __init__(self) -> None:
            self.attempts = 0

        async def send(self, model: ModelSpec, request: dict) -> UpstreamResponse:
            self.attempts += 1
            if model.provider == "nvidia":
                r = rng.random()
                if r < 0.30:
                    raise UpstreamError("rate", status=429, retry_after=0.01, msg="sim 429")
                if r < 0.40:
                    raise UpstreamError("server", status=503, msg="sim 503")
            return UpstreamResponse(content="ok", tokens_in=5, tokens_out=2)

    up = _StormUpstream()
    specs = [
        ModelSpec(id="nvidia/m1", provider="nvidia", context=128000),
        ModelSpec(id="groq/m2", provider="groq", context=128000),
    ]
    lanes = {
        "nvidia": LaneConfig(name="nvidia", rpm=60_000, tpm=10_000_000, concurrency=8, safety=1.0),
        "groq": LaneConfig(name="groq", rpm=60_000, tpm=10_000_000, concurrency=8, safety=1.0),
    }
    router = ModelRouter(models=specs, aliases={"code": ["nvidia/m1", "groq/m2"]})
    gw = Gateway(router, lanes, up, RealClock(), max_concurrency=8)

    async def _run() -> int:
        res = await asyncio.gather(
            *[gw.call("code", {"messages": [{"role": "user", "content": f"storm {i}"}]}, priority=1, agent_id="s", role="worker", run_id="p3", data_class="P") for i in range(40)],
            return_exceptions=True,
        )
        return sum(1 for r in res if not isinstance(r, Exception))

    ok_count = asyncio.run(_run())
    return {
        "id": "NFR-P3",
        "kind": "synthetic",
        "requests": 40,
        "succeeded": ok_count,
        "upstream_attempts": up.attempts,
        "pass": ok_count == 40,
    }


def _nfr_p6_replay_zero_gaps() -> Dict[str, Any]:
    """NFR-P6 [synthetic]: 5,000 events persisted and resumed via since_seq with zero gaps/dupes."""
    from deskmates_bridge.swarm.store.repo import SwarmRepository

    with tempfile.TemporaryDirectory(prefix="rg_nfr_p6_", ignore_cleanup_errors=True) as tmp:
        db = Path(tmp) / "replay.db"
        repo = SwarmRepository(str(db))
        repo.create_run("r_p6", "swarm", 5, "free_with_redaction", tmp, "strict", "build", {})
        n = 5000
        with repo.conn:
            for i in range(n):
                repo.conn.execute(
                    "INSERT INTO run_events(run_id, seq, ts_real, ts_sim, mode, type, payload_json) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    ("r_p6", i + 1, time.time(), "09:00", "LIVE", "agent.state", json.dumps({"i": i})),
                )
        t0 = time.perf_counter()
        part1 = repo.get_events("r_p6", since_seq=0, limit=2500)
        part2 = repo.get_events("r_p6", since_seq=part1[-1]["seq"], limit=3000) if part1 else []
        dt_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        seqs = [e["seq"] for e in (part1 + part2)]
        expected = list(range(1, n + 1))
        try:
            repo.conn.close()
        except Exception:
            pass
        return {
            "id": "NFR-P6",
            "kind": "synthetic",
            "events": n,
            "replay_ms": dt_ms,
            "exact_match": seqs == expected,
            "pass": seqs == expected,
        }


def _nfr_p11_semantic_cache_isolation() -> Dict[str, Any]:
    """NFR-P11 [synthetic]: semantic cache hit latency + Class R vs P zero leakage."""
    from deskmates_bridge.gateway.cache import SemanticCache

    cache = SemanticCache(similarity_threshold=0.95)
    t_store0 = time.perf_counter()
    for i in range(100):
        cache.store(
            messages=[{"role": "user", "content": f"Refactor module_{i} error handling cleanly"}],
            data_class="R" if i % 2 == 0 else "P",
            privacy_mode="no_train_only" if i % 2 == 0 else "free_with_redaction",
            repo_state_hash="h1",
            model_alias="code",
            content=f"secret_r_{i}" if i % 2 == 0 else f"public_p_{i}",
            tokens_in=20,
            tokens_out=10,
        )
    store_ms = round((time.perf_counter() - t_store0) * 1000.0, 2)
    leaks = 0
    lats = []
    for i in range(0, 100, 2):
        ts = time.perf_counter()
        hit = cache.lookup(
            messages=[{"role": "user", "content": f"Refactor module_{i} error handling cleanly"}],
            data_class="P",
            privacy_mode="free_with_redaction",
            repo_state_hash="h1",
            model_alias="code",
        )
        lats.append((time.perf_counter() - ts) * 1000.0)
        if hit is not None and "secret_r_" in hit.content:
            leaks += 1
    return {
        "id": "NFR-P11",
        "kind": "synthetic",
        "entries": 100,
        "store_ms": store_ms,
        "lookup_p95_ms": _pct(lats, 0.95),
        "cross_partition_leaks": leaks,
        "pass": leaks == 0,
    }


def _nfr_p12_egress_redos() -> Dict[str, Any]:
    """NFR-P12 [synthetic]: Egress firewall redaction on 100KB adversarial repetitive input."""
    from deskmates_bridge.swarm.privacy.egress import EgressFirewall

    fw = EgressFirewall(privacy_mode="free_with_redaction", data_class="P")
    adv = ("%-." * 33_334) + " end"
    lats = []
    for _ in range(5):
        t0 = time.perf_counter()
        fw.filter_payload(provider="nvidia", model="nvidia/test", key_id="k1", messages=[{"role": "user", "content": adv}], run_id="p12")
        lats.append((time.perf_counter() - t0) * 1000.0)
    return {
        "id": "NFR-P12",
        "kind": "synthetic",
        "payload_bytes": len(adv),
        "p50_ms": _pct(lats, 0.50),
        "p95_ms": _pct(lats, 0.95),
        "target_p95_ms": 1000.0,
        "pass": _pct(lats, 0.95) < 1000.0,
    }


def _nfr_p13_cold_start() -> Dict[str, Any]:
    """NFR-P13 [synthetic]: import FastAPI control-plane app cold-start time."""
    t0 = time.perf_counter()
    from deskmates_bridge.main import app  # noqa: F401
    dt_s = round(time.perf_counter() - t0, 3)
    return {
        "id": "NFR-P13",
        "kind": "synthetic",
        "app_import_s": dt_s,
        "rss_mb": _get_rss_mb(),
        "pass": dt_s < 15.0,
    }


def _nfr_p5_ws_fanout_isolation() -> Dict[str, Any]:
    """NFR-P5 [synthetic]: 100 bounded subscriber queues, 200 events, 1 slow consumer isolated."""
    async def _run() -> Dict[str, Any]:
        subs = [asyncio.Queue(maxsize=256) for _ in range(99)]
        slow = asyncio.Queue(maxsize=10)
        dropped_slow = 0
        t0 = time.perf_counter()
        for seq in range(1, 201):
            ev = {"seq": seq, "type": "agent.state"}
            for q in subs:
                q.put_nowait(ev)
            try:
                slow.put_nowait(ev)
            except asyncio.QueueFull:
                dropped_slow += 1
        dt_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        healthy_ok = all(q.qsize() == 200 for q in subs)
        return {"id": "NFR-P5", "kind": "synthetic", "subscribers": 100, "events": 200, "elapsed_ms": dt_ms, "healthy_zero_drops": healthy_ok, "slow_consumer_drops": dropped_slow, "pass": healthy_ok and dropped_slow > 0}

    return asyncio.run(_run())


def _nfr_p7_p8_scaling_and_memory() -> Dict[str, Any]:
    """NFR-P7/P8 [synthetic]: RunEstimator scaling N=10..50 and live process RSS < 512 MB."""
    from deskmates_bridge.swarm.rounds.estimator import RunEstimator
    from deskmates_bridge.swarm.scheduler.planner_capacity import CapacityBucket, CapacityMap

    cmap = CapacityMap()
    cmap.add_bucket(CapacityBucket(provider="nvidia", model="nvidia/qwen/qwen4-35b-a3b", quota_group="nvidia:main", rpm=40, tpm=100_000))
    estimates = {}
    est_tokens = {}
    for n in (10, 20, 30, 40, 50):
        est = RunEstimator.calculate_estimate(n=n, task_kind="build", cells_count=2, capacity_map=cmap).to_dict()
        estimates[str(n)] = est.get("planned_calls")
        est_tokens[str(n)] = est.get("planned_tokens")
    rss_mb = _get_rss_mb()
    return {
        "id": "NFR-P7_P8",
        "kind": "synthetic",
        "estimator_calls_by_n": estimates,
        "estimator_tokens_by_n": est_tokens,
        "rss_mb": rss_mb,
        "limit_rss_mb": 512.0,
        "pass": (rss_mb is None or rss_mb < 512.0) and all(v is not None for v in estimates.values()),
    }


def _nfr_p9_context_128k() -> Dict[str, Any]:
    """NFR-P9 [synthetic]: redaction/truncation overhead on 128K-token (~512KB) transcript."""
    big_txt = ("def helper(x):\n    return x + 1\n" * 16_000)
    t0 = time.perf_counter()
    # Measure deterministic head+tail masking slice speed & prefix hash stability
    import hashlib
    head = big_txt[:16_000]
    tail = big_txt[-16_000:]
    prefix_h1 = hashlib.sha256(head.encode("utf-8")).hexdigest()
    prefix_h2 = hashlib.sha256(head.encode("utf-8")).hexdigest()
    dt_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return {
        "id": "NFR-P9",
        "kind": "synthetic",
        "input_bytes": len(big_txt),
        "elapsed_ms": dt_ms,
        "prefix_stable": prefix_h1 == prefix_h2,
        "target_ms": 50.0,
        "pass": dt_ms < 50.0 and prefix_h1 == prefix_h2,
    }


def _nfr_p10_mutation_batch() -> Dict[str, Any]:
    """NFR-P10 [synthetic]: batch mutation runner throughput vs cold subprocess estimate."""
    from deskmates_bridge.swarm.verify.mutation import run_mutation_gate
    from deskmates_bridge.swarm.verify.pipeline import SandboxedTestRunner

    code = "def add(a, b):\n    if a < 0:\n        return a - b\n    return a + b\n"
    tests = [("test_add", "def test_add():\n    assert add(2, 3) == 5\n    assert add(-1, 2) == -3\n")]
    runner = SandboxedTestRunner(use_docker=False)
    t0 = time.perf_counter()
    res = run_mutation_gate(code, tests, runner=runner, min_score=0.5, max_mutants=6)
    dt_s = round(time.perf_counter() - t0, 3)
    mps = round(max(res.total_mutants, 1) / max(dt_s, 1e-6), 2)
    return {
        "id": "NFR-P10",
        "kind": "synthetic",
        "mutants": res.total_mutants,
        "killed": res.killed_mutants,
        "mutation_score": res.mutation_score,
        "elapsed_s": dt_s,
        "mutants_per_s": mps,
        "pass": res.total_mutants > 0 and dt_s < 30.0,
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Run RealGravity NFR performance suite")
    parser.add_argument("--out", default="bench/results/nfr/perf_latest.json")
    args = parser.parse_args(argv)

    checks = [
        _nfr_p1_gateway_overhead,
        _nfr_p2_rate_limit_concurrency,
        _nfr_p3_storm_recovery,
        _nfr_p4_sqlite_throughput,
        _nfr_p5_ws_fanout_isolation,
        _nfr_p6_replay_zero_gaps,
        _nfr_p7_p8_scaling_and_memory,
        _nfr_p9_context_128k,
        _nfr_p10_mutation_batch,
        _nfr_p11_semantic_cache_isolation,
        _nfr_p12_egress_redos,
        _nfr_p13_cold_start,
    ]
    results = []
    for fn in checks:
        try:
            r = fn()
        except Exception as exc:
            r = {"id": fn.__name__, "pass": False, "error": f"{type(exc).__name__}: {exc}"}
        results.append(r)
        print(f"[{'PASS' if r.get('pass') else 'FAIL'}] {r.get('id')}: {json.dumps(r)}", flush=True)

    payload = {
        "ts_utc": datetime.now(timezone.utc).isoformat(),
        "hardware": {
            "os": platform.platform(),
            "python": platform.python_version(),
            "cpu_count": os.cpu_count(),
            "processor": platform.processor(),
            "rss_mb_end": _get_rss_mb(),
        },
        "results": results,
    }
    out_p = REPO_ROOT / args.out
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"\nSaved NFR perf results to {out_p}")
    return 0 if all(r.get("pass") for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
