"""
Auth session, Admin user management, and tamper-evident Audit routes (MC-3 §7.3, §8.2, §8.5).
"""
from __future__ import annotations

from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from pydantic import BaseModel

from ..settings import Settings
from .audit import AuditChain
from .deps import (
    AuthedUser,
    _client_ip,
    _extract_bearer,
    get_audit,
    get_repo,
    get_settings,
    get_verifier,
    provision_or_load,
    require_perm,
)
from .firebase import AuthError, FirebaseVerifier
from .ratelimit import limiter

security_router = APIRouter()


class AdminUserPatch(BaseModel):
    role: Optional[Literal["developer", "reviewer", "admin"]] = None
    disabled: Optional[bool] = None


@security_router.post("/api/auth/session")
@limiter.limit("30/minute")
async def create_auth_session(
    request: Request,
    authorization: Optional[str] = Header(default=None),
    verifier: FirebaseVerifier = Depends(get_verifier),
    repo: Any = Depends(get_repo),
    audit: AuditChain = Depends(get_audit),
    settings: Settings = Depends(get_settings),
):
    ip = _client_ip(request)
    try:
        token = _extract_bearer(authorization)
    except HTTPException:
        audit.append(
            actor_uid="anonymous", role="anonymous", action="auth.denied",
            outcome="denied", resource="/api/auth/session", ip=ip,
            details={"reason": "missing_bearer"},
        )
        raise
    try:
        claims = await verifier.verify(token)
    except AuthError as exc:
        audit.append(
            actor_uid="anonymous", role="anonymous", action="auth.denied",
            outcome="denied", resource="/api/auth/session", ip=ip,
            details={"reason": str(exc)[:80]},
        )
        raise HTTPException(status_code=401, detail="invalid token")

    user = provision_or_load(repo, claims, settings=settings)
    request.state.user = user
    audit.append(
        actor_uid=user.uid, role=user.role, action="auth.session",
        outcome="ok", resource="/api/auth/session", ip=ip,
        details={"provider": str((claims.get("firebase") or {}).get("sign_in_provider") or "")},
    )
    return {
        "uid": user.uid,
        "email": user.email,
        "display_name": user.name,
        "role": user.role,
    }


@security_router.get("/api/admin/users")
def list_admin_users(
    _admin: AuthedUser = Depends(require_perm("users:manage")),
    repo: Any = Depends(get_repo),
):
    return {"users": repo.list_users()}


@security_router.patch("/api/admin/users/{uid}")
def update_admin_user(
    uid: str,
    patch: AdminUserPatch,
    request: Request,
    admin: AuthedUser = Depends(require_perm("users:manage")),
    repo: Any = Depends(get_repo),
    audit: AuditChain = Depends(get_audit),
):
    target = repo.get_user(uid)
    if not target:
        raise HTTPException(status_code=404, detail="User not found")

    was_active_admin = str(target.get("role")) == "admin" and int(target.get("disabled") or 0) == 0
    demoting = patch.role is not None and patch.role != "admin"
    disabling = patch.disabled is True
    if was_active_admin and (demoting or disabling):
        if repo.count_active_admins() <= 1:
            raise HTTPException(status_code=409, detail="Cannot demote or disable the last active admin")

    updated = target
    ip = _client_ip(request)
    if patch.role is not None and patch.role != target.get("role"):
        updated = repo.set_user_role(uid, patch.role) or updated
        audit.append(
            actor_uid=admin.uid, role=admin.role, action="user.role_change",
            outcome="ok", resource=f"user:{uid}", ip=ip,
            details={"old_role": target.get("role"), "new_role": patch.role},
        )
    if patch.disabled is not None and bool(patch.disabled) != bool(target.get("disabled")):
        updated = repo.set_user_disabled(uid, patch.disabled) or updated
        audit.append(
            actor_uid=admin.uid, role=admin.role, action="user.disable",
            outcome="ok", resource=f"user:{uid}", ip=ip,
            details={"disabled": bool(patch.disabled)},
        )

    return {
        "uid": updated["uid"],
        "email": updated.get("email"),
        "display_name": updated.get("display_name"),
        "role": updated.get("role"),
        "disabled": bool(updated.get("disabled")),
    }


@security_router.get("/api/audit")
def get_audit_log(
    limit: int = Query(100, ge=1, le=500),
    before_seq: Optional[int] = Query(None, ge=1),
    action: Optional[str] = Query(None),
    actor_uid: Optional[str] = Query(None),
    run_id: Optional[str] = Query(None),
    _admin: AuthedUser = Depends(require_perm("audit:read")),
    repo: Any = Depends(get_repo),
):
    entries = repo.query_audit_log(
        limit=limit,
        before_seq=before_seq,
        action=action,
        actor_uid=actor_uid,
        run_id=run_id,
    )
    return {"entries": entries}


@security_router.get("/api/audit/verify")
def verify_audit_chain(
    request: Request,
    expected_head: Optional[str] = Query(None),
    expected_count: Optional[int] = Query(None, ge=0),
    admin: AuthedUser = Depends(require_perm("audit:read")),
    audit: AuditChain = Depends(get_audit),
):
    result = audit.verify(expected_head=expected_head, expected_count=expected_count)
    audit.append(
        actor_uid=admin.uid, role=admin.role, action="audit.verify",
        outcome="ok" if result["ok"] else "error",
        resource="/api/audit/verify", ip=_client_ip(request),
        details={"ok": result["ok"], "count": result["count"], "broken_seq": result["broken_seq"]},
    )
    return result
