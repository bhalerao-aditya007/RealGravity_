"""
FastAPI application entry point for the unified RealGravity Control Plane (WP-06).
Enforces strict CORS (no wildcard origin with credentials) and bearer token auth.
"""
from __future__ import annotations
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from .settings import PRODUCT_NAME, Settings
from .swarm.api import api_router

settings = Settings.from_env()

app = FastAPI(title=f"{PRODUCT_NAME} Control Plane API", version="0.2.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)

app.include_router(api_router)


@app.get("/health")
@app.get("/api/health")
def health_check():
    return {"status": "healthy", "service": "realgravity-control-plane", "product": PRODUCT_NAME}
