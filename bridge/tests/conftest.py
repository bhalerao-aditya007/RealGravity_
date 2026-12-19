"""Shared test fixtures for MC-3 auth/RBAC overrides (no production bypass env vars)."""
from __future__ import annotations

import time
from typing import Dict

import pytest

from deskmates_bridge.main import app
from deskmates_bridge.security.deps import get_verifier
from deskmates_bridge.security.firebase import AuthError
from deskmates_bridge.swarm import api as swarm_api


class FakeVerifier:
    """Test-only verifier accepting tokens of the form `test:<uid>:<email>:<verified>`."""

    async def verify(self, token: str) -> Dict[str, object]:
        if not token or not token.startswith("test:"):
            raise AuthError("invalid test token")
        parts = token.split(":")
        if len(parts) < 4:
            raise AuthError("malformed test token")
        _, uid, email, verified_str = parts[0], parts[1], parts[2], parts[3]
        now = int(time.time())
        return {
            "sub": uid,
            "user_id": uid,
            "email": email,
            "email_verified": verified_str.lower() == "true",
            "name": uid,
            "iat": now,
            "exp": now + 3600,
            "auth_time": now,
            "firebase": {"sign_in_provider": "password"},
        }


@pytest.fixture(autouse=True)
def fake_verifier():
    verifier = FakeVerifier()
    app.dependency_overrides[get_verifier] = lambda: verifier
    yield verifier
    app.dependency_overrides.pop(get_verifier, None)


@pytest.fixture
def make_auth_headers():
    def _make(role: str, uid: str | None = None, email: str | None = None) -> Dict[str, str]:
        u = uid or f"u-{role}"
        em = email or f"{u}@t.dev"
        swarm_api.GLOBAL_REPO.upsert_user(u, email=em, display_name=u, default_role=role)
        swarm_api.GLOBAL_REPO.set_user_role(u, role)
        swarm_api.GLOBAL_REPO.set_user_disabled(u, False)
        return {"Authorization": f"Bearer test:{u}:{em}:true"}

    return _make
