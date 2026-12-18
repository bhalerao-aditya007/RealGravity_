from app.audit import AuditLog
from app.enums import Role
from app.service import WorkspaceService
from app.store import WorkspaceStore


def test_service_invite_and_transfer():
    svc = WorkspaceService(WorkspaceStore(), AuditLog())
    ws = svc.create_workspace("Acme", "acme", "u1")
    svc.invite_member(ws.workspace_id, "u2", Role.MEMBER, actor_id="u1")
    svc.transfer_ownership(ws.workspace_id, "u2", actor_id="u1")
    assert ws.owner_id == "u2"
