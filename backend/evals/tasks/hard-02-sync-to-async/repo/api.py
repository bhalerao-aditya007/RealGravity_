"""API layer (synchronous stub)."""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

from service import ItemService


class ServiceAPI:
    def __init__(self, service: Optional[ItemService] = None) -> None:
        self.service = service if service is not None else ItemService()

    def handle(self, request: Dict[str, Any]) -> Dict[str, Any]:
        action = request.get("action")
        if action == "health":
            return {"ok": True, "data": {"status": "ok"}}
        if action == "get":
            if "key" not in request:
                return {"ok": False, "error": "missing key"}
            return {"ok": True, "data": self.service.get_item(str(request["key"]))}
        if action == "put":
            if "key" not in request or "value" not in request:
                return {"ok": False, "error": "missing key or value"}
            return {"ok": True, "data": self.service.put_item(str(request["key"]), request["value"])}
        if action == "delete":
            if "key" not in request:
                return {"ok": False, "error": "missing key"}
            return {"ok": True, "data": self.service.delete_item(str(request["key"]))}
        if action == "batch_get":
            keys = request.get("keys")
            if not isinstance(keys, list):
                return {"ok": False, "error": "missing keys list"}
            return {"ok": True, "data": self.service.batch_get([str(k) for k in keys])}
        if action == "search":
            return {"ok": True, "data": self.service.search(str(request.get("prefix", "")))}
        return {"ok": False, "error": f"unknown action: {action}"}

    def handle_many(self, requests: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
        return [self.handle(r) for r in requests]
