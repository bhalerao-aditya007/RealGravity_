import asyncio
import json
import pytest
import httpx

from deskmates_bridge.gateway.clock import FakeClock
from deskmates_bridge.gateway.lane import Hub, LaneConfig, ProviderLane
from deskmates_bridge.gateway.router import ModelSpec
from deskmates_bridge.gateway.upstream import OpenAICompatUpstream


class SpyClock(FakeClock):
    def __init__(self) -> None:
        super().__init__()
        self.sleep_calls: list[float] = []

    async def sleep(self, dt: float) -> None:
        self.sleep_calls.append(dt)
        await super().sleep(dt)


@pytest.mark.asyncio
async def test_upstream_reuses_persistent_pooled_async_client(monkeypatch):
    created_clients: list[dict] = []

    class FakeResponse:
        status_code = 200
        headers = {}
        text = ""

        def json(self):
            return {
                "choices": [{"message": {"content": "ok"}}],
                "usage": {"prompt_tokens": 3, "completion_tokens": 1},
            }

    class FakeAsyncClient:
        def __init__(self, **kwargs):
            created_clients.append(kwargs)
            self.is_closed = False

        async def post(self, url, headers=None, json=None):
            return FakeResponse()

        async def aclose(self):
            self.is_closed = True

    monkeypatch.setattr(httpx, "AsyncClient", FakeAsyncClient)
    monkeypatch.setenv("GROQ_API_KEY", "test-key")

    up = OpenAICompatUpstream({"groq": "https://api.groq.com/openai/v1"})
    spec = ModelSpec("groq/openai/gpt-oss-20b", "groq", 8000, upstream_id="openai/gpt-oss-20b")

    r1 = await up.send(spec, {"messages": [{"role": "user", "content": "hi"}]})
    r2 = await up.send(spec, {"messages": [{"role": "user", "content": "hi2"}]})
    assert r1.content == "ok" and r2.content == "ok"
    # Persistent client pooled per trust_env setting instead of 1 client per call
    assert len(created_clients) == 1
    limits = created_clients[0].get("limits")
    assert limits is not None and limits.max_keepalive_connections >= 32
    timeout = created_clients[0].get("timeout")
    assert isinstance(timeout, httpx.Timeout) and (timeout.read or 0) >= 60.0
    await up.aclose()


@pytest.mark.asyncio
async def test_upstream_sse_streaming_assembles_tokens_and_usage(monkeypatch):
    sse_lines = [
        'data: {"choices":[{"delta":{"content":"Hel"}}]}',
        'data: {"choices":[{"delta":{"content":"lo "}}]}',
        'data: {"choices":[{"delta":{"content":"world"}}],"usage":{"prompt_tokens":12,"completion_tokens":3}}',
        "data: [DONE]",
    ]

    class FakeStreamResponse:
        status_code = 200
        headers = {}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def aread(self):
            return b""

        async def aiter_lines(self):
            for ln in sse_lines:
                yield ln

    class FakeAsyncClient:
        def __init__(self, **kwargs):
            self.is_closed = False

        def stream(self, method, url, headers=None, json=None):
            assert json.get("stream") is True
            return FakeStreamResponse()

        async def aclose(self):
            self.is_closed = True

    monkeypatch.setattr(httpx, "AsyncClient", FakeAsyncClient)
    monkeypatch.setenv("GROQ_API_KEY", "test-key")

    tokens_seen: list[str] = []
    up = OpenAICompatUpstream({"groq": "https://api.groq.com/openai/v1"})
    spec = ModelSpec("groq/openai/gpt-oss-20b", "groq", 8000, upstream_id="openai/gpt-oss-20b")

    resp = await up.send(
        spec,
        {
            "messages": [{"role": "user", "content": "stream"}],
            "stream": True,
            "on_token": tokens_seen.append,
        },
    )
    assert resp.content == "Hello world"
    assert resp.tokens_in == 12
    assert resp.tokens_out == 3
    assert tokens_seen == ["Hel", "lo ", "world"]
    await up.aclose()


@pytest.mark.asyncio
async def test_provider_lane_exact_wakeup_avoids_20hz_polling_and_smooth_aimd():
    clock = SpyClock()
    hub = Hub(clock, max_concurrency=4)
    lane = ProviderLane(LaneConfig("l", rpm=60, concurrency=4, safety=1.0), clock, hub, poll_s=0.05)

    # First acquires immediately (tokens=1 -> 0); second must wait ~1.0s
    l1 = await lane.acquire(1, 10, 60.0)
    l1.release()

    t2 = asyncio.create_task(lane.acquire(1, 10, 60.0))
    await clock.advance(1.2, step=0.05)
    l2 = await t2
    l2.release()

    # Exact wakeup should sleep once (~1.0s) rather than 20x 0.05s polling ticks
    non_zero_sleeps = [dt for dt in clock.sleep_calls if dt > 0]
    assert len(non_zero_sleeps) <= 2, f"Expected exact wakeup sleep, got {non_zero_sleeps}"
    assert any(dt >= 0.9 for dt in non_zero_sleeps)

    # Smoother AIMD recovery: 1 rate limit cuts scale to 0.5, <= 10 successes restore >= 1.0
    lane.on_rate_limited(1.0)
    assert lane.scale == pytest.approx(0.5)
    for _ in range(8):
        lane.on_success()
    assert lane.scale >= 0.95
