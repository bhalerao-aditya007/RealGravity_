"""Async API layer with sync wrappers (reference solution)."""
from __future__ import annotations

import asyncio
from typing import Any, Dict, List, Optional, Sequence

from service import ItemService
from utils import run_sync


class ServiceAPI:
    def __init__(self, service: Optional[ItemService] = None) -> None:
        self.service = service if service is not None else ItemService()

    async def ahandle(self, request: Dict[str, Any]) -> Dict[str, Any]:
        action = request.get("action")
        if action == "health":
            return {"ok": True, "data": {"status": "ok"}}
        if action == "get":
            if "key" not in request:
                return {"ok": False, "error": "missing key"}
            return {"ok": True, "data": await self.service.aget_item(str(request["key"]))}
        if action == "put":
            if "key" not in request or "value" not in request:
                return {"ok": False, "error": "missing key or value"}
            return {"ok": True, "data": await self.service.aput_item(str(request["key"]), request["value"])}
        if action == "delete":
            if "key" not in request:
                return {"ok": False, "error": "missing key"}
            return {"ok": True, "data": await self.service.adelete_item(str(request["key"]))}
        if action == "batch_get":
            keys = request.get("keys")
            if not isinstance(keys, list):
                return {"ok": False, "error": "missing keys list"}
            return {"ok": True, "data": await self.service.abatch_get([str(k) for k in keys])}
        if action == "search":
            return {"ok": True, "data": await self.service.asearch(str(request.get("prefix", "")))}
        return {"ok": False, "error": f"unknown action: {action}"}

    async def ahandle_many(self, requests: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
        return list(await asyncio.gather(*(self.ahandle(r) for r in requests)))

    # Sync wrappers
    def handle(self, request: Dict[str, Any]) -> Dict[str, Any]:
        return run_sync(self.ahandle(request))

    def handle_many(self, requests: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
        return run_sync(self.ahandle_many(requests))
