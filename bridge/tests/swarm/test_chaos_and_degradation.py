import asyncio
import pytest
from deskmates_bridge.gateway.breaker import CircuitBreaker
from deskmates_bridge.gateway.clock import FakeClock, RealClock
from deskmates_bridge.gateway.lane import LaneConfig
from deskmates_bridge.gateway.router import Gateway, ModelRouter, ModelSpec, UpstreamError
from deskmates_bridge.swarm.rounds.wave_dispatcher import WaveDispatcher
from deskmates_bridge.swarm.scheduler.planner_capacity import CapacityBucket, CapacityMap
from tests.gateway.fakes import FakeUpstream


@pytest.mark.asyncio
async def test_oversize_request_reroutes_across_tpm_lanes_c6():
    clock = RealClock()
    models = [
        ModelSpec("groq/small-tpm", "groq", 128_000),
        ModelSpec("openrouter/big-tpm", "openrouter", 128_000),
    ]
    router = ModelRouter(models, {"coder": ["groq/small-tpm", "openrouter/big-tpm"]})
    lanes = {
        "groq": LaneConfig("groq", rpm=30, tpm=5000, concurrency=2),
        "openrouter": LaneConfig("openrouter", rpm=30, tpm=100_000, concurrency=2),
    }
    up = FakeUpstream(clock, rpm={"groq": 30, "openrouter": 30}, latency=0.001)
    gw = Gateway(router, lanes, up, clock, poll_s=0.005)

    # 8000-token request exceeds groq's 5000 TPM lane -> must reroute to openrouter cleanly (C6 fix)
    big_msg = "x " * 14000
    resp = await gw.call("coder", {"messages": [{"role": "user", "content": big_msg}], "max_tokens": 1024})
    assert resp.content
    called_models = [m for _, m in up.calls]
    assert "openrouter/big-tpm" in called_models
    assert "groq/small-tpm" not in called_models


@pytest.mark.asyncio
async def test_circuit_breaker_probe_resets_on_cancel_and_timeout():
    clock = FakeClock(start_monotonic=0.0)
    br = CircuitBreaker(clock, failures=2, cooldown_s=10.0, probe_timeout_s=5.0)
    br.record_failure()
    br.record_failure()
    assert br.state == "open"

    await clock.advance(11.0)
    assert br.state == "half_open"
    assert br.allow() is True
    assert br.allow() is False  # single probe in flight

    # Cancel probe -> resets cleanly
    br.cancel_probe()
    assert br.allow() is True

    # Timeout stale probe -> resets cleanly
    await clock.advance(6.0)
    assert br.allow() is True


@pytest.mark.asyncio
async def test_wave_dispatcher_pacing_and_completion():
    cmap = CapacityMap()
    cmap.add_bucket(CapacityBucket("groq", "m1", "g1", rpm=60, tpm=20000))
    dispatcher = WaveDispatcher(cmap, slow_start_fraction=0.5, jitter=0.0)

    dispatched = []

    async def sample_call(idx):
        dispatched.append(idx)
        return idx

    call_factories = [lambda i=i: sample_call(i) for i in range(5)]
    results = await dispatcher.dispatch_waves(call_factories)

    assert len(results) == 5
    assert set(results) == {0, 1, 2, 3, 4}
