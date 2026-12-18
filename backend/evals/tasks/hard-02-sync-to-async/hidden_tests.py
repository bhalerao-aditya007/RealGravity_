# RG_CANARY_HARD02_3e7b19d4a6c28f05
"""Hidden functional, concurrency, and loop-lag monitor tests for hard-02-sync-to-async."""
from __future__ import annotations

import asyncio
import inspect
import io
import json
import time
from typing import Tuple

import pytest

import cli
import utils
from api import ServiceAPI
from cache import AsyncTTLCache
from jobs import JobRunner
from repo import ItemRepo
from service import ItemService


async def _run_with_lag_monitor(coro, interval: float = 0.01) -> Tuple[object, float, int]:
    """Run coroutine alongside a loop-lag monitor that detects blocking calls."""
    stop = asyncio.Event()
    max_lag = 0.0
    ticks = 0
    loop = asyncio.get_running_loop()

    async def _monitor() -> None:
        nonlocal max_lag, ticks
        while not stop.is_set():
            t0 = loop.time()
            await asyncio.sleep(interval)
            lag = (loop.time() - t0) - interval
            if lag > max_lag:
                max_lag = lag
            ticks += 1

    mon_task = asyncio.create_task(_monitor())
    try:
        result = await coro
    finally:
        stop.set()
        await mon_task
    return result, max_lag, ticks


def test_async_surface_exists() -> None:
    assert inspect.iscoroutinefunction(utils.async_sleep)
    assert inspect.iscoroutinefunction(utils.run_blocking)
    assert inspect.iscoroutinefunction(utils.compute_digest)
    for name in ("aget", "aput", "adelete", "alist", "afetch_many"):
        assert inspect.iscoroutinefunction(getattr(ItemRepo, name)), name
    for name in ("aget", "aset", "adelete", "aclear", "aget_or_load"):
        assert inspect.iscoroutinefunction(getattr(AsyncTTLCache, name)), name
    for name in ("aget_item", "aput_item", "adelete_item", "abatch_get", "asearch"):
        assert inspect.iscoroutinefunction(getattr(ItemService, name)), name
    for name in ("ahandle", "ahandle_many"):
        assert inspect.iscoroutinefunction(getattr(ServiceAPI, name)), name
    for name in ("arun_all", "awarm_cache"):
        assert inspect.iscoroutinefunction(getattr(JobRunner, name)), name
    assert inspect.iscoroutinefunction(cli.amain)


def test_loop_lag_monitor_catches_no_blocking_calls() -> None:
    async def _scenario() -> None:
        repo = ItemRepo(latency=0.10)
        cache = AsyncTTLCache(ttl_s=30.0)
        svc = ItemService(repo=repo, cache=cache, max_concurrency=6)
        api = ServiceAPI(svc)
        runner = JobRunner(svc, concurrency=4)

        await utils.compute_digest({"x": list(range(50))}, delay=0.10)
        await svc.aput_item("a", {"v": 1})
        await svc.aput_item("b", {"v": 2})
        await cache.aclear()
        got = await svc.abatch_get(["a", "b"])
        assert got["a"]["value"]["data"] == {"v": 1}
        res = await api.ahandle_many([
            {"action": "get", "key": "a"},
            {"action": "search", "prefix": ""},
        ])
        assert res[0]["ok"] is True and res[1]["data"] == ["a", "b"]
        await cache.aclear()
        warm = await runner.awarm_cache(["a", "b", "missing"])
        assert warm == {"a": True, "b": True, "missing": False}

    _, max_lag, ticks = asyncio.run(_run_with_lag_monitor(_scenario(), interval=0.01))
    assert ticks >= 5, f"Loop-lag monitor barely ran ({ticks} ticks), event loop was likely blocked"
    assert max_lag < 0.065, f"Blocking call detected on event loop: max_lag={max_lag:.3f}s"


def test_concurrent_repo_and_service_overlap() -> None:
    async def _scenario() -> None:
        repo = ItemRepo(latency=0.08)
        svc = ItemService(repo=repo, cache=AsyncTTLCache(), max_concurrency=10)
        keys = [f"k{i}" for i in range(8)]
        await asyncio.gather(*(repo.aput(k, i) for i, k in enumerate(keys)))

        t0 = time.monotonic()
        res = await svc.abatch_get(keys)
        elapsed = time.monotonic() - t0
        assert all(res[k] is not None for k in keys)
        # Sequential would be >= 0.64s; concurrent should be ~0.08-0.25s.
        assert elapsed < 0.35, f"abatch_get did not run concurrently (elapsed={elapsed:.3f}s)"

    asyncio.run(_scenario())


def test_cache_single_flight_and_error_isolation() -> None:
    async def _scenario() -> None:
        cache = AsyncTTLCache(ttl_s=30.0, max_size=4)
        calls = 0

        async def _loader():
            nonlocal calls
            calls += 1
            await asyncio.sleep(0.05)
            return "loaded-value"

        results = await asyncio.gather(*(cache.aget_or_load("hot", _loader) for _ in range(10)))
        assert results == ["loaded-value"] * 10
        assert calls == 1, f"Expected single-flight loader call count=1, got {calls}"

        # Loader failure must propagate without poisoning cache.
        fail_calls = 0

        async def _failing():
            nonlocal fail_calls
            fail_calls += 1
            await asyncio.sleep(0.01)
            raise ValueError("boom")

        with pytest.raises(ValueError, match="boom"):
            await cache.aget_or_load("bad", _failing)
        hit, _ = await cache.aget("bad")
        assert hit is False

        # Subsequent retry must invoke loader again.
        async def _recover():
            return "ok"

        assert await cache.aget_or_load("bad", _recover) == "ok"
        assert fail_calls == 1

    asyncio.run(_scenario())


def test_cache_ttl_and_eviction() -> None:
    cache = AsyncTTLCache(ttl_s=0.08, max_size=2)
    cache.set("a", 1)
    cache.set("b", 2)
    cache.set("c", 3)
    assert cache.size == 2
    assert cache.get("a") == (False, None)
    assert cache.get("b") == (True, 2)
    time.sleep(0.11)
    assert cache.get("b") == (False, None)


def test_job_runner_bounded_concurrency_and_errors() -> None:
    async def _scenario() -> None:
        svc = ItemService(repo=ItemRepo(latency=0.01), cache=AsyncTTLCache())
        runner = JobRunner(svc, concurrency=2)
        in_flight = 0
        peak = 0

        def _make_job(idx: int):
            async def _job():
                nonlocal in_flight, peak
                in_flight += 1
                peak = max(peak, in_flight)
                await asyncio.sleep(0.04)
                in_flight -= 1
                if idx == 3:
                    raise RuntimeError("job-3-failed")
                return idx * 10

            return _job

        out = await runner.arun_all([(f"j{i}", _make_job(i)) for i in range(6)])
        assert peak <= 2, f"Concurrency limit violated: peak={peak}"
        assert out["j0"] == {"ok": True, "result": 0}
        assert out["j5"] == {"ok": True, "result": 50}
        assert out["j3"]["ok"] is False and "job-3-failed" in out["j3"]["error"]

    asyncio.run(_scenario())


def test_sync_wrappers_work_outside_and_inside_running_loop() -> None:
    repo = ItemRepo(latency=0.01)
    cache = AsyncTTLCache(ttl_s=30.0)
    svc = ItemService(repo=repo, cache=cache)
    api = ServiceAPI(svc)
    runner = JobRunner(svc, concurrency=2)

    # Outside running loop
    svc.put_item("k1", "v1")
    assert svc.get_item("k1")["value"]["data"] == "v1"
    assert api.handle({"action": "health"}) == {"ok": True, "data": {"status": "ok"}}

    # Inside running event loop — must NOT raise RuntimeError!
    async def _inside_loop() -> None:
        svc.put_item("k2", "v2")
        assert svc.get_item("k2")["value"]["data"] == "v2"
        assert svc.batch_get(["k1", "k2"])["k1"] is not None
        assert svc.search("k") == ["k1", "k2"]
        assert api.handle({"action": "get", "key": "k2"})["ok"] is True
        assert len(api.handle_many([{"action": "health"}, {"action": "search"}])) == 2
        assert runner.warm_cache(["k1", "missing"]) == {"k1": True, "missing": False}

        async def _boom():
            raise KeyError("nope")

        with pytest.raises(KeyError, match="nope"):
            utils.run_sync(_boom())

        buf = io.StringIO()
        rc = cli.main(["batch", "k1,k2"], service=svc, out=buf)
        assert rc == 0
        payload = json.loads(buf.getvalue())
        assert payload["ok"] is True and set(payload["data"].keys()) == {"k1", "k2"}

        assert svc.delete_item("k1") is True

    asyncio.run(_inside_loop())


def test_cross_loop_safety() -> None:
    svc = ItemService(repo=ItemRepo(latency=0.01), cache=AsyncTTLCache(ttl_s=30.0))

    async def _loop1() -> None:
        await svc.aput_item("x", 123)
        assert (await svc.aget_item("x"))["value"]["data"] == 123

    async def _loop2() -> None:
        await svc.cache.aclear()
        assert (await svc.aget_item("x"))["value"]["data"] == 123

    asyncio.run(_loop1())
    asyncio.run(_loop2())


def test_cli_amain_commands() -> None:
    async def _scenario() -> None:
        svc = ItemService(repo=ItemRepo(latency=0.005), cache=AsyncTTLCache())
        buf = io.StringIO()
        assert await cli.amain(["put", "alpha", "hello"], service=svc, out=buf) == 0
        buf.truncate(0)
        buf.seek(0)
        assert await cli.amain(["get", "alpha"], service=svc, out=buf) == 0
        assert json.loads(buf.getvalue())["data"]["value"]["data"] == "hello"
        buf.truncate(0)
        buf.seek(0)
        assert await cli.amain(["warm", "alpha,missing"], service=svc, out=buf) == 0
        assert json.loads(buf.getvalue())["data"] == {"alpha": True, "missing": False}
        buf.truncate(0)
        buf.seek(0)
        assert await cli.amain(["bogus"], service=svc, out=buf) == 1

    asyncio.run(_scenario())
