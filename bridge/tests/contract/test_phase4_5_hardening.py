"""Tests for Phases 4 & 5:
- WP-17: Sandbox env scrubbing & resource limits
- WP-18: OpenCode /internal/* hook endpoints (permission, audit, context, compaction, tool)
- WP-19: Declarative PolicyEngine & protected-path verification
- WP-22: FinOps OTel TelemetryCollector & /api/telemetry budget alerts
- WP-25: Static security check gate
"""
from __future__ import annotations
import subprocess
import sys
from pathlib import Path
from fastapi.testclient import TestClient

from deskmates_bridge.main import app
from deskmates_bridge.swarm import api as swarm_api
from deskmates_bridge.swarm.privacy.policy_engine import PolicyEngine
from deskmates_bridge.swarm.store.repo import SwarmRepository
from deskmates_bridge.swarm.verify.pipeline import VerificationPipeline, build_sandboxed_env
from deskmates_bridge.telemetry import TelemetryCollector

REPO_ROOT = Path(__file__).resolve().parents[3]


def test_wp19_policy_engine_and_l0_protection():
    pe = PolicyEngine()
    assert pe.is_protected_path(".env")
    assert pe.is_protected_path("keys/prod.pem")
    assert pe.evaluate(action="write", resource=".env", profile="turbo").effect == "forbid"
    assert pe.evaluate(action="shell", resource="rm -rf /", profile="turbo").effect == "forbid"
    assert pe.evaluate(action="shell", resource="git push origin main", profile="assist").effect == "ask"
    assert pe.evaluate(action="egress", resource="llm", data_class="R", is_hosted=True).effect == "forbid"
    assert pe.evaluate(action="read", resource="app.py", profile="strict").effect == "permit"

    vp = VerificationPipeline(policy_engine=pe)
    ok, err = vp.verify_l0("", [".env"], [".env"], patch_code="SECRET=123")
    assert not ok and "protected by policy" in (err or "")


def test_wp17_sandbox_env_scrubbing(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_dummy_secret_value")
    monkeypatch.setenv("BRIDGE_TOKEN", "secret_bridge_tok")
    env = build_sandboxed_env(scrub_env=True)
    assert "GROQ_API_KEY" not in env
    assert "BRIDGE_TOKEN" not in env


def test_wp18_internal_hooks_and_wp22_telemetry(tmp_path, monkeypatch, make_auth_headers):
    from deskmates_bridge.security import deps as sec_deps
    from deskmates_bridge.security.audit import AuditChain

    monkeypatch.setenv("BRIDGE_TOKEN", "wp-tok")
    repo = SwarmRepository(tmp_path / "wp18.db")
    repo.create_run("run_wp18", "office", 1, "free_with_redaction", ".")
    monkeypatch.setattr(swarm_api, "GLOBAL_REPO", repo)
    monkeypatch.setattr(sec_deps, "_DEFAULT_REPO", repo)
    monkeypatch.setattr(sec_deps, "_DEFAULT_AUDIT", AuditChain(repo))
    monkeypatch.setattr(swarm_api, "_LATEST_RUN_ID", "run_wp18")

    tc = TelemetryCollector(budget_cap_usd=0.01)
    monkeypatch.setattr(swarm_api, "GLOBAL_TELEMETRY", tc)
    tc.record_llm_span(run_id="run_wp18", model="groq/qwen/qwen3.8-27b", tokens_in=30000, tokens_out=10000, duration_ms=120.0)

    client = TestClient(app)
    svc_hdr = {"Authorization": "Bearer wp-tok"}
    admin_hdr = make_auth_headers("admin", uid="wp18-admin")

    # Policy forbid / permit via /internal/permission
    r_forbid = client.post("/internal/permission", headers=svc_hdr, json={"action": "write", "resource": ".env", "profile": "turbo"})
    assert r_forbid.status_code == 200 and r_forbid.json()["decision"] == "reject"

    r_permit = client.post("/internal/permission", headers=svc_hdr, json={"action": "read", "resource": "app.py", "profile": "strict"})
    assert r_permit.status_code == 200 and r_permit.json()["decision"] == "once"

    # Audit, context, compaction, tool hooks emit events to SQLite log
    assert client.post("/internal/audit", headers=svc_hdr, json={"run_id": "run_wp18", "agent_id": "W_backend_0", "rows": [{"file": "app.py", "hunks": [{"newStart": 1, "newLen": 5}]}]}).status_code == 200
    assert client.post("/internal/context", headers=svc_hdr, json={"run_id": "run_wp18", "agent_id": "W_backend_0", "stage": 2, "frac": 0.65}).status_code == 200
    assert client.post("/internal/compaction", headers=svc_hdr, json={"run_id": "run_wp18", "agent_id": "W_backend_0"}).status_code == 200
    assert client.post("/internal/tool", headers=svc_hdr, json={"run_id": "run_wp18", "agent_id": "W_backend_0", "kind": "test", "data": "pytest -q -> 3 passed"}).status_code == 200

    evs = repo.get_events("run_wp18")
    types = [e["type"] for e in evs]
    assert "file.edit" in types
    assert "context.stage_changed" in types
    assert "agent.break_start" in types
    assert "runtime.stream" in types

    # Telemetry & budget endpoint
    tel = client.get("/api/telemetry", headers=admin_hdr).json()
    assert tel["span_count"] == 1
    assert tel["budget_alert"] is True


def test_wp25_static_security_gate():
    proc = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "security_check.py")],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
