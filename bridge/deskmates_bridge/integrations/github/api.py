"""
FastAPI router for GitHub PR & CI integration (MC-3 §9.6).
Feature degrades cleanly to 503 if GitHub App env vars are incomplete (never crashes startup).
"""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Callable, Dict, Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request

from ...security.audit import AuditChain
from ...security.deps import AuthedUser, get_audit, get_repo, get_settings, require_perm, require_run
from ...security.ratelimit import limiter
from ...settings import Settings
from .app_auth import GitHubAppAuth, GitHubAuthError, load_private_key_pem
from .client import GitHubClient, GitHubError
from .git_ops import GitOpError
from .pipeline import PrPipeline

github_router = APIRouter()

_CLIENT_CACHE: Optional[GitHubClient] = None
_HTTP_CACHE: Optional[httpx.AsyncClient] = None
_ACTIVE_PR_TASKS: Dict[str, asyncio.Task[Any]] = {}


def is_github_configured(settings: Settings) -> bool:
    return bool(
        settings.github_app_id
        and settings.github_app_installation_id
        and settings.github_app_private_key_path
        and settings.github_repo
    )


def get_github_client(
    settings: Settings = Depends(get_settings),
    audit: AuditChain = Depends(get_audit),
) -> GitHubClient:
    global _CLIENT_CACHE, _HTTP_CACHE
    if _CLIENT_CACHE is not None:
        return _CLIENT_CACHE
    if not is_github_configured(settings):
        raise HTTPException(status_code=503, detail="GitHub App integration is not configured")
    try:
        pem = load_private_key_pem(settings.github_app_private_key_path)
    except GitHubAuthError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    _HTTP_CACHE = httpx.AsyncClient(timeout=20.0)
    auth = GitHubAppAuth(
        app_id=settings.github_app_id,
        pem=pem,
        installation_id=settings.github_app_installation_id,
        repo_full_name=settings.github_repo,
        http=_HTTP_CACHE,
    )

    def _on_rl(info: Dict[str, Any]) -> None:
        audit.append(
            actor_uid="system",
            role="system",
            action="github.rate_limited",
            outcome="ok",
            resource=str(info.get("path") or ""),
            run_id=info.get("run_id"),
            details=info,
        )

    _CLIENT_CACHE = GitHubClient(auth, _HTTP_CACHE, on_rate_limit=_on_rl)
    return _CLIENT_CACHE


def _get_emitter() -> Callable[..., Any]:
    from ...swarm.api import emit_and_broadcast
    return emit_and_broadcast


@github_router.get("/api/github/status")
def github_status(
    _user: AuthedUser = Depends(require_perm("ops:view")),
    settings: Settings = Depends(get_settings),
):
    configured = is_github_configured(settings)
    rate = _CLIENT_CACHE.rate_status() if _CLIENT_CACHE is not None else {"remaining": None, "reset": None}
    return {
        "configured": configured,
        "repo": settings.github_repo if configured else None,
        "rate": rate,
    }


@github_router.get("/api/runs/{run_id}/pr")
def get_pr_status(
    run_id: str,
    _user: AuthedUser = Depends(require_run(any_perm="run:view:any", own_perm="run:view:own")),
    repo: Any = Depends(get_repo),
):
    pr = repo.get_pr_run(run_id)
    rounds = repo.get_ci_rounds(run_id)
    if not pr:
        return {"run_id": run_id, "pr": None, "ci_rounds": []}
    return {"run_id": run_id, "pr": pr, "ci_rounds": rounds}


@github_router.post("/api/runs/{run_id}/pr", status_code=202)
@limiter.limit("5/minute")
async def open_pr(
    run_id: str,
    request: Request,
    user: AuthedUser = Depends(require_run(any_perm="pr:open:any", own_perm="pr:open:own")),
    repo: Any = Depends(get_repo),
    audit: AuditChain = Depends(get_audit),
    settings: Settings = Depends(get_settings),
    client: GitHubClient = Depends(get_github_client),
):
    run_rec = repo.get_run(run_id)
    if not run_rec:
        raise HTTPException(status_code=404, detail="Run not found")
    if str(run_rec.get("state") or "") != "DONE":
        raise HTTPException(status_code=409, detail="Run must finish DONE before opening a PR")
    assurance = repo.get_assurance_case(run_id)
    if assurance is not None and not bool(assurance.get("passed")):
        raise HTTPException(status_code=409, detail="Run assurance check did not pass")
    root_path = Path(str(run_rec.get("root_path") or "."))
    if not root_path.is_dir():
        raise HTTPException(status_code=409, detail="Run repository directory unavailable")

    pipe = PrPipeline(
        client=client,
        repo_full=settings.github_repo,
        base_branch=settings.github_base_branch,
        swarm_repo=repo,
        audit=audit,
        emit=_get_emitter(),
        max_fix_rounds=settings.ci_max_fix_rounds,
        poll_timeout_s=settings.ci_poll_timeout_s,
    )
    goal = f"Changes from {run_id}"
    from ...swarm.api import ACTIVE_OFFICE_RUNS
    if run_id in ACTIVE_OFFICE_RUNS:
        goal = ACTIVE_OFFICE_RUNS[run_id].goal

    repo.upsert_pr_run(
        run_id, repo=settings.github_repo, branch=f"agent/{run_id}",
        base_branch=settings.github_base_branch, state="PUSHING",
    )

    async def _runner() -> None:
        try:
            await pipe.run(
                run_id,
                requester_uid=user.uid,
                requester_role=user.role,
                requester_name=user.name or user.uid,
                goal=goal,
                repo_dir=root_path,
                verdict="PASS" if (assurance is None or assurance.get("passed")) else "FAIL",
            )
        except (GitOpError, GitHubError) as exc:
            repo.upsert_pr_run(
                run_id, repo=settings.github_repo, branch=f"agent/{run_id}",
                base_branch=settings.github_base_branch, state="ERROR",
            )
            audit.append(
                actor_uid=user.uid, role=user.role, action="pr.open",
                outcome="error", resource=f"{settings.github_repo}:agent/{run_id}",
                run_id=run_id, details={"error": str(exc)[:300]},
            )
        except Exception:
            repo.upsert_pr_run(
                run_id, repo=settings.github_repo, branch=f"agent/{run_id}",
                base_branch=settings.github_base_branch, state="ERROR",
            )

    task = asyncio.create_task(_runner())
    _ACTIVE_PR_TASKS[run_id] = task
    return {"run_id": run_id, "state": "PUSHING", "branch": f"agent/{run_id}"}


@github_router.post("/api/runs/{run_id}/pr/merge")
@limiter.limit("5/minute")
async def merge_pr(
    run_id: str,
    request: Request,
    user: AuthedUser = Depends(require_run(any_perm="pr:merge")),
    repo: Any = Depends(get_repo),
    audit: AuditChain = Depends(get_audit),
    settings: Settings = Depends(get_settings),
    client: GitHubClient = Depends(get_github_client),
):
    pipe = PrPipeline(
        client=client,
        repo_full=settings.github_repo,
        base_branch=settings.github_base_branch,
        swarm_repo=repo,
        audit=audit,
        emit=_get_emitter(),
    )
    try:
        return await pipe.merge(run_id, reviewer_uid=user.uid, reviewer_role=user.role)
    except GitHubError as exc:
        raise HTTPException(status_code=exc.status or 502, detail=str(exc))
