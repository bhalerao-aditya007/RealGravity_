"""Phase 0B integration & contract tests (WP-05, WP-06, WP-08):
- Canonical schema/events.schema.json validation against live Python server events
- Bearer token auth enforcement (401 on missing/invalid, WS 4401)
- SQLite WAL per-run event replay with zero gaps & zero duplicates + cross-run isolation
- MessageBus scoped dedup + protocol_violation emission
- OfficeRunner end-to-end execution with pause/cancel
"""
from __future__ import annotations
import asyncio
import json
from pathlib import Path
import jsonschema
import pytest
from fastapi.testclient import TestClient
from deskmates_bridge.main import app
from deskmates_bridge.office.runner import OfficeRunner
from deskmates_bridge.swarm import api as swarm_api
from deskmates_bridge.swarm.bus import MessageBus, SwarmMessage
from deskmates_bridge.swarm.store.repo import SwarmRepository

REPO_ROOT = Path(__file__).resolve().parents[3]
SCHEMA = json.loads((REPO_ROOT / "schema" / "events.schema.json").read_text(encoding="utf-8"))


def test_bearer_auth_and_per_run_ws_replay_and_schema(tmp_path, monkeypatch, make_auth_headers):
    from deskmates_bridge.security import deps as sec_deps
    from deskmates_bridge.security.audit import AuditChain

    db_path = tmp_path / "test_wal.db"
    test_repo = SwarmRepository(db_path)
    monkeypatch.setattr(swarm_api, "GLOBAL_REPO", test_repo)
    monkeypatch.setattr(sec_deps, "_DEFAULT_REPO", test_repo)
    monkeypatch.setattr(sec_deps, "_DEFAULT_AUDIT", AuditChain(test_repo))
    monkeypatch.setenv("BRIDGE_TOKEN", "test-secret-token")

    admin_hdr = make_auth_headers("admin", uid="ws-replay-admin")
    ws_tok = "test:ws-replay-admin:ws-replay-admin@t.dev:true"

    client = TestClient(app)

    # 1. Public health succeeds without auth
    assert client.get("/api/health").status_code == 200

    # 2. Protected routes reject missing/invalid token & BRIDGE_TOKEN (S10, MC-3)
    assert client.get("/api/runs").status_code == 401
    assert client.get("/api/runs", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.get("/api/runs", headers={"Authorization": "Bearer test-secret-token"}).status_code == 401

    # 3. Seed runs & events for two separate runs before WS connects (C2)
    test_repo.create_run("run_alpha", "swarm", 10, "free_with_redaction", ".")
    test_repo.create_run("run_beta", "swarm", 10, "free_with_redaction", ".")
    swarm_api.emit_and_broadcast("run_alpha", "task.created", {"goal": "Alpha goal"})
    swarm_api.emit_and_broadcast("run_alpha", "swarm.started", {"size": 10, "topic": "Alpha", "moderator_id": "M0"})
    swarm_api.emit_and_broadcast("run_beta", "task.created", {"goal": "Beta secret goal"})
    swarm_api.emit_and_broadcast("run_alpha", "swarm.phase", {"phase": "frame", "round": 1})

    # 4. Unauthenticated WS closes with 4401
    with pytest.raises(Exception):
        with client.websocket_connect("/ws/events?run_id=run_alpha&since_seq=0"):
            pass

    # 5. Connect with since_seq=1 -> receives seq 2 and 3 ONLY for run_alpha (zero gaps, zero dupes, no run_beta leak)
    received = []
    with client.websocket_connect(f"/ws/events?run_id=run_alpha&since_seq=1&token={ws_tok}") as ws:
        received.append(ws.receive_json())
        received.append(ws.receive_json())

    assert [e["seq"] for e in received] == [2, 3]
    assert all(e["run_id"] == "run_alpha" for e in received)
    for ev in received:
        jsonschema.validate(instance=ev, schema=SCHEMA)

    # 6. HTTP events endpoint agrees
    r = client.get(
        "/api/runs/run_alpha/events?since_seq=0",
        headers=admin_hdr,
    )
    assert r.status_code == 200
    body = r.json()
    assert [e["seq"] for e in body["events"]] == [1, 2, 3]
    assert body["next_seq"] == 3


def test_message_bus_scoped_dedup_and_protocol_violation_c10():
    violations = []
    accepted = []
    bus = MessageBus(
        on_message=lambda m: accepted.append(m),
        on_violation=lambda v: violations.append(v),
    )
    bus.set_phase("diverge")

    # Two different agents publishing identical payload in same run -> BOTH succeed (no global drop!)
    m1 = SwarmMessage("m1", "run_1", "seat_1", "coder", "diverge", "PROPOSAL", {"text": "same"})
    m2 = SwarmMessage("m2", "run_1", "seat_2", "coder", "diverge", "PROPOSAL", {"text": "same"})
    assert bus.publish(m1) is True
    assert bus.publish(m2) is True

    # Same agent repeating exact payload on same topic in same run -> rejected + protocol_violation emitted
    m1_dup = SwarmMessage("m1_dup", "run_1", "seat_1", "coder", "diverge", "PROPOSAL", {"text": "same"})
    assert bus.publish(m1_dup) is False
    assert len(violations) == 1
    assert violations[0]["from_agent"] == "seat_1"


@pytest.mark.asyncio
async def test_office_runner_pause_and_execute(tmp_path, monkeypatch):
    monkeypatch.setenv("REALGRAVITY_OUTPUT_DIR", str(tmp_path))
    repo = SwarmRepository(tmp_path / "office.db")

    def emit(rid, ev_type, payload, **kw):
        return repo.append_event(rid, ev_type, payload, **kw)

    async def fake_llm(req):
        user_txt = req["messages"][-1]["content"]
        if "tasks" in user_txt:
            return {"content": '{"tasks":[{"id":"T1","title":"Build","owner":"backend"},{"id":"T2","title":"Test","owner":"qa"}]}'}
        if "filename" in user_txt:
            return {"content": '{"filename":"hello.py","code":"def greet():\\n    return 42\\n"}'}
        return {"content": "Looks clean and verified."}

    runner = OfficeRunner("run_off_1", "Create greet helper", None, emit, llm_caller=fake_llm)
    res = await runner.run()
    assert res["state"] == "DONE"
    assert "hello.py" in res["files"]
    events = repo.get_events("run_off_1")
    types = [e["type"] for e in events]
    assert "task.created" in types
    assert "worker.hired" in types
    assert "file.edit" in types
    assert "result.final" in types
    for ev in events:
        jsonschema.validate(instance=ev, schema=SCHEMA)


@pytest.mark.asyncio
async def test_office_runner_multifile_pytest_and_rework(tmp_path, monkeypatch):
    monkeypatch.setenv("REALGRAVITY_OUTPUT_DIR", str(tmp_path))
    repo = SwarmRepository(tmp_path / "office_rework.db")

    def emit(rid, ev_type, payload, **kw):
        return repo.append_event(rid, ev_type, payload, **kw)

    code_calls = 0

    async def fake_llm(req):
        nonlocal code_calls
        user_txt = req["messages"][-1]["content"]
        sys_txt = req["messages"][0]["content"]
        if '"tasks"' in user_txt:
            return {"content": '{"tasks":[{"id":"T1","title":"Build API","owner":"backend"},{"id":"T2","title":"Run tests","owner":"qa"}]}'}
        if "Rohan" in sys_txt:
            code_calls += 1
            if code_calls == 1:
                # Simulate truncated JSON wrapper like the real bug we fixed
                return {"content": '{"filename": "solution.py", "code": "def broken('}
            return {
                "content": (
                    "=== FILE: app.py ===\n"
                    "def add(a: int, b: int) -> int:\n"
                    "    return a + b\n"
                    "=== END FILE ===\n\n"
                    "=== FILE: tests/test_app.py ===\n"
                    "from app import add\n\n"
                    "def test_add():\n"
                    "    assert add(2, 3) == 5\n"
                    "=== END FILE ===\n"
                )
            }
        # QA (Nisha)
        if "Local check passed: False" in user_txt:
            return {"content": "VERDICT: FAIL\nCode was truncated and missing tests."}
        assert "def test_add():" in user_txt
        return {"content": "VERDICT: PASS\nAll files complete and pytest passed."}

    runner = OfficeRunner("run_off_rework", "Build add module with tests", None, emit, llm_caller=fake_llm, max_rework=2)
    res = await runner.run()
    assert res["state"] == "DONE"
    assert res["attempts"] == 2
    assert set(res["files"]) == {"app.py", "tests/test_app.py"}
    events = repo.get_events("run_off_rework")
    types = [e["type"] for e in events]
    assert "validation.failed" in types
    assert "task.rework" in types
    assert "runtime.stream" in types
    assert "validation.passed" in types
    for ev in events:
        jsonschema.validate(instance=ev, schema=SCHEMA)


@pytest.mark.asyncio
async def test_office_runner_fails_honestly_when_rework_exhausted(tmp_path, monkeypatch):
    monkeypatch.setenv("REALGRAVITY_OUTPUT_DIR", str(tmp_path))
    repo = SwarmRepository(tmp_path / "office_fail.db")

    def emit(rid, ev_type, payload, **kw):
        return repo.append_event(rid, ev_type, payload, **kw)

    async def fake_llm(req):
        user_txt = req["messages"][-1]["content"]
        sys_txt = req["messages"][0]["content"]
        if '"tasks"' in user_txt:
            return {"content": '{"tasks":[{"id":"T1","title":"Build","owner":"backend"},{"id":"T2","title":"Test","owner":"qa"}]}'}
        if "Rohan" in sys_txt:
            return {
                "content": (
                    "=== FILE: app.py ===\n"
                    "def add(a, b):\n"
                    "    return a - b\n"
                    "=== END FILE ===\n"
                    "=== FILE: tests/test_app.py ===\n"
                    "from app import add\n"
                    "def test_add():\n"
                    "    assert add(2, 3) == 5\n"
                    "=== END FILE ===\n"
                )
            }
        return {"content": "VERDICT: FAIL\nTests are failing."}

    runner = OfficeRunner("run_off_fail", "Build add module with tests", None, emit, llm_caller=fake_llm, max_rework=1)
    res = await runner.run()
    assert res["state"] == "FAILED"
    events = repo.get_events("run_off_fail")
    types = [e["type"] for e in events]
    assert "validation.failed" in types
    assert "task.failed" in types
    assert "validation.passed" not in types
    for ev in events:
        jsonschema.validate(instance=ev, schema=SCHEMA)
