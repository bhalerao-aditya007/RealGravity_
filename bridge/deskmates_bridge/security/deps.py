"""
Single FastAPI auth/authz dependency choke point (MC-3 §8.4).
Human endpoints use Firebase ID tokens (`current_user`, `require_perm`, `require_run`).
Service-to-service endpoints (`/internal/*`, `/mcp`, `/v1/chat/completions`) use `require_service` (BRIDGE_TOKEN).
`BRIDGE_TOKEN` MUST NOT authenticate human endpoints.
"""
from __future__ import annotations

import hmac
import os
from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional

from fastapi import Depends, Header, HTTPException, Request

from ..settings import Settings
from .audit import AuditChain
from .firebase import AuthError, FirebaseVerifier
from .rbac import can


@dataclass(frozen=True)
class AuthedUser:
    uid: str
    email: Optional[str]
    name: Optional[str]
    role: str


# Runtime singletons wired by swarm/api.py (overridable via app.dependency_overrides in tests).
_DEFAULT_SETTINGS: Optional[Settings] = None
_DEFAULT_REPO: Any = None
_DEFAULT_AUDIT: Optional[AuditChain] = None
_DEFAULT_VERIFIER: Optional[FirebaseVerifier] = None


def configure_auth_runtime(
    *,
    settings: Settings,
    repo: Any,
    audit: AuditChain,
    verifier: Optional[FirebaseVerifier] = None,
) -> None:
    global _DEFAULT_SETTINGS, _DEFAULT_REPO, _DEFAULT_AUDIT, _DEFAULT_VERIFIER
    _DEFAULT_SETTINGS = settings
    _DEFAULT_REPO = repo
    _DEFAULT_AUDIT = audit
    _DEFAULT_VERIFIER = verifier


def get_settings() -> Settings:
    if _DEFAULT_SETTINGS is None:
        return Settings.from_env()
    return _DEFAULT_SETTINGS


def get_repo() -> Any:
    if _DEFAULT_REPO is None:
        raise RuntimeError("Repository not configured")
    return _DEFAULT_REPO


def get_audit() -> AuditChain:
    if _DEFAULT_AUDIT is None:
        return AuditChain(get_repo())
    return _DEFAULT_AUDIT


def get_verifier() -> FirebaseVerifier:
    global _DEFAULT_VERIFIER
    if _DEFAULT_VERIFIER is None:
        s = get_settings()
        if not s.firebase_project_id:
            raise HTTPException(status_code=503, detail="Firebase authentication is not configured (FIREBASE_PROJECT_ID missing)")
        _DEFAULT_VERIFIER = FirebaseVerifier(s.firebase_project_id)
    return _DEFAULT_VERIFIER


def _extract_bearer(authorization: Optional[str]) -> str:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing or invalid Bearer token")
    tok = authorization[len("Bearer "):].strip()
    if not tok:
        raise HTTPException(status_code=401, detail="Empty Bearer token")
    return tok


def _client_ip(request: Optional[Request]) -> Optional[str]:
    if request is None or request.client is None:
        return None
    return request.client.host


def provision_or_load(
    repo: Any,
    claims: Dict[str, Any],
    *,
    settings: Optional[Settings] = None,
) -> AuthedUser:
    """Provision new users (admin iff email_verified & in ADMIN_EMAILS) or load existing user role."""
    uid = str(claims.get("user_id") or claims.get("sub") or "").strip()
    if not uid:
        raise HTTPException(status_code=401, detail="invalid token")
    email_raw = claims.get("email")
    email = str(email_raw).strip().lower() if isinstance(email_raw, str) and email_raw.strip() else None
    email_verified = bool(claims.get("email_verified", False))
    display_name_raw = claims.get("name")
    display_name = str(display_name_raw).strip()[:120] if isinstance(display_name_raw, str) and display_name_raw.strip() else None

    cfg = settings or get_settings()
    admin_emails = {e.lower() for e in (cfg.admin_emails or [])}
    default_role = "admin" if (email_verified and email and email in admin_emails) else "developer"

    row = repo.upsert_user(
        uid,
        email=email,
        display_name=display_name,
        default_role=default_role,
    )
    if int(row.get("disabled") or 0) == 1:
        raise HTTPException(status_code=403, detail={"error": "account_disabled", "uid": uid})
    return AuthedUser(
        uid=str(row["uid"]),
        email=row.get("email"),
        name=row.get("display_name"),
        role=str(row.get("role") or "developer"),
    )


async def current_user(
    request: Request,
    authorization: Optional[str] = Header(default=None),
    verifier: FirebaseVerifier = Depends(get_verifier),
    repo: Any = Depends(get_repo),
    audit: AuditChain = Depends(get_audit),
    settings: Settings = Depends(get_settings),
) -> AuthedUser:
    ip = _client_ip(request)
    try:
        token = _extract_bearer(authorization)
    except HTTPException:
        audit.append(actor_uid="anonymous", role="anonymous", action="auth.denied", outcome="denied", resource=request.url.path, ip=ip, details={"reason": "missing_bearer"})
        raise
    try:
        claims = await verifier.verify(token)
    except AuthError as exc:
        audit.append(actor_uid="anonymous", role="anonymous", action="auth.denied", outcome="denied", resource=request.url.path, ip=ip, details={"reason": str(exc)[:80]})
        raise HTTPException(status_code=401, detail="invalid token")
    try:
        user = provision_or_load(repo, claims, settings=settings)
    except HTTPException as exc:
        audit.append(actor_uid=str(claims.get("sub") or "anonymous"), role="unknown", action="auth.denied", outcome="denied", resource=request.url.path, ip=ip, details={"reason": "disabled"})
        raise exc
    request.state.user = user
    return user


def require_perm(perm: str) -> Callable[..., Any]:
    async def _dep(
        request: Request,
        user: AuthedUser = Depends(current_user),
        audit: AuditChain = Depends(get_audit),
    ) -> AuthedUser:
        if not can(user, perm):
            audit.append(
                actor_uid=user.uid,
                role=user.role,
                action="authz.denied",
                outcome="denied",
                resource=request.url.path,
                ip=_client_ip(request),
                details={"required": perm, "role": user.role},
            )
            raise HTTPException(
                status_code=403,
                detail={"error": "forbidden", "required": perm, "role": user.role},
            )
        return user

    return _dep


def require_run(*, any_perm: str, own_perm: Optional[str] = None) -> Callable[..., Any]:
    async def _dep(
        run_id: str,
        request: Request,
        user: AuthedUser = Depends(current_user),
        repo: Any = Depends(get_repo),
        audit: AuditChain = Depends(get_audit),
    ) -> AuthedUser:
        run_rec = repo.get_run(run_id)
        if not run_rec:
            raise HTTPException(status_code=404, detail="Run not found")
        if can(user, any_perm):
            return user
        if own_perm and can(user, own_perm) and run_rec.get("owner_uid") == user.uid:
            return user
        audit.append(
            actor_uid=user.uid,
            role=user.role,
            action="authz.denied",
            outcome="denied",
            resource=request.url.path,
            run_id=run_id,
            ip=_client_ip(request),
            details={"required": any_perm, "own_perm": own_perm, "role": user.role},
        )
        raise HTTPException(
            status_code=403,
            detail={"error": "forbidden", "required": any_perm, "role": user.role},
        )

    return _dep


def expected_service_token() -> str:
    env_tok = os.environ.get("BRIDGE_TOKEN", "").strip()
    if env_tok:
        return env_tok
    if _DEFAULT_SETTINGS is not None:
        return _DEFAULT_SETTINGS.bridge_token
    return ""


async def require_service(
    request: Request,
    authorization: Optional[str] = Header(default=None),
    audit: AuditChain = Depends(get_audit),
) -> str:
    expected = expected_service_token()
    if not expected:
        raise HTTPException(status_code=503, detail="Service token not configured")
    if not authorization or not authorization.startswith("Bearer "):
        audit.append(
            actor_uid="anonymous",
            role="service",
            action="auth.denied",
            outcome="denied",
            resource=request.url.path,
            ip=_client_ip(request),
            details={"reason": "missing_service_bearer"},
        )
        raise HTTPException(status_code=401, detail="Missing or invalid service Bearer token")
    supplied = authorization[len("Bearer "):].strip()
    if not hmac.compare_digest(supplied, expected):
        audit.append(
            actor_uid="anonymous",
            role="service",
            action="auth.denied",
            outcome="denied",
            resource=request.url.path,
            ip=_client_ip(request),
            details={"reason": "invalid_service_bearer"},
        )
        raise HTTPException(status_code=401, detail="Invalid service Bearer token")
    return "service"
