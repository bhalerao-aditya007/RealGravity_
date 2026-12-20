"""Tests for Phase 1-3 upgrades:
- Gateway header learning (parse_reset_duration / extract_rate_limit_headers) & by_provider gate_state
- OpenAI-compatible /v1/chat/completions proxy (non-stream & SSE stream)
- Interactive DAG editing (/plan/edit cycle check, /plan/replan) + /api/org + /api/tasks/* + /api/blackboard
- OfficeRunner two-stage triage, leads, breaks, git checkpoints
- Multi-language verify_l0 & SandboxedTestRunner.run_multilang_checks
- 30-task eval benchmark discovery
"""
from __future__ import annotations
from pathlib import Path
import httpx
import pytest
from fastapi.testclient import TestClient

from deskmates_bridge.evals.harness import discover_eval_tasks
from deskmates_bridge.gateway.clock import FakeClock, RealClock
from deskmates_bridge.gateway.lane import LaneConfig
from deskmates_bridge.gateway.router import Gateway, ModelRouter, ModelSpec, UpstreamError, UpstreamResponse
from deskmates_bridge.gateway.upstream import extract_rate_limit_headers, parse_reset_duration
from deskmates_bridge.main import app
from deskmates_bridge.office.runner import OfficeRunner, compute_triage_plan
from deskmates_bridge.swarm import api as swarm_api
from deskmates_bridge.swarm.store.repo import SwarmRepository
from deskmates_bridge.swarm.verify.pipeline import SandboxedTestRunner, VerificationPipeline


REPO_ROOT = Path(__file__).resolve().parents[3]


def test_rate_limit_header_parsing_and_by_provider_gate():
    assert parse_reset_duration("45s") == 45.0
    assert parse_reset_duration("1m20s") == 80.0
    assert parse_reset_duration("250ms") == 0.25
    assert parse_reset_duration("12.5") == 12.5

    hdrs = httpx.Headers({
        "x-ratelimit-limit-requests": "30",
        "x-ratelimit-limit-tokens": "15000",
        "x-ratelimit-remaining-requests": "29",
        "x-ratelimit-reset-requests": "1m5s",
    })
    parsed = extract_rate_limit_headers(hdrs)
    assert parsed["rpm"] == 30.0
    assert parsed["tpm"] == 15000.0
    assert parsed["remaining_requests"] == 29
    assert parsed["reset_requests_s"] == 65.0


@pytest.mark.asyncio
async def test_gateway_learns_headers_and_emits_by_provider():
    class FakeUpstream:
        async def send(self, model, req):
            return UpstreamResponse(
                content="ok",
                tokens_in=20,
                tokens_out=10,
                rate_limits={"rpm": 45.0, "tpm": 20000.0, "remaining_requests": 44, "reset_requests_s": 2.0},
            )

    events = []
    router = ModelRouter([ModelSpec("groq/test", "groq", 8000, "test")], {"code": ["groq/test"]})
    lanes = {"groq": LaneConfig("groq", rpm=20, tpm=7200, concurrency=2)}
    gw = Gateway(router, lanes, FakeUpstream(), FakeClock(), on_event=lambda t, p: events.append((t, p)))
    resp = await gw.call("code", {"messages": [{"role": "user", "content": "hi"}], "max_tokens": 64})
    assert resp.content == "ok"
    lane = gw.lane_for(router.models["groq/test"])
    assert lane.cfg.rpm == 45.0
    assert lane.cfg.tpm == 20000.0
    gs = gw.hub.gate_state()
    assert "by_provider" in gs and "groq" in gs["by_provider"]


def test_control_plane_endpoints_dag_edit_and_v1_proxy(tmp_path, monkeypatch, make_auth_headers):
    from deskmates_bridge.security import deps as sec_deps
    from deskmates_bridge.security.audit import AuditChain

    monkeypatch.setenv("BRIDGE_TOKEN", "p1-token")
    monkeypatch.setenv("REALGRAVITY_OUTPUT_DIR", str(tmp_path))
    repo = SwarmRepository(tmp_path / "p1.db")
    repo.create_run("run_p1", "office", 1, "free_with_redaction", str(tmp_path))
    monkeypatch.setattr(swarm_api, "GLOBAL_REPO", repo)
    monkeypatch.setattr(sec_deps, "_DEFAULT_REPO", repo)
    monkeypatch.setattr(sec_deps, "_DEFAULT_AUDIT", AuditChain(repo))

    runner = OfficeRunner("run_p1", "Build REST API with auth and tests", None, lambda r, t, p, **kw: repo.append_event(r, t, p, **kw))
    runner.nodes = [
        {"id": "T1", "description": "Build", "status": "ready", "depends_on": []},
        {"id": "T2", "description": "Test", "status": "pending", "depends_on": ["T1"]},
    ]
    runner.edges = [{"from": "T1", "to": "T2"}]
    runner.agents = {"M0": {"id": "M0", "name": "Diya", "role": "manager"}}
    runner.agent_outputs = {"M0": [{"task_id": "T1", "ts": "10:00", "kind": "note", "preview": "Planned"}]}
    runner.blackboard_notes = [{"id": "note_1", "author_agent_id": "M0", "topic": "triage", "note": "C=42", "ts": "10:00"}]
    monkeypatch.setitem(swarm_api.ACTIVE_OFFICE_RUNS, "run_p1", runner)

    async def fake_gw_call(alias, req, **kw):
        return UpstreamResponse(content="proxy-reply", tokens_in=12, tokens_out=6)

    monkeypatch.setattr(swarm_api.GLOBAL_GATEWAY, "call", fake_gw_call)

    client = TestClient(app)
    hdr = make_auth_headers("admin", uid="p1-admin")
    svc_hdr = {"Authorization": "Bearer p1-token"}

    assert client.get("/api/org?run_id=run_p1", headers=hdr).json()["agents"][0]["id"] == "M0"
    assert client.get("/api/tasks/run_p1", headers=hdr).json()["run_id"] == "run_p1"
    assert len(client.get("/api/tasks/run_p1/dag", headers=hdr).json()["nodes"]) == 2
    assert client.get("/api/agents/M0/outputs?run_id=run_p1", headers=hdr).json()[0]["preview"] == "Planned"
    assert client.get("/api/blackboard?run_id=run_p1", headers=hdr).json()[0]["topic"] == "triage"

    # Cyclic edit rejected with 400
    bad = client.post(
        "/api/runs/run_p1/plan/edit",
        headers=hdr,
        json={"edits": {"nodes": runner.nodes, "edges": [{"from": "T1", "to": "T2"}, {"from": "T2", "to": "T1"}]}},
    )
    assert bad.status_code == 400

    # Acyclic edit + replan succeed
    good = client.post(
        "/api/runs/run_p1/plan/edit",
        headers=hdr,
        json={"edits": {"reason": "add lint", "nodes": runner.nodes, "edges": [{"from": "T1", "to": "T2"}]}},
    )
    assert good.status_code == 200
    rep = client.post("/api/runs/run_p1/plan/replan", headers=hdr, json={"feedback": "Use sqlite"})
    assert rep.status_code == 200
    assert "[Replan: Use sqlite]" in runner.nodes[0]["description"]

    repo.create_run("run_path", "swarm", 1, "free_with_redaction", str(tmp_path))
    controller = type("Controller", (), {"root_path": tmp_path})()
    monkeypatch.setitem(swarm_api.ACTIVE_RUNS, "run_path", controller)
    path_edit = client.post(
        "/api/runs/run_path/plan/edit",
        headers=hdr,
        json={"edits": {"root_path": str(tmp_path.parent)}},
    )
    assert path_edit.status_code == 200
    assert controller.root_path == tmp_path

    # OpenAI-compatible /v1/chat/completions proxy (non-stream & SSE stream)
    v1 = client.post("/v1/chat/completions", headers=svc_hdr, json={"model": "code", "messages": [{"role": "user", "content": "hi"}]})
    assert v1.status_code == 200
    assert v1.json()["choices"][0]["message"]["content"] == "proxy-reply"

    v1s = client.post("/v1/chat/completions", headers=svc_hdr, json={"model": "code", "messages": [{"role": "user", "content": "hi"}], "stream": True})
    assert v1s.status_code == 200
    assert "chat.completion.chunk" in v1s.text


def test_triage_sizing_multilang_verification_and_30_eval_tasks(tmp_path):
    t = compute_triage_plan("Build a fullstack React dashboard and REST API with auth and tests")
    assert t["task_class"] == "code_fullstack"
    assert t["intensity"] == "heavy"
    assert len(t["departments"]) >= 2

    t_ov = compute_triage_plan("Summarize README", override={"intensity": "standard", "departments": ["content", "qa"]})
    assert t_ov["intensity"] == "standard"
    assert [d["id"] for d in t_ov["departments"]] == ["content", "qa"]

    vp = VerificationPipeline()
    ok_ts, err_ts = vp.verify_l0("", ["src/app.ts"], ["src/app.ts"], patch_code="export const x = (a: number) => { return a + 1; };")
    assert ok_ts and err_ts is None
    bad_ts, _ = vp.verify_l0("", ["src/app.ts"], ["src/app.ts"], patch_code="export const x = { unclosed: [1, 2;")
    assert not bad_ts

    runner = SandboxedTestRunner(use_docker=False)
    (tmp_path / "ok.json").write_text('{"a": 1}', encoding="utf-8")
    ok_ml, _ = runner.run_multilang_checks({"ok.json": '{"a": 1}'}, workspace=tmp_path)
    assert ok_ml

    tasks = discover_eval_tasks(REPO_ROOT / "backend" / "evals" / "tasks", limit=50)
    assert len(tasks) >= 30


@pytest.mark.asyncio
async def test_office_runner_auto_authors_behavioral_tests_via_gateway(tmp_path, monkeypatch):
    monkeypatch.setenv("REALGRAVITY_OUTPUT_DIR", str(tmp_path))

    class BehavioralFakeUpstream:
        async def send(self, model, req):
            msgs = req.get("messages", [])
            sys_txt = " ".join(m.get("content", "") for m in msgs if m.get("role") == "system")
            usr_txt = " ".join(m.get("content", "") for m in msgs if m.get("role") == "user")
            combined = sys_txt + "\n" + usr_txt
            if "principal critic" in sys_txt.lower() or "critique:" in sys_txt.lower():
                content = "CRITIQUE: PASS\nArchitecture, security, and tests verified."
            elif "verdict" in sys_txt.lower() or "qa" in sys_txt.lower() and "files on disk" in combined.lower():
                content = "VERDICT: PASS\nBehavioral tests and UI/API contracts verified."
            elif "class TodoPatch" in combined or "from fastapi import FastAPI" in combined:
                content = (
                    "=== FILE: tests/test_app.py ===\n"
                    "from fastapi.testclient import TestClient\n"
                    "from app import app\n\n"
                    "def test_toggle_done():\n"
                    "    client = TestClient(app)\n"
                    "    res = client.patch('/todos/1', json={'done': True})\n"
                    "    assert res.status_code == 200\n"
                    "    assert res.json()['done'] is True\n"
                    "=== END FILE ===\n"
                )
            elif "tasks" in combined and ("json" in combined.lower() or "subtask" in combined.lower()):
                content = '{"tasks": [{"id": "T1", "title": "Build todo app", "department": "engineering", "depends_on": []}]}'
            elif "verdict:" in combined.lower() or "automated test" in combined.lower():
                content = "VERDICT: PASS\nBehavioral tests and UI/API contracts verified."
            else:
                content = (
                    "=== FILE: app.py ===\n"
                    "from fastapi import FastAPI\n"
                    "from pydantic import BaseModel\n"
                    "from typing import Optional\n\n"
                    "app = FastAPI()\n"
                    "TODOS = {1: {'id': 1, 'title': 'Buy milk', 'done': False}}\n\n"
                    "class TodoPatch(BaseModel):\n"
                    "    title: Optional[str] = None\n"
                    "    done: Optional[bool] = None\n\n"
                    "@app.patch('/todos/{todo_id}')\n"
                    "def update_todo(todo_id: int, payload: TodoPatch):\n"
                    "    item = TODOS[todo_id]\n"
                    "    if payload.done is not None:\n"
                    "        item['done'] = payload.done\n"
                    "    return item\n"
                    "=== END FILE ===\n"
                )
            return UpstreamResponse(content=content, tokens_in=40, tokens_out=30)

    spec = ModelSpec("groq/test", "groq", 16000, "test")
    aliases = {
        k: ["groq/test"]
        for k in ("manager", "lead", "plan", "code", "qa", "triage", "fast", "review", "content")
    }
    router = ModelRouter([spec], aliases)
    lanes = {"groq": LaneConfig("groq", rpm=1000, tpm=1000000, concurrency=4)}
    events = []
    gw = Gateway(router, lanes, BehavioralFakeUpstream(), RealClock(), on_event=lambda t, p: events.append((t, p)))

    run_events = []

    def emit(run_id, ev_type, payload, **kw):
        run_events.append((ev_type, payload))

    # Goal intentionally omits the word "test" to prove behavioral testing runs automatically for live apps.
    runner = OfficeRunner("run_auto_test", "Build a todo app with snowfall UI", gw, emit)
    res = await runner.run()
    assert res["state"] == "DONE", f"res={res} events={run_events}"
    out_dir = Path(res["output_dir"])
    assert (out_dir / "app.py").exists()
    assert (out_dir / "tests" / "test_app.py").exists()
    assert any(ev_type == "runtime.stream" for ev_type, _ in run_events)


@pytest.mark.asyncio
async def test_office_runner_truncated_test_reworks_only_qa(tmp_path, monkeypatch):
    monkeypatch.setenv("REALGRAVITY_OUTPUT_DIR", str(tmp_path))
    counts = {"coder": 0, "qa_test": 0}

    class TruncatingTestUpstream:
        async def send(self, model, req):
            msgs = req.get("messages", [])
            sys_txt = " ".join(m.get("content", "") for m in msgs if m.get("role") == "system")
            usr_txt = " ".join(m.get("content", "") for m in msgs if m.get("role") == "user")
            combined = sys_txt + "\n" + usr_txt
            if "principal critic" in sys_txt.lower() or "critique:" in sys_txt.lower():
                return UpstreamResponse(content="CRITIQUE: PASS\nClean after test-only rework.", tokens_in=30, tokens_out=20)
            if "qa" in sys_txt.lower() and "verdict" in sys_txt.lower():
                return UpstreamResponse(content="VERDICT: PASS\nClean after test-only rework.", tokens_in=30, tokens_out=20)
            if "pytest" in sys_txt.lower() or "write a concise" in usr_txt.lower():
                counts["qa_test"] += 1
                if counts["qa_test"] == 1:
                    return UpstreamResponse(
                        content="=== FILE: tests/test_app.py ===\nfrom app import add\ndef test_add():\n    assert add(1, 2) == 3\n# cut",
                        tokens_in=40,
                        tokens_out=30,
                    )
                return UpstreamResponse(
                    content="=== FILE: tests/test_app.py ===\nfrom app import add\n\ndef test_add():\n    assert add(1, 2) == 3\n=== END FILE ===\n",
                    tokens_in=40,
                    tokens_out=30,
                )
            if "tasks" in combined and "json" in combined.lower():
                return UpstreamResponse(
                    content='{"tasks": [{"id": "T1", "title": "Build math cli", "department": "backend", "depends_on": []}, {"id": "T2", "title": "Test", "department": "qa", "depends_on": ["T1"]}]}',
                    tokens_in=20,
                    tokens_out=20,
                )
            counts["coder"] += 1
            return UpstreamResponse(
                content="=== FILE: app.py ===\ndef add(a: int, b: int) -> int:\n    return a + b\n=== END FILE ===\n",
                tokens_in=30,
                tokens_out=20,
            )

    spec = ModelSpec("groq/test", "groq", 16000, "test")
    aliases = {k: ["groq/test"] for k in ("manager", "lead", "plan", "code", "qa", "triage", "fast", "review", "content")}
    router = ModelRouter([spec], aliases)
    lanes = {"groq": LaneConfig("groq", rpm=1000, tpm=1000000, concurrency=4)}
    gw = Gateway(router, lanes, TruncatingTestUpstream(), RealClock(), on_event=lambda t, p: None)

    run_events = []
    runner = OfficeRunner("run_qa_only_rework", "Build math helper API", gw, lambda r, t, p, **kw: run_events.append((t, p)))
    res = await runner.run()
    assert res["state"] == "DONE", f"res={res} events={run_events}"
    assert counts["coder"] == 1, f"Coder should NOT be re-invoked when only tests truncated: {counts}"
    assert counts["qa_test"] == 2
    assert any(t == "validation.passed" and p.get("task_id") == "T2" for t, p in run_events)


@pytest.mark.asyncio
async def test_gateway_rate_limit_emits_cooldown_breaks_and_recovers():
    calls = {"n": 0}

    class RateLimitedThenOkUpstream:
        async def send(self, model, req):
            calls["n"] += 1
            if calls["n"] == 1:
                raise UpstreamError("rate", 429, retry_after=2.1, msg="TPM window exhausted")
            return UpstreamResponse(content="recovered ok", tokens_in=20, tokens_out=10)

    spec = ModelSpec("groq/test", "groq", 16000, "test")
    router = ModelRouter([spec], {"code": ["groq/test"], "fast": ["groq/test"]})
    lanes = {"groq": LaneConfig("groq", rpm=60, tpm=100000, concurrency=2)}
    gw_events = []
    gw = Gateway(
        router,
        lanes,
        RateLimitedThenOkUpstream(),
        RealClock(),
        on_event=lambda t, p: gw_events.append((t, p)),
    )

    resp = await gw.call(
        "code",
        {"messages": [{"role": "user", "content": "hello"}]},
        agent_id="W_backend_0",
        role="worker",
        run_id="run_cooldown",
    )
    assert resp.content == "recovered ok"
    assert calls["n"] == 2
    starts = [p for t, p in gw_events if t == "agent.cooldown_start"]
    ends = [p for t, p in gw_events if t == "agent.cooldown_end"]
    assert starts and starts[0]["agent_id"] == "W_backend_0" and starts[0]["kind"] == "coffee"
    assert ends and ends[0]["agent_id"] == "W_backend_0"


@pytest.mark.asyncio
async def test_office_runner_critic_agent_revises_and_passes(tmp_path, monkeypatch):
    monkeypatch.setenv("REALGRAVITY_OUTPUT_DIR", str(tmp_path))
    counts = {"coder": 0, "critic": 0}

    class CriticReworkUpstream:
        async def send(self, model, req):
            msgs = req.get("messages", [])
            sys_txt = " ".join(m.get("content", "") for m in msgs if m.get("role") == "system")
            usr_txt = " ".join(m.get("content", "") for m in msgs if m.get("role") == "user")
            combined = sys_txt + "\n" + usr_txt
            if "principal critic" in sys_txt.lower() or "critique:" in sys_txt.lower():
                counts["critic"] += 1
                if counts["critic"] == 1:
                    return UpstreamResponse(
                        content="CRITIQUE: REVISE\n- Add /health endpoint and verify it in tests/test_app.py.",
                        tokens_in=40,
                        tokens_out=30,
                    )
                return UpstreamResponse(
                    content="CRITIQUE: PASS\n/health endpoint added and verified cleanly.",
                    tokens_in=40,
                    tokens_out=25,
                )
            if "qa" in sys_txt.lower() and "verdict" in sys_txt.lower():
                return UpstreamResponse(content="VERDICT: PASS\nTests pass.", tokens_in=30, tokens_out=20)
            if "pytest" in sys_txt.lower() or "write a concise" in usr_txt.lower():
                return UpstreamResponse(
                    content=(
                        "=== FILE: tests/test_app.py ===\n"
                        "from fastapi.testclient import TestClient\n"
                        "from app import app\n\n"
                        "def test_ok():\n"
                        "    res = TestClient(app).get('/status')\n"
                        "    assert res.status_code == 200\n"
                        "=== END FILE ===\n"
                    ),
                    tokens_in=40,
                    tokens_out=30,
                )
            if "tasks" in combined and "json" in combined.lower():
                return UpstreamResponse(
                    content='{"tasks": [{"id": "T1", "title": "Build API", "department": "backend", "depends_on": []}, {"id": "T2", "title": "Verify API", "department": "qa", "depends_on": ["T1"]}]}',
                    tokens_in=20,
                    tokens_out=20,
                )
            counts["coder"] += 1
            health_route = "@app.get('/health')\ndef health(): return {'ok': True}\n" if counts["coder"] >= 2 else ""
            return UpstreamResponse(
                content=(
                    "=== FILE: app.py ===\n"
                    "from fastapi import FastAPI\n"
                    "app = FastAPI()\n"
                    "@app.get('/status')\n"
                    "def status(): return {'status': 'up'}\n"
                    f"{health_route}"
                    "=== END FILE ===\n"
                ),
                tokens_in=40,
                tokens_out=30,
            )

    spec = ModelSpec("groq/test", "groq", 16000, "test")
    aliases = {k: ["groq/test"] for k in ("manager", "lead", "plan", "code", "qa", "triage", "fast", "review", "content")}
    router = ModelRouter([spec], aliases)
    lanes = {"groq": LaneConfig("groq", rpm=1000, tpm=1000000, concurrency=4)}
    gw = Gateway(router, lanes, CriticReworkUpstream(), RealClock(), on_event=lambda t, p: None)

    run_events = []
    runner = OfficeRunner(
        "run_critic_cycle",
        "Build status and health service API",
        gw,
        lambda r, t, p, **kw: run_events.append((t, p, kw)),
    )
    res = await runner.run()
    assert res["state"] == "DONE", f"res={res} events={run_events}"
    assert counts["critic"] == 2
    assert counts["coder"] == 2
    assert "L_critic" in runner.agents and runner.agents["L_critic"]["name"] == "Karan"
    assert any(t == "validation.failed" and p.get("task_id") == "T3" and p.get("validator") == "principal_critic" for t, p, _ in run_events)
    assert any(t == "blackboard.note" and p.get("topic") == "critique" for t, p, _ in run_events)
    assert any(t == "agent.chat" and kw.get("agent_id") == "L_critic" for t, _, kw in run_events)
    assert any(t == "task.completed" and p.get("task_id") == "T3" for t, p, _ in run_events)
    assert all(n["status"] == "done" for n in runner.nodes)
    assert all("ts_sim" in kw for _, _, kw in run_events)


@pytest.mark.asyncio
async def test_office_runner_status_mismatch_reworks_only_qa_tests(tmp_path, monkeypatch):
    monkeypatch.setenv("REALGRAVITY_OUTPUT_DIR", str(tmp_path))
    counts = {"coder": 0, "qa_test": 0}

    class StatusMismatchTestUpstream:
        async def send(self, model, req):
            msgs = req.get("messages", [])
            sys_txt = " ".join(m.get("content", "") for m in msgs if m.get("role") == "system")
            usr_txt = " ".join(m.get("content", "") for m in msgs if m.get("role") == "user")
            combined = sys_txt + "\n" + usr_txt
            if "principal critic" in sys_txt.lower() or "critique:" in sys_txt.lower():
                return UpstreamResponse(content="CRITIQUE: PASS\nSolid REST API + UI split.", tokens_in=30, tokens_out=20)
            if "qa" in sys_txt.lower() and "verdict" in sys_txt.lower():
                assert "On-disk file manifest:" in usr_txt
                assert "static/index.html" in usr_txt
                return UpstreamResponse(content="VERDICT: PASS\nAll files verified cleanly.", tokens_in=30, tokens_out=20)
            if "pytest" in sys_txt.lower() or "write a concise" in usr_txt.lower():
                counts["qa_test"] += 1
                expected_code = 200 if counts["qa_test"] == 1 else 201
                return UpstreamResponse(
                    content=(
                        "=== FILE: tests/test_app.py ===\n"
                        "from fastapi.testclient import TestClient\n"
                        "from app import app\n\n"
                        "def test_create_item():\n"
                        f"    assert TestClient(app).post('/items', json={{'name': 'alpha'}}).status_code == {expected_code}\n"
                        "=== END FILE ===\n"
                    ),
                    tokens_in=40,
                    tokens_out=30,
                )
            if "tasks" in combined and "json" in combined.lower():
                return UpstreamResponse(
                    content='{"tasks": [{"id": "T1", "title": "Build API", "department": "backend", "depends_on": []}, {"id": "T2", "title": "Verify API", "department": "qa", "depends_on": ["T1"]}]}',
                    tokens_in=20,
                    tokens_out=20,
                )
            counts["coder"] += 1
            return UpstreamResponse(
                content=(
                    "=== FILE: app.py ===\n"
                    "from fastapi import FastAPI\n"
                    "from pydantic import BaseModel\n"
                    "app = FastAPI()\n"
                    "class Item(BaseModel): name: str\n"
                    "@app.post('/items', status_code=201)\n"
                    "def create_item(it: Item): return {'name': it.name}\n"
                    "=== END FILE ===\n\n"
                    "=== FILE: static/index.html ===\n"
                    "<!doctype html><html><body>" + ("x" * 200) + "</body></html>\n"
                    "=== END FILE ===\n"
                ),
                tokens_in=40,
                tokens_out=30,
            )

    spec = ModelSpec("groq/test", "groq", 16000, "test")
    aliases = {k: ["groq/test"] for k in ("manager", "lead", "plan", "code", "qa", "triage", "fast", "review", "content")}
    router = ModelRouter([spec], aliases)
    lanes = {"groq": LaneConfig("groq", rpm=1000, tpm=1000000, concurrency=4)}
    gw = Gateway(router, lanes, StatusMismatchTestUpstream(), RealClock(), on_event=lambda t, p: None)

    run_events = []
    runner = OfficeRunner(
        "run_test_mismatch",
        "Build web items board with REST API and UI",
        gw,
        lambda r, t, p, **kw: run_events.append((t, p)),
    )
    res = await runner.run()
    assert res["state"] == "DONE", f"res={res} events={run_events}"
    assert counts["coder"] == 1, f"Coder should not be reworked when only QA test status assertion mismatched: {counts}"
    assert counts["qa_test"] == 2
    assert any(t == "task.rework" and p.get("task_id") == "T2" for t, p in run_events)
    assert all(n["status"] == "done" for n in runner.nodes)



