from __future__ import annotations

from app.models import Workspace


def serialize_workspace(workspace: Workspace) -> dict[str, object]:
    return {
        "workspace_id": workspace.workspace_id,
        "name": workspace.name,
        "slug": workspace.slug,
        "owner_id": workspace.owner_id,
        "tier": workspace.tier,
        "status": workspace.status.value,
        "max_members": workspace.max_members,
    }
