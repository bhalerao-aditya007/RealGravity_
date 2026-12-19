"""RBAC matrix, ownership, service auth, last-admin guard & WS auth tests (MC-3 §11)."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from deskmates_bridge.main import app
from deskmates_bridge.swarm import api as swarm_api


@pytest.fixture
def client():
    return TestClient(app)


def test_anonymous_and_bridge_token_rejected_on_human_routes(client: TestClient):
    # Anonymous
    assert client.get("/api/runs").status_code == 401
    # BRIDGE_TOKEN MUST NOT work on human endpoints
    tok = swarm_api._SETTINGS.bridge_token
    r = client.get("/api/runs", headers={"Authorization": f"Bearer {tok}"})
    assert r.status_code == 401


def test_internal_endpoints_require_service_token(client: TestClient, make_auth_headers):
    assert client.post("/internal/permission", json={"action": "read"}).status_code == 401
    # Firebase token must NOT unlock service endpoints
    assert client.post("/internal/permission", json={"action": "read"}, headers=make_auth_headers("admin")).status_code == 401
    svc_tok = swarm_api._SETTINGS.bridge_token
    r = client.post("/internal/context", json={"agent_id": "W0", "stage": 1, "frac": 0.3}, headers={"Authorization": f"Bearer {svc_tok}"})
    assert r.status_code == 200


def test_rbac_matrix_and_ownership(client: TestClient, make_auth_headers):
    dev_a = make_auth_headers("developer", uid="dev-a")
    dev_b = make_auth_headers("developer", uid="dev-b")
    reviewer = make_auth_headers("reviewer", uid="rev-1")
    admin = make_auth_headers("admin", uid="adm-1")

    swarm_api.GLOBAL_REPO.create_run(
        run_id="run_dev_a", mode="office", n=1, privacy_mode="free_with_redaction",
        root_path=".", task_kind="build", owner_uid="dev-a",
    )

    # Ownership: dev-a can view own run; dev-b gets 403; reviewer & admin get 200
    assert client.get("/api/tasks/run_dev_a", headers=dev_a).status_code == 200
    r_b = client.get("/api/tasks/run_dev_a", headers=dev_b)
    assert r_b.status_code == 403
    assert r_b.json()["detail"]["required"] == "run:view:any"
    assert client.get("/api/tasks/run_dev_a", headers=reviewer).status_code == 200
    assert client.get("/api/tasks/run_dev_a", headers=admin).status_code == 200

    # Plan approval: developer gets 403, reviewer & admin succeed
    r_dev_approve = client.post("/api/runs/run_dev_a/plan/approve", json={"approved": True}, headers=dev_a)
    assert r_dev_approve.status_code == 403
    assert r_dev_approve.json()["detail"]["required"] == "plan:approve"
    assert client.post("/api/runs/run_dev_a/plan/approve", json={"approved": True}, headers=reviewer).status_code == 200

    # Reviewer cannot create runs
    assert client.post("/api/runs", json={"goal": "test"}, headers=reviewer).status_code == 403

    # Config writes & audit are admin-only
    assert client.patch("/api/config", json={"speed_factor": 2}, headers=dev_a).status_code == 403
    assert client.patch("/api/config", json={"speed_factor": 2}, headers=reviewer).status_code == 403
    assert client.patch("/api/config", json={"speed_factor": 2}, headers=admin).status_code == 200
    assert client.get("/api/audit", headers=dev_a).status_code == 403
    assert client.get("/api/audit", headers=reviewer).status_code == 403
    assert client.get("/api/audit/verify", headers=admin).status_code == 200


def test_last_admin_guard(client: TestClient, make_auth_headers):
    # Ensure a single active admin
    for u in swarm_api.GLOBAL_REPO.list_users():
        if u["role"] == "admin":
            swarm_api.GLOBAL_REPO.set_user_role(u["uid"], "developer")
    admin = make_auth_headers("admin", uid="sole-admin")
    assert client.patch("/api/admin/users/sole-admin", json={"role": "developer"}, headers=admin).status_code == 409
    assert client.patch("/api/admin/users/sole-admin", json={"disabled": True}, headers=admin).status_code == 409


def test_ws_auth_and_per_message_role_check(client: TestClient, make_auth_headers):
    _dev_a = make_auth_headers("developer", uid="ws-dev-a")
    _dev_b = make_auth_headers("developer", uid="ws-dev-b")
    swarm_api.GLOBAL_REPO.create_run(
        run_id="run_ws_a", mode="office", n=1, privacy_mode="free_with_redaction",
        root_path=".", task_kind="build", owner_uid="ws-dev-a",
    )
    # Invalid token -> close 4401
    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect("/ws/events?run_id=run_ws_a&token=bad"):
            pass
    assert exc.value.code == 4401

    # Wrong owner -> close 4403
    with pytest.raises(WebSocketDisconnect) as exc2:
        with client.websocket_connect("/ws/events?run_id=run_ws_a&token=test:ws-dev-b:ws-dev-b@t.dev:true"):
            pass
    assert exc2.value.code == 4403

    # Owner connects, but sending reviewer-only `run.control` returns error code 403
    with client.websocket_connect("/ws/events?run_id=run_ws_a&token=test:ws-dev-a:ws-dev-a@t.dev:true") as ws:
        ws.send_json({"type": "run.control", "action": "merge_branch", "branch": "agent/run_ws_a"})
        msg = ws.receive_json()
        assert msg["type"] == "error" and msg["code"] == 403
