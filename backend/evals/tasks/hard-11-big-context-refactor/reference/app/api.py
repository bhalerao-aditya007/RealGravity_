from __future__ import annotations

from typing import Any

from app.billing import get_monthly_price_cents
from app.errors import WorkspaceError, WorkspaceNotFoundError
from app.serializers import serialize_workspace
from app.service import WorkspaceService


class WorkspaceAPI:
    def __init__(self, service: WorkspaceService) -> None:
        self.service = service

    def handle(self, method: str, path: str, body: dict[str, Any] | None) -> tuple[int, dict[str, Any]]:
        parts = [p for p in path.strip("/").split("/") if p]
        payload = body or {}
        try:
            if method == "POST" and parts == ["workspaces"]:
                ws = self.service.create_workspace(
                    name=payload["name"],
                    slug=payload["slug"],
                    owner_id=payload["owner_id"],
                    tier=payload.get("tier", "free"),
                )
                return 201, serialize_workspace(ws)
            if method == "GET" and len(parts) == 2 and parts[0] == "workspaces":
                ws = self.service.get_workspace(parts[1])
                return 200, serialize_workspace(ws)
            if method == "POST" and len(parts) == 3 and parts[0] == "workspaces" and parts[2] == "invite":
                self.service.invite_member(
                    parts[1],
                    payload["user_id"],
                    payload["role"],
                    payload["actor_id"],
                )
                return 200, {"status": "invited", "workspace_id": parts[1]}
            if method == "POST" and len(parts) == 3 and parts[0] == "workspaces" and parts[2] == "transfer":
                ws = self.service.transfer_ownership(
                    parts[1],
                    payload["new_owner_id"],
                    payload["actor_id"],
                )
                return 200, serialize_workspace(ws)
            if method == "GET" and len(parts) == 3 and parts[0] == "workspaces" and parts[2] == "billing":
                ws = self.service.get_workspace(parts[1])
                member_count = len(self.service.store.list_members(ws.workspace_id))
                return 200, {
                    "workspace_id": ws.workspace_id,
                    "tier": ws.tier,
                    "monthly_price_cents": get_monthly_price_cents(ws),
                    "max_members": ws.max_members,
                    "member_count": member_count,
                }
            return 404, {"error": "not_found"}
        except WorkspaceNotFoundError as exc:
            return 404, {"error": str(exc)}
        except (WorkspaceError, KeyError, ValueError) as exc:
            return 400, {"error": str(exc)}
