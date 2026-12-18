"""Async service layer with sync wrappers (reference solution)."""
from __future__ import annotations

import asyncio
from typing import Any, Dict, List, Optional, Sequence

from cache import AsyncTTLCache
from repo import ItemRepo
from utils import compute_digest, run_sync


class ItemService:
    def __init__(
        self,
        repo: Optional[ItemRepo] = None,
        cache: Optional[AsyncTTLCache] = None,
        max_concurrency: int = 8,
    ) -> None:
        self.repo = repo if repo is not None else ItemRepo()
        self.cache = cache if cache is not None else AsyncTTLCache()
        self.max_concurrency = max(1, int(max_concurrency))

    async def aget_item(self, key: str) -> Optional[Dict[str, Any]]:
        async def _load() -> Optional[Dict[str, Any]]:
            return await self.repo.aget(key)

        return await self.cache.aget_or_load(key, _load)

    async def aput_item(self, key: str, value: Any) -> Dict[str, Any]:
        digest = await compute_digest(value)
        rec = await self.repo.aput(key, {"data": value, "digest": digest})
        await self.cache.aset(key, rec)
        return rec

    async def adelete_item(self, key: str) -> bool:
        deleted = await self.repo.adelete(key)
        await self.cache.adelete(key)
        return deleted

    async def abatch_get(self, keys: Sequence[str]) -> Dict[str, Optional[Dict[str, Any]]]:
        sem = asyncio.Semaphore(self.max_concurrency)
        key_list = list(keys)

        async def _fetch(k: str) -> Optional[Dict[str, Any]]:
            async with sem:
                return await self.aget_item(k)

        values = await asyncio.gather(*(_fetch(k) for k in key_list))
        return dict(zip(key_list, values))

    async def asearch(self, prefix: str = "") -> List[str]:
        return await self.repo.alist(prefix)

    # Sync wrappers (safe both outside and inside a running event loop)
    def get_item(self, key: str) -> Optional[Dict[str, Any]]:
        return run_sync(self.aget_item(key))

    def put_item(self, key: str, value: Any) -> Dict[str, Any]:
        return run_sync(self.aput_item(key, value))

    def delete_item(self, key: str) -> bool:
        return run_sync(self.adelete_item(key))

    def batch_get(self, keys: Sequence[str]) -> Dict[str, Optional[Dict[str, Any]]]:
        return run_sync(self.abatch_get(keys))

    def search(self, prefix: str = "") -> List[str]:
        return run_sync(self.asearch(prefix))
