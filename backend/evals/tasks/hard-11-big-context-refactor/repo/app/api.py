from __future__ import annotations

from typing import Any

from app.errors import AccountError, AccountNotFoundError
from app.serializers import serialize_account
from app.service import AccountService


class AccountAPI:
    def __init__(self, service: AccountService) -> None:
        self.service = service

    def handle(self, method: str, path: str, body: dict[str, Any] | None) -> tuple[int, dict[str, Any]]:
        parts = [p for p in path.strip("/").split("/") if p]
        payload = body or {}
        try:
            if method == "POST" and parts == ["accounts"]:
                acc = self.service.create_account(
                    name=payload["name"],
                    owner_id=payload["owner_id"],
                    tier=payload.get("tier", "free"),
                )
                return 201, serialize_account(acc)
            if method == "GET" and len(parts) == 2 and parts[0] == "accounts":
                acc = self.service.get_account(parts[1])
                return 200, serialize_account(acc)
            if method == "POST" and len(parts) == 3 and parts[0] == "accounts" and parts[2] == "invite":
                self.service.invite_member(
                    parts[1],
                    payload["user_id"],
                    payload["role"],
                    payload["actor_id"],
                )
                return 200, {"status": "invited", "account_id": parts[1]}
            return 404, {"error": "not_found"}
        except AccountNotFoundError as exc:
            return 404, {"error": str(exc)}
        except (AccountError, KeyError, ValueError) as exc:
            return 400, {"error": str(exc)}
