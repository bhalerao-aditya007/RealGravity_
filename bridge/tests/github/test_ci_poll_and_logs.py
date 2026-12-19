"""CI check-run polling, quiescence, safe log redirect & condensation tests (MC-3 §11)."""
from __future__ import annotations

import asyncio
import random

import httpx
import pytest

from deskmates_bridge.gateway.clock import FakeClock
from deskmates_bridge.integrations.github.ci import (
    condense_log,
    failure_fingerprint,
    fetch_job_log,
    wait_for_ci,
)
from deskmates_bridge.integrations.github.client import GitHubClient, GitHubError


class _Auth:
    async def token(self) -> str:
        return "ghs_ci_tok"

    def invalidate(self) -> None:
        pass


async def test_quiescence_catches_late_matrix_job():
    clock = FakeClock()
    polls = 0

    def handler(_req: httpx.Request) -> httpx.Response:
        nonlocal polls
        polls += 1
        if polls == 1:
            return httpx.Response(200, json={"check_runs": []})
        if polls == 2:
            # One job done, second matrix job hasn't registered yet
            return httpx.Response(200, json={"check_runs": [
                {"id": 1, "name": "py311", "status": "completed", "conclusion": "success", "app": {"slug": "github-actions"}}
            ]})
        # Second job registers and fails!
        return httpx.Response(200, json={"check_runs": [
            {"id": 1, "name": "py311", "status": "completed", "conclusion": "success", "app": {"slug": "github-actions"}},
            {"id": 2, "name": "py39", "status": "completed", "conclusion": "failure",
             "details_url": "https://github.com/o/r/actions/runs/9/job/4242", "app": {"slug": "github-actions"}},
        ]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = GitHubClient(_Auth(), http, clock=clock, rng=random.Random(1))  # type: ignore[arg-type]
        task = asyncio.create_task(wait_for_ci(client, "o/r", "abc", clock=clock, rng=random.Random(1), poll_min=1.0, poll_max=2.0))
        await clock.advance(15.0, step=0.2)
        res = await task
    assert res.conclusion == "failure"
    assert res.failed_jobs[0].job_id == 4242


async def test_no_ci_after_grace():
    clock = FakeClock()

    def handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"check_runs": []})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = GitHubClient(_Auth(), http, clock=clock)  # type: ignore[arg-type]
        task = asyncio.create_task(wait_for_ci(client, "o/r", "abc", clock=clock, grace_s=5.0, poll_min=2.0, poll_max=2.0))
        await clock.advance(15.0, step=0.5)
        res = await task
    assert res.conclusion == "no_ci"


async def test_fetch_job_log_redirect_strips_auth_and_blocks_ssrf():
    saw_auth_on_blob = []

    def gh_handler(_req: httpx.Request) -> httpx.Response:
        if "999" in str(_req.url):
            return httpx.Response(302, headers={"location": "http://169.254.169.254/latest/meta-data"})
        return httpx.Response(302, headers={"location": "https://productionresultssa0.blob.core.windows.net/log.txt"})

    def blob_handler(req: httpx.Request) -> httpx.Response:
        saw_auth_on_blob.append("authorization" in {k.lower() for k in req.headers.keys()})
        raw = (
            "2026-12-19T10:00:01.123Z \x1b[31m=========================== short test summary info ============================\x1b[0m\n"
            "2026-12-19T10:00:01.124Z FAILED tests/test_a.py::test_one - AssertionError\n"
        )
        return httpx.Response(200, text=raw)

    async with httpx.AsyncClient(transport=httpx.MockTransport(gh_handler)) as gh_http, \
               httpx.AsyncClient(transport=httpx.MockTransport(blob_handler)) as plain_http:
        client = GitHubClient(_Auth(), gh_http)  # type: ignore[arg-type]
        log = await fetch_job_log(client, "o/r", 42, plain_http=plain_http)
        assert saw_auth_on_blob == [False]
        assert "\x1b[" not in log
        assert "2026-12-19T" not in log
        assert "FAILED tests/test_a.py::test_one" in log

        with pytest.raises(GitHubError):
            await fetch_job_log(client, "o/r", 999, plain_http=plain_http)


def test_condense_and_fingerprint_stability():
    l1 = "2026-01-01T00:00:01.000Z FAILED a.py::test_x\n2026-01-01T00:00:02.000Z FAILED b.py::test_y"
    l2 = "2026-01-02T00:00:01.000Z FAILED b.py::test_y\n2026-01-02T00:00:02.000Z FAILED a.py::test_x"
    assert failure_fingerprint(condense_log(l1)) == failure_fingerprint(condense_log(l2))
