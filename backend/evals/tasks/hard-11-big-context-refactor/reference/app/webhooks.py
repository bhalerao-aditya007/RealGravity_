from __future__ import annotations

from app.models import Workspace


def build_webhook_payload(event_type: str, workspace: Workspace) -> dict[str, str]:
    return {
        "event": event_type,
        "workspace_id": workspace.workspace_id,
        "slug": workspace.slug,
        "tier": workspace.tier,
    }
