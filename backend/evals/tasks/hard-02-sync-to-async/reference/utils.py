"""Async utility helpers (reference solution)."""
from __future__ import annotations

import asyncio
import concurrent.futures
import hashlib
import json
import time
from typing import Any, Awaitable, Callable, TypeVar

T = TypeVar("T")


def now_ms() -> float:
    return time.monotonic() * 1000.0


def hash_key(prefix: str, key: str) -> str:
    return f"{prefix}:{hashlib.sha256(key.encode('utf-8')).hexdigest()[:16]}"


def sleep(seconds: float) -> None:
    if seconds > 0:
        time.sleep(seconds)


def run_sync(coro: Awaitable[T]) -> T:
    """Execute an awaitable synchronously, even when called inside a running event loop."""

    async def _wrap() -> T:
        return await coro

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(_wrap())

    # Inside a running loop: execute in a dedicated worker thread with its own event loop.
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, _wrap()).result()


async def async_sleep(seconds: float) -> None:
    if seconds > 0:
        await asyncio.sleep(seconds)


async def run_blocking(fn: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    return await asyncio.to_thread(fn, *args, **kwargs)


def _hash_canonical(value: Any) -> str:
    raw = json.dumps(value, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


async def compute_digest(value: Any, delay: float = 0.0) -> str:
    if delay > 0:
        await async_sleep(delay)
    return await run_blocking(_hash_canonical, value)
