"""Utility helpers (synchronous stub)."""
from __future__ import annotations

import asyncio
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
    # Bug: fails with RuntimeError when called inside a running event loop.
    return asyncio.run(coro)  # type: ignore[arg-type]


async def async_sleep(seconds: float) -> None:
    # Bug: blocks the event loop!
    if seconds > 0:
        time.sleep(seconds)


async def run_blocking(fn: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    # Bug: runs synchronously on the event loop thread!
    return fn(*args, **kwargs)


async def compute_digest(value: Any, delay: float = 0.0) -> str:
    if delay > 0:
        time.sleep(delay)
    raw = json.dumps(value, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()
