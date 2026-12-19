"""
Firebase ID token verifier using PyJWT + Google JWKS (no firebase-admin, no google-auth) (MC-3 §8.1).
Verification needs internet to fetch JWKS (cached 1h). Immediate revocation is achieved via
`users.disabled` checked on every request in `security/deps.py`.
"""
from __future__ import annotations

import asyncio
import time
from typing import Any, Dict

import jwt
from jwt import PyJWKClient

JWKS_URL = "https://www.googleapis.com/service_accounts/v1/jwk/securetoken@system.gserviceaccount.com"


class AuthError(Exception):
    """Raised when a bearer token fails verification."""


class FirebaseVerifier:
    def __init__(self, project_id: str, jwks_url: str = JWKS_URL) -> None:
        if not project_id:
            raise RuntimeError("FIREBASE_PROJECT_ID not set")
        self.pid = project_id
        self.jwks_url = jwks_url
        self._jwks = PyJWKClient(
            jwks_url,
            cache_keys=True,
            cache_jwk_set=True,
            lifespan=3600,
            timeout=5,
        )

    def _verify_sync(self, token: str) -> Dict[str, Any]:
        if not token or token.count(".") != 2:
            raise AuthError("malformed token")
        header = jwt.get_unverified_header(token)
        if header.get("alg") != "RS256":
            raise AuthError("bad alg")
        signing_key = self._jwks.get_signing_key_from_jwt(token).key
        claims = jwt.decode(
            token,
            signing_key,
            algorithms=["RS256"],
            audience=self.pid,
            issuer=f"https://securetoken.google.com/{self.pid}",
            leeway=10,
            options={"require": ["exp", "iat", "aud", "iss", "sub"]},
        )
        sub = claims.get("sub")
        if not isinstance(sub, str) or not sub or len(sub) > 128:
            raise AuthError("bad sub")
        auth_time = claims.get("auth_time", 0)
        if isinstance(auth_time, (int, float)) and auth_time > time.time() + 10:
            raise AuthError("auth_time in future")
        return claims

    async def verify(self, token: str) -> Dict[str, Any]:
        # JWKS fetch uses blocking urllib under PyJWKClient -> offload to worker thread.
        try:
            return await asyncio.to_thread(self._verify_sync, token)
        except AuthError:
            raise
        except jwt.PyJWTError as exc:
            raise AuthError(str(exc)[:80]) from None
        except Exception:
            raise AuthError("token verification failed") from None
