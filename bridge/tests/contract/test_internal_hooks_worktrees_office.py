import asyncio
import json
import subprocess
from pathlib import Path
import pytest
import httpx
from fastapi.testclient import TestClient

from deskmates_bridge.main import app
from deskmates_bridge.office.runner import OfficeRunner
from deskmates_bridge.swarm import api as swarm_api
from deskmates_bridge.swarm.store.repo import SwarmRepository


def _init_git_repo(repo_dir: Path) -> str:
    subprocess.run(["git", "init"], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "dev" "@realgravity.local"], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "RealGravity"], cwd=repo_dir, check=True, capture_output=True)
    (repo_dir / "app.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
    subprocess.run(["git", "add", "app.py"], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo_dir, check=True, capture_output=True)
    branch = subprocess.run(
        ["git", "rev-parse", "--abbrev-ref", "HEAD"],
        cwd=repo_dir,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    return branch


@pytest.mark.asyncio
async def test_internal_hooks_permission_compaction_and_tool(tmp_path, monkeypatch, make_auth_headers):
    from deskmates_bridge.security import deps as sec_deps
    from deskmates_bridge.security.audit import AuditChain

    repo = SwarmRepository(tmp_path / "hooks.db")
    monkeypatch.setattr(swarm_api, "GLOBAL_REPO", repo)
    monkeypatch.setattr(sec_deps, "_DEFAULT_REPO", repo)
    monkeypatch.setattr(sec_deps, "_DEFAULT_AUDIT", AuditChain(repo))
    monkeypatch.setenv("BRIDGE_TOKEN", "hook-token")
    repo.create_run("run_hook_1", "office", 2, "free_with_redaction", str(tmp_path))
    svc_hdr = {"Authorization": "Bearer hook-token"}
    admin_hdr = make_auth_headers("admin", uid="hook-admin")

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        r_comp = await client.post(
            "/internal/compaction",
            headers=svc_hdr,
            json={"run_id": "run_hook_1", "agent_id": "W_backend_0", "sessionID": "s1"},
        )
        assert r_comp.status_code == 200

        r_tool = await client.post(
            "/internal/tool",
            headers=svc_hdr,
            json={"run_id": "run_hook_1", "agent_id": "W_backend_0", "kind": "test", "data": "pytest -q"},
        )
        assert r_tool.status_code == 200

        # Held /internal/permission resolved concurrently by /api/runs/{run_id}/permission/respond
        perm_task = asyncio.create_task(
            client.post(
                "/internal/permission",
                headers=svc_hdr,
                json={
                    "run_id": "run_hook_1",
                    "agent_id": "W_backend_0",
                    "action": "shell",
                    "resource": "pytest -q",
                    "preview": "Run tests",
                    "risk_level": "medium",
                },
            )
        )
        await asyncio.sleep(0.05)
        events = repo.get_events("run_hook_1")
        perm_reqs = [e for e in events if e["type"] == "permission.requested"]
        assert len(perm_reqs) == 1
        req_id = perm_reqs[0]["payload"]["request_id"]

        r_resp = await client.post(
            "/api/runs/run_hook_1/permission/respond",
            headers=admin_hdr,
            json={"request_id": req_id, "decision": "once"},
        )
        assert r_resp.status_code == 200

        perm_res = await perm_task
        assert perm_res.status_code == 200
        assert perm_res.json()["decision"] == "once"

    all_types = [e["type"] for e in repo.get_events("run_hook_1")]
    assert "agent.break_start" in all_types
    assert "runtime.stream" in all_types
    assert "permission.requested" in all_types
    assert "permission.resolved" in all_types


def test_git_worktree_manager_and_audit_tailer(tmp_path):
    from deskmates_bridge.swarm.worktree import AuditLogTailer, GitWorktreeManager

    start_branch = _init_git_repo(tmp_path)
    mgr = GitWorktreeManager(tmp_path, "run_wt_1")
    ckpt = mgr.setup_run_branch()
    assert ckpt["branch"] == "agent/run_wt_1"

    wt_path = mgr.create_worker_worktree("W_backend_0")
    assert wt_path.is_dir()
    (wt_path / "app.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")

    # Audit log tailer emits edits cleanly
    audit_file = wt_path / ".agent" / "audit.jsonl"
    audit_file.parent.mkdir(parents=True, exist_ok=True)
    audit_file.write_text(json.dumps({"path": "app.py", "line_ranges": [[1, 2]]}) + "\n", encoding="utf-8")
    edits = []
    tailer = AuditLogTailer(audit_file, agent_id="W_backend_0", on_edit=edits.append)
    tailer.poll_once()
    assert len(edits) == 1 and edits[0]["path"] == "app.py"

    mgr.commit_worker_changes("W_backend_0", "Fix add")
    merged = mgr.merge_worker_worktree("W_backend_0")
    assert merged is True

    # Apply to workspace / start branch
    applied = mgr.apply_to_workspace()
    assert applied is True
    assert "return a + b" in (tmp_path / "app.py").read_text(encoding="utf-8")
    mgr.cleanup()


@pytest.mark.asyncio
async def test_office_runner_dynamic_dag_and_live_repo_verification(tmp_path):
    _init_git_repo(tmp_path)
    repo = SwarmRepository(tmp_path / "office_live.db")

    def emit(rid, ev_type, payload, **kw):
        return repo.append_event(rid, ev_type, payload, **kw)

    async def dynamic_llm(req):
        msgs = req["messages"][-1]["content"]
        if "Break down" in msgs or "tasks" in msgs:
            return {
                "content": json.dumps({
                    "tasks": [
                        {"id": "T1", "title": "Fix add function", "owner": "backend", "depends_on": [], "files": ["app.py"]},
                        {"id": "T2", "title": "Write helper", "owner": "backend", "depends_on": [], "files": ["helper.py"]},
                        {"id": "T3", "title": "Verify add & helper", "owner": "qa", "depends_on": ["T1", "T2"], "files": ["app.py"]},
                    ]
                })
            }
        if "Target filename: app.py" in msgs:
            return {"content": json.dumps({"filename": "app.py", "code": "def add(a: int, b: int) -> int:\n    return a + b\n", "summary": "Fixed add"})}
        if "Target filename: helper.py" in msgs:
            return {"content": json.dumps({"filename": "helper.py", "code": "def double(x: int) -> int:\n    return x * 2\n", "summary": "Added helper"})}
        if "tests" in msgs.lower() or "pytest" in msgs.lower():
            return {"content": json.dumps({"tests": ["def test_add():\n    assert add(2, 3) == 5\n"]})}
        return {"content": "Verified app.py and helper.py cleanly."}

    runner = OfficeRunner(
        "run_live_off",
        "Fix add in app.py and add helper.py",
        None,
        emit,
        llm_caller=dynamic_llm,
        root_path=tmp_path,
        workspace_mode="live_repo",
    )
    res = await runner.run()
    assert res["state"] == "DONE"
    assert "app.py" in res["files"] and "helper.py" in res["files"]
    assert "return a + b" in (tmp_path / "app.py").read_text(encoding="utf-8")
    events = repo.get_events("run_live_off")
    types = [e["type"] for e in events]
    assert "run.checkpoint" in types
    assert "validation.passed" in types
