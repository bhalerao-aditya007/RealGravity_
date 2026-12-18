# RG_CANARY_HARD11_3f9e8a1b2c7d4e60
from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent
ALLOWLIST = {
    "CHANGELOG.md",
    "docs/migrations.md",
    "test_hidden_eval.py",
}
SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache"}
OLD_TERM_RE = re.compile(r"\baccounts?\b", re.IGNORECASE)


def test_no_residual_old_term_outside_allowlist():
    hits: list[str] = []
    for path in sorted(ROOT.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(ROOT).as_posix()
        if rel in ALLOWLIST:
            continue
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            if OLD_TERM_RE.search(line):
                hits.append(f"{rel}:{lineno}: {line.strip()[:80]}")
    assert not hits, "Found residual old term outside allowlist:\n" + "\n".join(hits[:25])


def test_allowlist_files_preserved():
    assert (ROOT / "CHANGELOG.md").is_file()
    assert (ROOT / "docs/migrations.md").is_file()


def test_config_files_valid_and_renamed():
    settings = yaml.safe_load((ROOT / "config/settings.yaml").read_text(encoding="utf-8"))
    assert "workspace" in settings
    assert "default_tier" in settings["workspace"]

    quotas = json.loads((ROOT / "config/quotas.json").read_text(encoding="utf-8"))
    assert "tiers" in quotas
    assert quotas["tiers"]["free"]["max_members"] == 5
    assert quotas["tiers"]["pro"]["max_members"] == 25
    assert quotas["tiers"]["enterprise"]["max_members"] == 250

    roles = tomllib.loads((ROOT / "config/roles.toml").read_text(encoding="utf-8"))
    assert "workspace_roles" in roles
    assert "billing_admin" in roles["workspace_roles"]["billing_managers"]


def test_logic_1_models_slug_and_tier_defaults():
    from app.models import Workspace
    from app.enums import WorkspaceStatus

    ws = Workspace(workspace_id="w1", name="Acme", slug="  My_Cool  Team  ", owner_id="u1", tier="pro")
    assert ws.slug == "my-cool-team"
    assert ws.max_members == 25
    assert ws.status == WorkspaceStatus.ACTIVE

    ws_free = Workspace(workspace_id="w2", name="Free", slug="free-ws", owner_id="u1")
    assert ws_free.max_members == 5

    ws_ent = Workspace(workspace_id="w3", name="Ent", slug="ent-ws", owner_id="u1", tier="enterprise")
    assert ws_ent.max_members == 250

    with pytest.raises(ValueError):
        Workspace(workspace_id="w4", name="Bad", slug="   ---  ", owner_id="u1")

    with pytest.raises(ValueError):
        Workspace(workspace_id="w5", name="BadTier", slug="bad-tier", owner_id="u1", tier="ultra")


def test_logic_2_store_unique_slug_and_cascade_delete():
    from app.errors import DuplicateSlugError
    from app.models import Workspace
    from app.store import WorkspaceStore

    store = WorkspaceStore()
    ws1 = Workspace(workspace_id="w1", name="One", slug="alpha", owner_id="u1")
    store.create_workspace(ws1)
    store.add_member("w1", "u1", "owner")
    store.add_member("w1", "u2", "member")

    ws2 = Workspace(workspace_id="w2", name="Two", slug="alpha", owner_id="u2")
    with pytest.raises(DuplicateSlugError):
        store.create_workspace(ws2)

    store.delete_workspace("w1")
    assert store.get_workspace("w1") is None
    assert store.list_members("w1") == []


def test_logic_3_service_active_invite_and_transfer_ownership():
    from app.audit import AuditLog
    from app.enums import Role, WorkspaceStatus
    from app.errors import WorkspaceError
    from app.service import WorkspaceService
    from app.store import WorkspaceStore

    store = WorkspaceStore()
    audit = AuditLog()
    svc = WorkspaceService(store=store, audit=audit)

    ws = svc.create_workspace(name="Core", slug="Core Team", owner_id="u1", tier="pro")
    assert ws.slug == "core-team"

    svc.invite_member(ws.workspace_id, "u2", Role.MEMBER, actor_id="u1")
    assert store.get_member_role(ws.workspace_id, "u2") == Role.MEMBER.value

    # Ownership transfer: non-owner denied, non-member denied, valid transfer succeeds
    with pytest.raises(WorkspaceError):
        svc.transfer_ownership(ws.workspace_id, "u2", actor_id="u2")
    with pytest.raises(WorkspaceError):
        svc.transfer_ownership(ws.workspace_id, "stranger", actor_id="u1")

    updated = svc.transfer_ownership(ws.workspace_id, "u2", actor_id="u1")
    assert updated.owner_id == "u2"
    assert store.get_member_role(ws.workspace_id, "u2") == Role.OWNER.value
    assert store.get_member_role(ws.workspace_id, "u1") == Role.ADMIN.value
    assert any(e.event_type == "workspace.ownership_transferred" for e in audit.events)

    # Suspended workspace rejects invites
    svc.set_status(ws.workspace_id, WorkspaceStatus.SUSPENDED, actor_id="u2")
    with pytest.raises(WorkspaceError):
        svc.invite_member(ws.workspace_id, "u3", Role.MEMBER, actor_id="u2")


def test_logic_4_billing_quota_and_prorated_charge():
    from app.billing import check_member_quota, prorated_charge
    from app.models import Workspace

    ws = Workspace(workspace_id="w1", name="Free", slug="free-co", owner_id="u1", tier="free")
    assert check_member_quota(ws, current_count=4) is True
    assert check_member_quota(ws, current_count=5) is False

    # free (0) -> pro (4900) for 15/30 days = 2450
    assert prorated_charge(ws, "pro", days_remaining=15, cycle_days=30) == 2450
    # pro (4900) -> enterprise (19900) for 10/30 days = 5000
    ws_pro = Workspace(workspace_id="w2", name="Pro", slug="pro-co", owner_id="u1", tier="pro")
    assert prorated_charge(ws_pro, "enterprise", days_remaining=10, cycle_days=30) == 5000
    # Downgrade, same tier, zero/negative days -> 0
    assert prorated_charge(ws_pro, "free", days_remaining=15, cycle_days=30) == 0
    assert prorated_charge(ws_pro, "pro", days_remaining=15, cycle_days=30) == 0
    assert prorated_charge(ws_pro, "enterprise", days_remaining=0, cycle_days=30) == 0

    with pytest.raises(ValueError):
        prorated_charge(ws, "invalid", days_remaining=10, cycle_days=30)
    with pytest.raises(ValueError):
        prorated_charge(ws, "pro", days_remaining=10, cycle_days=0)


def test_logic_5_permissions_billing_admin():
    from app.enums import Role
    from app.permissions import can_manage_billing, check_permission

    assert can_manage_billing(Role.OWNER) is True
    assert can_manage_billing(Role.BILLING_ADMIN) is True
    assert can_manage_billing("billing_admin") is True
    assert can_manage_billing(Role.ADMIN) is False
    assert can_manage_billing(Role.MEMBER) is False
    assert can_manage_billing(Role.VIEWER) is False
    assert check_permission(workspace_id="w1", role=Role.BILLING_ADMIN, action="billing:read") is True


def test_logic_6_audit_validation_and_events():
    from app.audit import AuditLog

    log = AuditLog()
    evt = log.record(workspace_id="w1", event_type="workspace.created", actor_id="u1")
    assert evt.workspace_id == "w1"
    assert evt.event_type == "workspace.created"

    with pytest.raises(ValueError):
        log.record(workspace_id="w1", event_type="workspace.created", actor_id="")
    with pytest.raises(ValueError):
        log.record(workspace_id="w1", event_type="workspace.created", actor_id="   ")


def test_logic_7_api_routes_and_payloads():
    from app.api import WorkspaceAPI
    from app.audit import AuditLog
    from app.service import WorkspaceService
    from app.store import WorkspaceStore

    api = WorkspaceAPI(WorkspaceService(WorkspaceStore(), AuditLog()))

    # Old route removed
    status, _ = api.handle("GET", "/accounts/w1", None)
    assert status == 404

    status, created = api.handle("POST", "/workspaces", {"name": "Beta", "slug": "Beta Corp", "owner_id": "u1", "tier": "pro"})
    assert status == 201
    ws_id = created["workspace_id"]
    assert created["slug"] == "beta-corp"
    assert "account_id" not in created

    status, fetched = api.handle("GET", f"/workspaces/{ws_id}", None)
    assert status == 200
    assert fetched["workspace_id"] == ws_id

    status, _ = api.handle("POST", f"/workspaces/{ws_id}/invite", {"user_id": "u2", "role": "member", "actor_id": "u1"})
    assert status == 200

    status, transferred = api.handle("POST", f"/workspaces/{ws_id}/transfer", {"new_owner_id": "u2", "actor_id": "u1"})
    assert status == 200
    assert transferred["owner_id"] == "u2"

    status, billing = api.handle("GET", f"/workspaces/{ws_id}/billing", None)
    assert status == 200
    assert billing["workspace_id"] == ws_id
    assert billing["tier"] == "pro"
    assert billing["monthly_price_cents"] == 4900
    assert billing["max_members"] == 25
    assert billing["member_count"] == 2


def test_supporting_modules_integration():
    from app.exports import export_workspace_summary
    from app.models import Workspace
    from app.notifications import build_invite_notification
    from app.search import search_workspaces
    from app.serializers import serialize_workspace
    from app.webhooks import build_webhook_payload

    ws = Workspace(workspace_id="w9", name="Delta", slug="delta", owner_id="u1", tier="pro")
    data = serialize_workspace(ws)
    assert data["workspace_id"] == "w9"
    assert "workspace_id" in build_webhook_payload("workspace.created", ws)
    assert "delta" in build_invite_notification(ws, "u2")["subject"].lower()
    assert export_workspace_summary(ws)["workspace_id"] == "w9"
    assert len(search_workspaces([ws], "delt")) == 1
