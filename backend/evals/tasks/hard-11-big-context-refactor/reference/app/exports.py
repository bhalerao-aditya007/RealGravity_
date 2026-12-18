from __future__ import annotations

from app.models import Workspace


def export_workspace_summary(workspace: Workspace) -> dict[str, object]:
    return {
        "workspace_id": workspace.workspace_id,
        "name": workspace.name,
        "slug": workspace.slug,
        "tier": workspace.tier,
    }
