"""
FastAPI application entry point for the unified RealGravity Control Plane (WP-06, MC-3).
Enforces strict CORS (no wildcard origin with credentials), Firebase Auth/RBAC for human
endpoints, BRIDGE_TOKEN for service-to-service endpoints (`/internal/*`, `/mcp`, `/v1/chat/completions`),
slowapi rate limiting, sandbox violation auditing, and token query-param log scrubbing.
"""
from __future__ import annotations

import hmac
import logging
import re
import time
from collections import defaultdict, deque
from contextlib import AsyncExitStack, asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi.errors import RateLimitExceeded

from .integrations.github.api import github_router
from .security.api import security_router
from .security.deps import expected_service_token
from .security.ratelimit import limiter, rate_limit_exceeded_handler, set_ratelimit_audit_sink
from .security.sandbox import set_violation_sink
from .settings import PRODUCT_NAME, Settings
from .swarm.api import GLOBAL_AUDIT, GLOBAL_GATEWAY, GLOBAL_REPO, RUNTIME_CONFIG, api_router

settings = Settings.from_env()

_TOKEN_QS_RE = re.compile(r"token=[^&\s]+")


class _TokenScrubFilter(logging.Filter):
    """Strip `?token=...` from uvicorn access logs so Firebase ID tokens never hit disk."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
            if "token=" in msg:
                record.msg = _TOKEN_QS_RE.sub("token=***", msg)
                record.args = ()
        except Exception:
            pass
        return True


logging.getLogger("uvicorn.access").addFilter(_TokenScrubFilter())


class _ServiceAuthASGIWrapper:
    """Guard mounted ASGI sub-apps (like `/mcp`) with constant-time BRIDGE_TOKEN auth."""

    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        if scope.get("type") == "http":
            headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in (scope.get("headers") or [])}
            auth_hdr = headers.get("authorization", "")
            expected = expected_service_token()
            ok = (
                bool(expected)
                and auth_hdr.startswith("Bearer ")
                and hmac.compare_digest(auth_hdr[len("Bearer "):].strip(), expected)
            )
            if not ok:
                resp = JSONResponse(status_code=401, content={"detail": "Invalid service Bearer token"})
                await resp(scope, receive, send)
                return
        await self.inner(scope, receive, send)


try:
    from .mcp_server import create_mcp_http_app
    _MCP_HTTP_APP = create_mcp_http_app()
except Exception:
    _MCP_HTTP_APP = None


@asynccontextmanager
async def lifespan(_app: FastAPI):
    persisted = GLOBAL_REPO.load_runtime_config()
    if persisted:
        RUNTIME_CONFIG.update(persisted)

    # Wire sandbox & rate-limit audit sinks (single choke point).
    set_violation_sink(
        lambda v, ctx: GLOBAL_AUDIT.append(
            actor_uid="system",
            role="system",
            action="sandbox.violation",
            outcome="denied",
            resource=v.raw,
            details={"code": v.code, "detail": v.detail, "context": ctx},
        )
    )
    set_ratelimit_audit_sink(
        lambda req, detail: GLOBAL_AUDIT.append(
            actor_uid=getattr(getattr(req.state, "user", None), "uid", "anonymous"),
            role=getattr(getattr(req.state, "user", None), "role", "anonymous"),
            action="ratelimit.exceeded",
            outcome="denied",
            resource=req.url.path,
            ip=req.client.host if req.client else None,
            details={"detail": detail},
        )
    )

    await GLOBAL_REPO.start_async_writer()
    async with AsyncExitStack() as stack:
        if _MCP_HTTP_APP is not None and getattr(getattr(_MCP_HTTP_APP, "router", None), "lifespan_context", None):
            await stack.enter_async_context(_MCP_HTTP_APP.router.lifespan_context(_MCP_HTTP_APP))
        try:
            yield
        finally:
            await GLOBAL_REPO.stop_async_writer()
            if hasattr(GLOBAL_GATEWAY.upstream, "aclose"):
                await GLOBAL_GATEWAY.upstream.aclose()


app = FastAPI(title=f"{PRODUCT_NAME} Control Plane API", version="0.2.0", lifespan=lifespan)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, rate_limit_exceeded_handler)

_DEFAULT_RL_LIMIT = 120
_DEFAULT_RL_WINDOW_S = 60.0
_DEFAULT_RL_BUCKETS: dict[str, deque[float]] = defaultdict(deque)
_DEFAULT_RL_EXEMPT = {"/health", "/api/health", "/openapi.json", "/docs", "/redoc"}


@app.middleware("http")
async def default_rate_limit_middleware(request: Request, call_next):
    if request.method != "OPTIONS" and request.url.path not in _DEFAULT_RL_EXEMPT and not request.url.path.startswith("/ws/"):
        key = getattr(getattr(request.state, "user", None), "uid", None) or (request.client.host if request.client else "unknown")
        now = time.monotonic()
        bucket = _DEFAULT_RL_BUCKETS[f"default:{key}"]
        while bucket and now - bucket[0] > _DEFAULT_RL_WINDOW_S:
            bucket.popleft()
        if len(bucket) >= _DEFAULT_RL_LIMIT:
            retry_after = str(max(1, int(_DEFAULT_RL_WINDOW_S - (now - bucket[0]))))
            try:
                GLOBAL_AUDIT.append(
                    actor_uid=str(key),
                    role=getattr(getattr(request.state, "user", None), "role", "anonymous"),
                    action="ratelimit.exceeded",
                    outcome="denied",
                    resource=request.url.path,
                    ip=request.client.host if request.client else None,
                    details={"detail": f"{_DEFAULT_RL_LIMIT} per 1 minute (default middleware)"},
                )
            except Exception:
                pass
            return JSONResponse(
                status_code=429,
                content={"error": "rate_limit_exceeded", "detail": f"{_DEFAULT_RL_LIMIT} per 1 minute", "retry_after_s": retry_after},
                headers={"Retry-After": retry_after},
            )
        bucket.append(now)
    return await call_next(request)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)

app.include_router(security_router)
app.include_router(github_router)
app.include_router(api_router)
if _MCP_HTTP_APP is not None:
    app.mount("/mcp", _ServiceAuthASGIWrapper(_MCP_HTTP_APP))


@app.get("/health")
@app.get("/api/health")
def health_check():
    return {"status": "healthy", "service": "realgravity-control-plane", "product": PRODUCT_NAME}
