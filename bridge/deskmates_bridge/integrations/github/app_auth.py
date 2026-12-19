"""
GitHub App installation token minting & caching (MC-3 §9.1).
Scopes tokens down to the single configured repository and minimal permissions
(NO `workflows` permission — GitHub itself blocks edits to `.github/workflows/**`).
"""
from __future__ import annotations

import asyncio
import os
import stat
import time
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, Optional

import httpx
import jwt

API = "https://api.github.com"


class GitHubAuthError(Exception):
    """Raised when GitHub App authentication or token minting fails."""


def _parse_iso(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def load_private_key_pem(path: str | Path) -> bytes:
    """Load the GitHub App PEM once at startup, refusing overly permissive files on POSIX."""
    p = Path(path).expanduser()
    if not p.is_file():
        raise GitHubAuthError("GitHub App private key file not found")
    if os.name == "posix":
        mode = stat.S_IMODE(p.stat().st_mode)
        if mode & 0o077:
            raise GitHubAuthError("GitHub App private key file must not be group/world readable (chmod 600)")
    return p.read_bytes()


class GitHubAppAuth:
    PERMS: Dict[str, str] = {
        "contents": "write",
        "pull_requests": "write",
        "checks": "read",
        "actions": "read",
        "metadata": "read",
    }

    def __init__(
        self,
        app_id: str | int,
        pem: bytes,
        installation_id: str | int,
        repo_full_name: str,
        http: httpx.AsyncClient,
        wall: Callable[[], float] = time.time,
    ) -> None:
        self.app_id = str(app_id)
        self._pem = pem
        self.installation_id = str(installation_id)
        if "/" not in repo_full_name:
            raise GitHubAuthError("repo_full_name must be 'owner/repo'")
        self.repo_full_name = repo_full_name
        self.repo_name = repo_full_name.split("/", 1)[1]
        self._http = http
        self._wall = wall
        self._tok: Optional[str] = None
        self._exp: float = 0.0
        self._lock = asyncio.Lock()

    def _app_jwt(self) -> str:
        now = int(self._wall())
        return jwt.encode(
            {"iat": now - 60, "exp": now + 540, "iss": self.app_id},
            self._pem,
            algorithm="RS256",
        )

    async def token(self) -> str:
        async with self._lock:
            if self._tok and self._wall() < self._exp - 300:
                return self._tok
            try:
                r = await self._http.post(
                    f"{API}/app/installations/{self.installation_id}/access_tokens",
                    headers={
                        "Authorization": f"Bearer {self._app_jwt()}",
                        "Accept": "application/vnd.github+json",
                        "X-GitHub-Api-Version": "2022-11-28",
                        "User-Agent": "RealGravity/0.2",
                    },
                    json={"repositories": [self.repo_name], "permissions": self.PERMS},
                )
            except Exception:
                raise GitHubAuthError("token mint request failed") from None
            if r.status_code != 201:
                # Never include response body or headers in auth errors.
                raise GitHubAuthError(f"token mint failed: {r.status_code}")
            data = r.json()
            tok = data.get("token")
            exp_iso = data.get("expires_at")
            if not isinstance(tok, str) or not tok or not isinstance(exp_iso, str):
                raise GitHubAuthError("token mint returned incomplete payload")
            self._tok = tok
            self._exp = _parse_iso(exp_iso).timestamp()
            return self._tok

    def invalidate(self) -> None:
        self._tok = None
        self._exp = 0.0

    def __repr__(self) -> str:
        return "GitHubAppAuth(<redacted>)"


class GitHubTokenAuth:
    """Static token auth adapter (reads GITHUB_TOKEN from .env; never leaks in repr)."""

    def __init__(self, token: str) -> None:
        clean = (token or "").strip()
        if not clean:
            raise GitHubAuthError("GITHUB_TOKEN is empty")
        self._tok = clean

    async def token(self) -> str:
        return self._tok

    def invalidate(self) -> None:
        # Static PAT cannot be refreshed automatically.
        pass

    def __repr__(self) -> str:
        return "GitHubTokenAuth(<redacted>)"
