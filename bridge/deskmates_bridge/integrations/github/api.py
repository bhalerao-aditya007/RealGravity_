"""
FastAPI router for GitHub PR & CI integration (MC-3 §9.6).
Feature degrades cleanly to 503 if GitHub App env vars are incomplete (never crashes startup).
"""
from __future__ import annotations

import asyncio
import os
import re
from pathlib import Path
from typing import Any, Callable, Dict, Optional

import httpx
from fastapi import APIRouter, Body, Depends, HTTPException, Request
from pydantic import BaseModel

from ...security.audit import AuditChain
from ...security.deps import AuthedUser, get_audit, get_repo, get_settings, require_perm, require_run
from ...security.ratelimit import limiter
from ...settings import Settings, load_repo_dotenv
from .app_auth import GitHubAppAuth, GitHubAuthError, GitHubTokenAuth, load_private_key_pem
from .client import GitHubClient, GitHubError
from .git_ops import GitOpError, git_stdout, stage_run_for_pr
from .pipeline import PrPipeline

github_router = APIRouter()

_CLIENT_CACHE: Optional[GitHubClient] = None
_HTTP_CACHE: Optional[httpx.AsyncClient] = None
_ACTIVE_PR_TASKS: Dict[str, asyncio.Task[Any]] = {}
_PR_ERRORS: Dict[str, str] = {}
_REPO_SLUG_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_BRANCH_NAME_RE = re.compile(r"^[A-Za-z0-9_./-]{1,100}$")


class OpenPrRequest(BaseModel):
    repo: Optional[str] = None
    base_branch: Optional[str] = None
    github_token: Optional[str] = None


class MergePrRequest(BaseModel):
    github_token: Optional[str] = None


def _build_rate_limit_hook(audit: AuditChain):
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

    return _on_rl


def normalize_github_repo(raw: str) -> str:
    """Normalize 'owner/repo' or 'https://github.com/owner/repo(.git)' -> 'owner/repo'."""
    val = (raw or "").strip().rstrip("/")
    val = re.sub(r"^https?://github\.com/", "", val, flags=re.IGNORECASE)
    val = re.sub(r"^git@github\.com:", "", val, flags=re.IGNORECASE)
    val = re.sub(r"\.git$", "", val, flags=re.IGNORECASE)
    if not _REPO_SLUG_RE.match(val):
        raise HTTPException(
            status_code=400,
            detail="Invalid GitHub repository. Use 'owner/repo' or 'https://github.com/owner/repo'.",
        )
    return val


def _current_github_token(settings: Settings) -> str:
    load_repo_dotenv(override_changed=True)
    return (os.environ.get("GITHUB_TOKEN", "") or settings.github_token or "").strip()


def _is_app_configured(settings: Settings) -> bool:
    return bool(
        settings.github_app_id
        and settings.github_app_installation_id
        and settings.github_app_private_key_path
        and settings.github_repo
    )


def github_auth_mode(settings: Settings) -> Optional[str]:
    if _is_app_configured(settings):
        return "app"
    if _current_github_token(settings):
        return "token"
    return None


def is_github_configured(settings: Settings) -> bool:
    return github_auth_mode(settings) is not None


def _resolve_run_root(run_id: str, run_rec: Dict[str, Any], settings: Settings) -> Path:
    root_str = str(run_rec.get("root_path") or "").strip()
    if root_str and root_str != ".":
        return Path(root_str).resolve()
    if settings.workspace_root.is_dir():
        matches = sorted(
            (
                p for p in settings.workspace_root.iterdir()
                if p.is_dir() and not p.is_symlink() and p.name.endswith(f"_{run_id}")
            ),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        if matches:
            return matches[0].resolve()
    return Path(root_str or ".")


def get_github_client(
    settings: Settings = Depends(get_settings),
    audit: AuditChain = Depends(get_audit),
) -> GitHubClient:
    global _CLIENT_CACHE, _HTTP_CACHE
    if _CLIENT_CACHE is not None:
        return _CLIENT_CACHE
    mode = github_auth_mode(settings)
    if mode is None:
        raise HTTPException(
            status_code=503,
            detail="GitHub credentials missing. Set GITHUB_TOKEN (or GITHUB_APP_*) in bridge/.env.",
        )
    _HTTP_CACHE = httpx.AsyncClient(timeout=20.0)
    if mode == "app":
        try:
            pem = load_private_key_pem(settings.github_app_private_key_path)
        except GitHubAuthError as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        auth: Any = GitHubAppAuth(
            app_id=settings.github_app_id,
            pem=pem,
            installation_id=settings.github_app_installation_id,
            repo_full_name=settings.github_repo,
            http=_HTTP_CACHE,
        )
    else:
        auth = GitHubTokenAuth(_current_github_token(settings))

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
    mode = github_auth_mode(settings)
    configured = mode is not None
    rate = _CLIENT_CACHE.rate_status() if _CLIENT_CACHE is not None else {"remaining": None, "reset": None}
    return {
        "configured": configured,
        "auth_mode": mode,
        "repo": settings.github_repo or None,
        "base_branch": settings.github_base_branch or "main",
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
        return {"run_id": run_id, "pr": None, "ci_rounds": [], "error": _PR_ERRORS.get(run_id)}
    return {"run_id": run_id, "pr": pr, "ci_rounds": rounds, "error": _PR_ERRORS.get(run_id)}


@github_router.post("/api/runs/{run_id}/pr", status_code=202)
@limiter.limit("5/minute")
async def open_pr(
    run_id: str,
    request: Request,
    body: Optional[OpenPrRequest] = Body(default=None),
    user: AuthedUser = Depends(require_run(any_perm="pr:open:any", own_perm="pr:open:own")),
    repo: Any = Depends(get_repo),
    audit: AuditChain = Depends(get_audit),
    settings: Settings = Depends(get_settings),
):
    run_rec = repo.get_run(run_id)
    if not run_rec:
        raise HTTPException(status_code=404, detail="Run not found")
    if str(run_rec.get("state") or "") != "DONE":
        raise HTTPException(status_code=409, detail="Run must finish DONE before opening a PR")
    assurance = repo.get_assurance_case(run_id)
    if assurance is not None and not bool(assurance.get("passed")):
        raise HTTPException(status_code=409, detail="Run assurance check did not pass")
    root_path = _resolve_run_root(run_id, run_rec, settings)
    if not root_path.is_dir():
        raise HTTPException(status_code=409, detail="Run repository directory unavailable")

    raw_repo = ((body.repo if body else None) or settings.github_repo or "").strip()
    if not raw_repo:
        raise HTTPException(
            status_code=400,
            detail="Target GitHub repository is required (e.g. 'owner/repo').",
        )
    target_repo = normalize_github_repo(raw_repo)
    base_branch = ((body.base_branch if body else None) or settings.github_base_branch or "main").strip()
    if not _BRANCH_NAME_RE.match(base_branch) or ".." in base_branch:
        raise HTTPException(status_code=400, detail="Invalid base branch name.")

    supplied_token = ((body.github_token if body else None) or "").strip()
    per_req_http: Optional[httpx.AsyncClient] = None
    if supplied_token:
        per_req_http = httpx.AsyncClient(timeout=20.0)
        client = GitHubClient(
            GitHubTokenAuth(supplied_token),
            per_req_http,
            on_rate_limit=_build_rate_limit_hook(audit),
        )
    else:
        client = get_github_client(settings=settings, audit=audit)

    pipe = PrPipeline(
        client=client,
        repo_full=target_repo,
        base_branch=base_branch,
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

    _PR_ERRORS.pop(run_id, None)
    repo.upsert_pr_run(
        run_id, repo=target_repo, branch=f"agent/{run_id}",
        base_branch=base_branch, state="PUSHING",
    )

    async def _needs_remote_staging(local_dir: Path) -> bool:
        try:
            await git_stdout(local_dir, "rev-parse", "--verify", f"refs/heads/{base_branch}")
        except GitOpError:
            return True
        try:
            remote_url = await git_stdout(local_dir, "remote", "get-url", "origin")
            return target_repo.lower() not in remote_url.lower()
        except GitOpError:
            return True

    async def _runner() -> None:
        import tempfile

        tmp_ctx: Optional[tempfile.TemporaryDirectory[str]] = None
        emit_fn = _get_emitter()
        try:
            effective_dir = root_path
            if await _needs_remote_staging(root_path):
                tok = await client.auth.token()
                tmp_ctx = tempfile.TemporaryDirectory(prefix=f"rg_pr_{run_id}_")
                effective_dir = await stage_run_for_pr(
                    root_path,
                    Path(tmp_ctx.name) / "repo",
                    run_id,
                    target_repo,
                    base_branch,
                    tok,
                )
            await pipe.run(
                run_id,
                requester_uid=user.uid,
                requester_role=user.role,
                requester_name=user.name or user.uid,
                goal=goal,
                repo_dir=effective_dir,
                verdict="PASS" if (assurance is None or assurance.get("passed")) else "FAIL",
            )
            _PR_ERRORS.pop(run_id, None)
        except (GitOpError, GitHubError) as exc:
            err_msg = str(exc)[:400]
            _PR_ERRORS[run_id] = err_msg
            repo.upsert_pr_run(
                run_id, repo=target_repo, branch=f"agent/{run_id}",
                base_branch=base_branch, state="ERROR",
            )
            emit_fn(run_id, "github.pr_error", {"run_id": run_id, "error": err_msg})
            audit.append(
                actor_uid=user.uid, role=user.role, action="pr.open",
                outcome="error", resource=f"{target_repo}:agent/{run_id}",
                run_id=run_id, details={"error": err_msg[:300]},
            )
        except Exception as exc:
            err_msg = str(exc)[:400]
            _PR_ERRORS[run_id] = err_msg
            repo.upsert_pr_run(
                run_id, repo=target_repo, branch=f"agent/{run_id}",
                base_branch=base_branch, state="ERROR",
            )
            emit_fn(run_id, "github.pr_error", {"run_id": run_id, "error": err_msg})
        finally:
            if tmp_ctx is not None:
                try:
                    tmp_ctx.cleanup()
                except Exception:
                    pass
            if per_req_http is not None:
                await per_req_http.aclose()

    task = asyncio.create_task(_runner())
    _ACTIVE_PR_TASKS[run_id] = task
    return {"run_id": run_id, "state": "PUSHING", "repo": target_repo, "base_branch": base_branch, "branch": f"agent/{run_id}"}


@github_router.post("/api/runs/{run_id}/pr/merge")
@limiter.limit("5/minute")
async def merge_pr(
    run_id: str,
    request: Request,
    body: Optional[MergePrRequest] = Body(default=None),
    user: AuthedUser = Depends(require_run(any_perm="pr:merge")),
    repo: Any = Depends(get_repo),
    audit: AuditChain = Depends(get_audit),
    settings: Settings = Depends(get_settings),
):
    supplied_token = ((body.github_token if body else None) or "").strip()
    per_req_http: Optional[httpx.AsyncClient] = None
    if supplied_token:
        per_req_http = httpx.AsyncClient(timeout=20.0)
        client = GitHubClient(
            GitHubTokenAuth(supplied_token),
            per_req_http,
            on_rate_limit=_build_rate_limit_hook(audit),
        )
    else:
        client = get_github_client(settings=settings, audit=audit)
    pr_rec = repo.get_pr_run(run_id)
    target_repo = str((pr_rec or {}).get("repo") or settings.github_repo or "")
    base_branch = str((pr_rec or {}).get("base_branch") or settings.github_base_branch or "main")
    pipe = PrPipeline(
        client=client,
        repo_full=target_repo,
        base_branch=base_branch,
        swarm_repo=repo,
        audit=audit,
        emit=_get_emitter(),
    )
    try:
        return await pipe.merge(run_id, reviewer_uid=user.uid, reviewer_role=user.role)
    except GitHubError as exc:
        raise HTTPException(status_code=exc.status or 502, detail=str(exc))
    finally:
        if per_req_http is not None:
            await per_req_http.aclose()
