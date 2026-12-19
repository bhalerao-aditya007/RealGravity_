"""
slowapi rate limiter wired to authenticated user UID (fallback: client IP) (MC-3 §8.8).
NOTE: In-memory, single-process, resets on restart, does not cover WebSockets.
"""
from __future__ import annotations

from typing import Callable, Optional

from fastapi import Request
from fastapi.responses import JSONResponse
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded


def _rate_key(request: Request) -> str:
    user = getattr(request.state, "user", None)
    if user is not None and getattr(user, "uid", None):
        return f"uid:{user.uid}"
    if request.client and request.client.host:
        return f"ip:{request.client.host}"
    return "ip:unknown"


limiter = Limiter(key_func=_rate_key, default_limits=["120/minute"])

_audit_sink: Optional[Callable[[Request, str], None]] = None


def set_ratelimit_audit_sink(fn: Optional[Callable[[Request, str], None]]) -> None:
    global _audit_sink
    _audit_sink = fn


async def rate_limit_exceeded_handler(request: Request, exc: RateLimitExceeded) -> JSONResponse:
    retry_after = "60"
    headers = getattr(exc, "headers", None)
    if isinstance(headers, dict) and headers.get("Retry-After"):
        retry_after = str(headers["Retry-After"])
    detail = str(getattr(exc, "detail", "rate limit exceeded"))
    if _audit_sink is not None:
        try:
            _audit_sink(request, detail)
        except Exception:
            pass
    return JSONResponse(
        status_code=429,
        content={"error": "rate_limit_exceeded", "detail": detail, "retry_after_s": retry_after},
        headers={"Retry-After": retry_after},
    )
