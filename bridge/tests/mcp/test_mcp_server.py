import asyncio
import inspect
import json
import os
import subprocess
import sys
from pathlib import Path
import pytest

from deskmates_bridge.swarm.store.repo import SwarmRepository


def _init_git_repo(repo_dir: Path) -> None:
    subprocess.run(["git", "init"], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "dev" "@rg.local"], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "RG"], cwd=repo_dir, check=True, capture_output=True)
    (repo_dir / "calc.py").write_text("def mul(a, b):\n    return a + b\n", encoding="utf-8")
    subprocess.run(["git", "add", "calc.py"], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(["git", "commit", "--no-gpg-sign", "-m", "init"], cwd=repo_dir, check=True, capture_output=True)


@pytest.mark.asyncio
async def test_mcp_server_exposes_all_11_tools_and_executes_e2e(tmp_path, monkeypatch):
    from deskmates_bridge import mcp_server

    _init_git_repo(tmp_path)
    repo = SwarmRepository(tmp_path / "mcp_test.db")
    monkeypatch.setattr(mcp_server, "GLOBAL_REPO", repo)

    async def mock_llm(req: dict, **kwargs):
        msgs = " ".join(str(m.get("content", "")) for m in req.get("messages", []))
        role = str(req.get("role") or kwargs.get("role") or "")
        if "Break down" in msgs or "tasks" in msgs:
            return {
                "content": json.dumps({
                    "tasks": [
                        {"id": "T1", "title": "Fix mul in calc.py", "owner": "backend", "depends_on": [], "files": ["calc.py"]},
                        {"id": "T2", "title": "Verify calc.py", "owner": "qa", "depends_on": ["T1"], "files": ["calc.py"]},
                    ]
                }),
                "tokens_in": 20, "tokens_out": 20,
            }
        if "Target filename: calc.py" in msgs or "Target file: calc.py" in msgs or role == "coder" or "ROLE: coder" in msgs:
            return {"content": json.dumps({"filename": "calc.py", "code": "def mul(a: int, b: int) -> int:\n    return a * b\n", "reason": "Fixed mul", "summary": "Fixed mul"}), "tokens_in": 20, "tokens_out": 20}
        if "Author pytest" in msgs or "Author acceptance tests" in msgs or role == "tester" or "ROLE: tester" in msgs:
            return {"content": json.dumps({"tests": ["def test_mul():\n    assert mul(3, 4) == 12\n"]}), "tokens_in": 15, "tokens_out": 15}
        if "failure mode" in msgs.lower():
            return {"content": json.dumps({"reason": "Zero multiplication check", "severity": "medium", "likelihood": 0.6, "detectability": 0.5}), "tokens_in": 15, "tokens_out": 10}
        if "blind independent proposal" in msgs.lower():
            return {"content": json.dumps({"title": "Multiply fix", "approach": "Use a * b", "assumptions": [], "risks": [], "confidence": 0.9}), "tokens_in": 15, "tokens_out": 10}
        if "critiquing" in msgs.lower():
            return {"content": json.dumps({"objection": "Minor check", "severity": "low"}), "tokens_in": 10, "tokens_out": 10}
        if role == "judge":
            return {"content": json.dumps({"ranking": ["cluster_1"], "confidence": 0.95}), "tokens_in": 10, "tokens_out": 10}
        if role == "synthesizer":
            return {"content": json.dumps({"summary": "Use a * b", "resolved_objection_ids": [], "target_files": ["calc.py"]}), "tokens_in": 10, "tokens_out": 10}
        return {"content": "Verified calc.py.", "tokens_in": 10, "tokens_out": 10}

    monkeypatch.setattr(mcp_server, "_TEST_LLM_CALLER", mock_llm)

    server = mcp_server.create_mcp_server()
    tools_res = server.list_tools()
    tools = await tools_res if inspect.isawaitable(tools_res) else tools_res
    tool_names = {t.name for t in tools}
    expected = {
        "realgravity_run_task",
        "realgravity_run_swarm",
        "realgravity_premortem",
        "realgravity_plan_action",
        "realgravity_steer",
        "realgravity_permission_respond",
        "realgravity_apply_changes",
        "realgravity_rollback",
        "realgravity_pr_gate",
        "realgravity_verify_assurance",
        "realgravity_gateway_status",
        "realgravity_open_3d_view",
    }
    assert expected.issubset(tool_names)

    # 1. Run Office task live on repo
    task_res = await mcp_server.realgravity_run_task(
        goal="Fix mul in calc.py",
        workspace_root=str(tmp_path),
        mode="office",
        apply_live=True,
    )
    assert task_res["state"] == "DONE"
    assert "return a * b" in (tmp_path / "calc.py").read_text(encoding="utf-8")

    # 2. Run Swarm + Verify Assurance Case
    swarm_res = await mcp_server.realgravity_run_swarm(
        goal="Verify calc.py multiplication",
        workspace_root=str(tmp_path),
        n=3,
        task_kind="build",
        adaptive_sizing=False,
        auto_apply=True,
    )
    assert swarm_res["state"] == "DONE"
    assert swarm_res["verified_cells"] >= 1
    assert swarm_res["assurance_passed"] is True

    ver = await mcp_server.realgravity_verify_assurance(swarm_res["run_id"])
    assert ver["signature_valid"] is True
    assert ver["passed"] is True

    # 3. PR Gate on unified diff
    diff = (
        "--- a/calc.py\n"
        "+++ b/calc.py\n"
        "@@ -1,2 +1,2 @@\n"
        "-def mul(a, b):\n"
        "-    return a + b\n"
        "+def mul(a: int, b: int) -> int:\n"
        "+    return a * b\n"
    )
    pr = await mcp_server.realgravity_pr_gate(workspace_root=str(tmp_path), diff_text=diff)
    assert pr["passed"] is True and pr["exit_code"] == 0

    # 4. Gateway status + On-demand 3D view URL
    gw_status = await mcp_server.realgravity_gateway_status()
    assert "finops" in gw_status and "gate" in gw_status

    view = await mcp_server.realgravity_open_3d_view(run_id=swarm_res["run_id"], spawn_server=False)
    assert view["url"] == f"http://localhost:5173/?run_id={swarm_res['run_id']}"


@pytest.mark.asyncio
async def test_mcp_stdio_transport_smoke():
    """Verify real MCP stdio client can connect to `python -m deskmates_bridge.mcp_server` and list tools."""
    from mcp.client.session import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    bridge_dir = str(Path(__file__).resolve().parents[2])
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "deskmates_bridge.mcp_server"],
        env={**os.environ, "PYTHONPATH": bridge_dir, "REALGRAVITY_HEADLESS": "1"},
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            res = await session.list_tools()
            names = {t.name for t in res.tools}
            assert "realgravity_run_task" in names
            assert "realgravity_open_3d_view" in names
            st = await session.call_tool("realgravity_gateway_status", {})
            assert not getattr(st, "is_error", getattr(st, "isError", False))


def test_mcp_streamable_http_mounted_on_main_app(monkeypatch):
    """Verify optional Streamable HTTP /mcp endpoint mounts cleanly alongside FastAPI control plane."""
    from fastapi.testclient import TestClient
    from deskmates_bridge.main import app

    monkeypatch.setenv("BRIDGE_TOKEN", "mcp-test-tok")
    with TestClient(app, base_url="http://localhost:8000") as client:
        h = client.get("/health")
        assert h.status_code == 200
        # Initialize JSON-RPC request to mounted MCP Streamable HTTP endpoint
        resp = client.post(
            "/mcp/",
            headers={
                "Accept": "application/json, text/event-stream",
                "Content-Type": "application/json",
                "Authorization": "Bearer mcp-test-tok",
            },
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "pytest", "version": "0.1"},
                },
            },
        )
        assert resp.status_code == 200
        assert "RealGravity" in resp.text
