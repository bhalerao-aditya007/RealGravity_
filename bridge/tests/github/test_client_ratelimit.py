"""GitHubClient rate-limit, ETag, spacing & auth-refresh tests (MC-3 §11)."""
from __future__ import annotations

import asyncio
import random

import httpx
import pytest

from deskmates_bridge.gateway.clock import FakeClock
from deskmates_bridge.integrations.github.client import GitHubClient, GitHubError, GitHubRateLimited


class _StubAuth:
    def __init__(self) -> None:
        self.count = 0
        self.invalidated = 0

    async def token(self) -> str:
        if self.count == 0:
            self.count = 1
        return f"ghs_stub_{self.count}"

    def invalidate(self) -> None:
        self.invalidated += 1
        self.count += 1


async def test_429_retry_after_and_audit():
    clock = FakeClock()
    attempts = 0
    logged = []

    def handler(_req: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(429, headers={"Retry-After": "7"}, json={"message": "slow down"})
        return httpx.Response(200, headers={"x-ratelimit-remaining": "4999"}, json={"ok": True})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = GitHubClient(
            _StubAuth(), http, clock=clock, rng=random.Random(1), on_rate_limit=logged.append  # type: ignore[arg-type]
        )
        task = asyncio.create_task(client.request("GET", "/repos/o/r", run_id="r1"))
        await clock.advance(10.0, step=0.25)
        resp = await task
    assert resp.json() == {"ok": True}
    assert attempts == 2
    assert len(logged) == 1 and logged[0]["reason"] == "retry_after" and logged[0]["wait_s"] >= 7.0
    assert client.rate_remaining == 4999


async def test_primary_reset_and_secondary_cap_and_plain_403():
    clock = FakeClock()
    wall = [1000.0]
    calls = 0

    def handler(req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if req.url.path == "/primary":
            if calls == 1:
                return httpx.Response(403, headers={"x-ratelimit-remaining": "0", "x-ratelimit-reset": "1010"})
            return httpx.Response(200, json={"ok": "primary"})
        if req.url.path == "/secondary":
            return httpx.Response(403, text="You have exceeded a secondary rate limit")
        return httpx.Response(403, text="Resource not accessible by integration")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = GitHubClient(_StubAuth(), http, clock=clock, wall=lambda: wall[0], rng=random.Random(0), max_rate_retries=2)  # type: ignore[arg-type]

        t1 = asyncio.create_task(client.request("GET", "/primary"))
        await clock.advance(15.0, step=0.5)
        assert (await t1).json() == {"ok": "primary"}

        t2 = asyncio.create_task(client.request("GET", "/secondary"))
        await clock.advance(250.0, step=1.0)
        with pytest.raises(GitHubRateLimited):
            await t2

        before = calls
        with pytest.raises(GitHubError) as exc:
            await client.request("GET", "/perm-denied")
        assert exc.value.status == 403
        assert calls == before + 1  # plain 403 MUST NOT retry


async def test_etag_304_mutation_spacing_and_401_refresh():
    clock = FakeClock()
    seen_if_none = []
    mut_times = []
    first_401 = True

    def handler(req: httpx.Request) -> httpx.Response:
        nonlocal first_401
        if req.url.path == "/etag":
            seen_if_none.append(req.headers.get("if-none-match"))
            if req.headers.get("if-none-match") == '"v1"':
                return httpx.Response(304)
            return httpx.Response(200, headers={"ETag": '"v1"'}, json={"v": 1})
        if req.method == "POST":
            mut_times.append(clock.now())
            return httpx.Response(201, json={"created": True})
        if req.url.path == "/auth-flip":
            if first_401:
                first_401 = False
                return httpx.Response(401, json={"message": "expired"})
            return httpx.Response(200, json={"refreshed": True})
        return httpx.Response(404)

    auth = _StubAuth()
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = GitHubClient(auth, http, clock=clock, mutation_spacing_s=1.0)  # type: ignore[arg-type]
        r1 = await client.request("GET", "/etag", etag_key="k")
        r2 = await client.request("GET", "/etag", etag_key="k")
        assert r1.json() == {"v": 1} and r2.json() == {"v": 1}
        assert seen_if_none == [None, '"v1"']

        async def _two_posts():
            return await asyncio.gather(
                client.request("POST", "/m1"),
                client.request("POST", "/m2"),
            )

        tp = asyncio.create_task(_two_posts())
        await clock.advance(2.5, step=0.1)
        await tp
        assert mut_times[1] - mut_times[0] >= 1.0 - 1e-6

        r_auth = await client.request("GET", "/auth-flip")
        assert r_auth.json() == {"refreshed": True}
        assert auth.invalidated == 1
