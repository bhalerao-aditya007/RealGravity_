"""Git push env scrubbing, closed-loop PR/CI pipeline & merge gate tests (MC-3 §11)."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest

from deskmates_bridge.gateway.clock import FakeClock
from deskmates_bridge.integrations.github.client import GitHubClient, GitHubError
from deskmates_bridge.integrations.github.git_ops import GitOpError, build_push_env, push_branch, validate_agent_branch
from deskmates_bridge.integrations.github.pipeline import PrPipeline
from deskmates_bridge.security.audit import AuditChain
from deskmates_bridge.swarm.store.repo import SwarmRepository


class _Auth:
    async def token(self) -> str:
        return "ghs_secret_push_token_1234567890"

    def invalidate(self) -> None:
        pass


def test_validate_branch_and_push_env():
    validate_agent_branch("agent/run_123-abc")
    with pytest.raises(GitOpError):
        validate_agent_branch("main")
    with pytest.raises(GitOpError):
        validate_agent_branch("agent/../main")

    env, basic = build_push_env("ghs_secret_push_token_1234567890")
    assert env["GIT_TERMINAL_PROMPT"] == "0"
    assert env["GIT_CONFIG_KEY_2"] == "core.hooksPath"
    assert env["GIT_CONFIG_VALUE_2"] == os.devnull
    assert basic in env["GIT_CONFIG_VALUE_0"]


async def test_push_branch_hides_token_from_argv_url_and_errors(tmp_path: Path):
    captured = {}

    class _FakeProc:
        returncode = 1

        async def communicate(self):
            return b"fatal: error with ghs_secret_push_token_1234567890", b""

    async def _fake_exec(*cmd, **kw):
        captured["cmd"] = cmd
        captured["env"] = kw["env"]
        return _FakeProc()

    with patch("asyncio.create_subprocess_exec", _fake_exec):
        with pytest.raises(GitOpError) as exc:
            await push_branch(tmp_path, "agent/r1", "owner/repo", "ghs_secret_push_token_1234567890")

    joined_cmd = " ".join(captured["cmd"])
    assert "ghs_secret_push_token_1234567890" not in joined_cmd
    assert "https://github.com/owner/repo.git" in captured["cmd"]
    assert "ghs_secret_push_token_1234567890" not in str(exc.value)


def _init_git_repo(path: Path) -> None:
    subprocess.run(["git", "init", "-b", "main"], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@t.dev"], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=path, check=True, capture_output=True)
    (path / "app.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "checkout", "-b", "agent/r_pipe"], cwd=path, check=True, capture_output=True)
    (path / "app.py").write_text("def add(a, b):\n    return a * b\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "agent change"], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "checkout", "main"], cwd=path, check=True, capture_output=True)


async def test_pipeline_fix_loop_and_merge_gate(tmp_path: Path):
    _init_git_repo(tmp_path)
    repo = SwarmRepository(":memory:")
    audit = AuditChain(repo)
    events = []
    clock = FakeClock()
    pushes = []
    merged_payload = []

    cr_state = {"round": 0, "calls": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        if req.method == "POST" and req.url.path.endswith("/pulls"):
            assert "Audit-Head:" in req.content.decode("utf-8")
            return httpx.Response(201, json={"number": 7, "html_url": "https://github.com/o/r/pull/7"})
        if req.method == "GET" and "/check-runs" in req.url.path:
            cr_state["calls"] += 1
            if cr_state["round"] == 0:
                return httpx.Response(200, json={"check_runs": [
                    {"id": 1, "name": "pytest", "status": "completed", "conclusion": "failure",
                     "details_url": "https://github.com/o/r/actions/runs/1/job/101", "app": {"slug": "github-actions"}}
                ]})
            return httpx.Response(200, json={"check_runs": [
                {"id": 2, "name": "pytest", "status": "completed", "conclusion": "success", "app": {"slug": "github-actions"}}
            ]})
        if req.method == "GET" and req.url.path.endswith("/pulls/7"):
            return httpx.Response(200, json={"number": 7, "head": {"sha": "deadbeef"}})
        if req.method == "PUT" and req.url.path.endswith("/pulls/7/merge"):
            merged_payload.append(req.content.decode("utf-8"))
            return httpx.Response(200, json={"merged": True})
        if req.method == "DELETE":
            return httpx.Response(204)
        return httpx.Response(200, json={})

    async def _fake_push(_dir, branch, _repo, _tok):
        pushes.append(branch)
        if len(pushes) >= 2:
            cr_state["round"] = 1

    async def _fake_fixer(_ctx, _logs, _round):
        return {"app.py": "def add(a, b):\n    return a + b\n"}

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = GitHubClient(_Auth(), http, clock=clock, mutation_spacing_s=0.0)  # type: ignore[arg-type]
        pipe = PrPipeline(
            client=client, repo_full="o/r", base_branch="main",
            swarm_repo=repo, audit=audit,
            emit=lambda rid, ev, pl: events.append((rid, ev, pl)),
            fixer=_fake_fixer, clock=clock, max_fix_rounds=2,
            poll_min=0.01, poll_max=0.01,
            push_fn=_fake_push,
            visible_test_fn=lambda _r, _f: (True, "ok", []),
            log_fetcher=lambda *_a, **_kw: __import__("asyncio").sleep(0, result="FAILED test_add"),
        )
        import asyncio
        t = asyncio.create_task(
            pipe.run("r_pipe", requester_uid="u1", requester_role="developer", requester_name="Dev", goal="add()", repo_dir=tmp_path)
        )
        for _ in range(500):
            if t.done():
                break
            await clock.advance(0.1, step=0.05)
            await asyncio.sleep(0.01)
        res = await asyncio.wait_for(t, timeout=1.0)
        assert res["state"] == "CI_PASSED"
        assert res["ci_round"] == 1
        assert len(pushes) == 2

        # Merge gate succeeds and pins SHA
        import json as _json
        m = await pipe.merge("r_pipe", reviewer_uid="rev1", reviewer_role="reviewer")
        assert m["state"] == "MERGED"
        assert _json.loads(merged_payload[0])["sha"] == "deadbeef"

        # Merge refused if live check-runs fail
        cr_state["round"] = 0
        with pytest.raises(GitHubError) as exc:
            await pipe.merge("r_pipe", reviewer_uid="rev1", reviewer_role="reviewer")
        assert exc.value.status == 409


async def test_fixer_cannot_edit_github_workflows(tmp_path: Path):
    _init_git_repo(tmp_path)
    repo = SwarmRepository(":memory:")
    audit = AuditChain(repo)
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _r: httpx.Response(200, json={}))) as http:
        client = GitHubClient(_Auth(), http)  # type: ignore[arg-type]
        pipe = PrPipeline(client=client, repo_full="o/r", base_branch="main", swarm_repo=repo, audit=audit, emit=lambda *a: None)
        ok, _files, err = pipe._validate_and_apply_fix(
            tmp_path, "r_pipe", "agent/r_pipe",
            {".github/workflows/ci.yml": "name: pwn"},
            {"app.py"},
        )
        assert ok is False
        assert "protected" in err
