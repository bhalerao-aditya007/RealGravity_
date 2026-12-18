from __future__ import annotations

import uuid

from app.audit import AuditLog
from app.billing import check_member_quota
from app.enums import Role, WorkspaceStatus
from app.errors import (
    PermissionDeniedError,
    QuotaExceededError,
    WorkspaceError,
    WorkspaceNotFoundError,
)
from app.models import Workspace
from app.permissions import check_permission
from app.store import WorkspaceStore


class WorkspaceService:
    def __init__(self, store: WorkspaceStore, audit: AuditLog) -> None:
        self.store = store
        self.audit = audit

    def create_workspace(self, name: str, slug: str, owner_id: str, tier: str = "free") -> Workspace:
        ws_id = f"ws_{uuid.uuid4().hex[:8]}"
        workspace = Workspace(workspace_id=ws_id, name=name, slug=slug, owner_id=owner_id, tier=tier)
        self.store.create_workspace(workspace)
        self.store.add_member(ws_id, owner_id, Role.OWNER.value)
        self.audit.record(ws_id, "workspace.created", owner_id)
        return workspace

    def get_workspace(self, workspace_id: str) -> Workspace:
        workspace = self.store.get_workspace(workspace_id)
        if workspace is None:
            raise WorkspaceNotFoundError(workspace_id)
        return workspace

    def set_status(self, workspace_id: str, status: WorkspaceStatus, actor_id: str) -> Workspace:
        workspace = self.get_workspace(workspace_id)
        workspace.status = status
        self.store.update_workspace(workspace)
        self.audit.record(workspace_id, "workspace.status_changed", actor_id, {"status": status.value})
        return workspace

    def invite_member(self, workspace_id: str, user_id: str, role: Role | str, actor_id: str) -> None:
        workspace = self.get_workspace(workspace_id)
        if workspace.status != WorkspaceStatus.ACTIVE:
            raise WorkspaceError(f"Workspace {workspace_id} is not active")
        actor_role = self.store.get_member_role(workspace_id, actor_id)
        if actor_role is None or not check_permission(workspace_id, actor_role, "member:invite"):
            raise PermissionDeniedError(f"{actor_id} cannot invite to {workspace_id}")
        current = len(self.store.list_members(workspace_id))
        if not check_member_quota(workspace, current):
            raise QuotaExceededError(f"Quota exceeded for {workspace_id}")
        role_val = role.value if isinstance(role, Role) else role
        self.store.add_member(workspace_id, user_id, role_val)
        self.audit.record(workspace_id, "workspace.member_invited", actor_id, {"user_id": user_id})

    def transfer_ownership(self, workspace_id: str, new_owner_id: str, actor_id: str) -> Workspace:
        workspace = self.get_workspace(workspace_id)
        if actor_id != workspace.owner_id:
            raise PermissionDeniedError("Only the current owner can transfer ownership")
        if self.store.get_member_role(workspace_id, new_owner_id) is None:
            raise WorkspaceError(f"{new_owner_id} is not a member of {workspace_id}")
        old_owner_id = workspace.owner_id
        self.store.add_member(workspace_id, old_owner_id, Role.ADMIN.value)
        self.store.add_member(workspace_id, new_owner_id, Role.OWNER.value)
        workspace.owner_id = new_owner_id
        self.store.update_workspace(workspace)
        self.audit.record(
            workspace_id,
            "workspace.ownership_transferred",
            actor_id,
            {"from_owner": old_owner_id, "to_owner": new_owner_id},
        )
        return workspace
