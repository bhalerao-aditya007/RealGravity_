"""
FastAPI application entry point for the unified RealGravity Control Plane (WP-06).
Enforces strict CORS (no wildcard origin with credentials) and bearer token auth.
"""
from __future__ import annotations
from contextlib import AsyncExitStack, asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from .settings import PRODUCT_NAME, Settings
from .swarm.api import GLOBAL_GATEWAY, GLOBAL_REPO, RUNTIME_CONFIG, api_router

settings = Settings.from_env()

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

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)

app.include_router(api_router)
if _MCP_HTTP_APP is not None:
    app.mount("/mcp", _MCP_HTTP_APP)


@app.get("/health")
@app.get("/api/health")
def health_check():
    return {"status": "healthy", "service": "realgravity-control-plane", "product": PRODUCT_NAME}
