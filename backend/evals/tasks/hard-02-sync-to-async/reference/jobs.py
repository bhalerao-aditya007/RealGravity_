"""Async background job runner with sync wrappers (reference solution)."""
from __future__ import annotations

import asyncio
from typing import Any, Awaitable, Callable, Dict, Sequence, Tuple

from service import ItemService
from utils import run_sync


class JobRunner:
    def __init__(self, service: ItemService, concurrency: int = 4) -> None:
        self.service = service
        self.concurrency = max(1, int(concurrency))

    async def arun_all(
        self,
        jobs: Sequence[Tuple[str, Callable[[], Awaitable[Any]]]],
    ) -> Dict[str, Dict[str, Any]]:
        sem = asyncio.Semaphore(self.concurrency)
        results: Dict[str, Dict[str, Any]] = {}

        async def _run_one(name: str, fn: Callable[[], Awaitable[Any]]) -> None:
            async with sem:
                try:
                    res = fn()
                    if asyncio.iscoroutine(res) or isinstance(res, Awaitable):
                        res = await res
                    results[name] = {"ok": True, "result": res}
                except Exception as exc:
                    results[name] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

        await asyncio.gather(*(_run_one(name, fn) for name, fn in jobs))
        return results

    async def awarm_cache(self, keys: Sequence[str]) -> Dict[str, bool]:
        sem = asyncio.Semaphore(self.concurrency)
        key_list = list(keys)

        async def _warm_one(key: str) -> bool:
            async with sem:
                return (await self.service.aget_item(key)) is not None

        flags = await asyncio.gather(*(_warm_one(k) for k in key_list))
        return dict(zip(key_list, flags))

    # Sync wrappers
    def run_all(
        self,
        jobs: Sequence[Tuple[str, Callable[[], Awaitable[Any]]]],
    ) -> Dict[str, Dict[str, Any]]:
        return run_sync(self.arun_all(jobs))

    def warm_cache(self, keys: Sequence[str]) -> Dict[str, bool]:
        return run_sync(self.awarm_cache(keys))
