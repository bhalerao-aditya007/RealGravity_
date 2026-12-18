from __future__ import annotations

from app.models import Workspace


def build_invite_notification(workspace: Workspace, user_id: str) -> dict[str, str]:
    return {
        "to": user_id,
        "subject": f"Invitation to workspace {workspace.name} ({workspace.slug})",
        "workspace_id": workspace.workspace_id,
    }
