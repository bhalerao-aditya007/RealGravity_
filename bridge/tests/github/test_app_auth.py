"""GitHub App JWT & installation token minting tests (MC-3 §11)."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from deskmates_bridge.integrations.github.app_auth import GitHubAppAuth, GitHubAuthError


@pytest.fixture
def app_pem():
    priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = priv.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    return priv, pem


async def test_jwt_claims_caching_refresh_and_single_mint(app_pem):
    priv, pem = app_pem
    now = [1_700_000_000.0]
    mints = []

    def handler(request: httpx.Request) -> httpx.Response:
        auth_hdr = request.headers["authorization"]
        app_jwt = auth_hdr.split(" ", 1)[1]
        claims = jwt.decode(app_jwt, priv.public_key(), algorithms=["RS256"], options={"verify_exp": False})
        assert claims["iss"] == "12345"
        assert claims["iat"] <= now[0] < claims["exp"]
        assert claims["exp"] - claims["iat"] <= 600
        mints.append(now[0])
        exp_iso = datetime.fromtimestamp(now[0] + 3600, tz=timezone.utc).isoformat().replace("+00:00", "Z")
        return httpx.Response(201, json={"token": f"ghs_tok_{len(mints)}", "expires_at": exp_iso})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        auth = GitHubAppAuth("12345", pem, "99", "owner/test-repo", http, wall=lambda: now[0])
        # 20 concurrent callers -> single mint
        tokens = await asyncio.gather(*[auth.token() for _ in range(20)])
        assert len(mints) == 1
        assert len(set(tokens)) == 1
        assert "ghs_tok" not in repr(auth)

        # Still cached at exp - 6 min
        now[0] += 3600 - 360
        assert await auth.token() == "ghs_tok_1"
        assert len(mints) == 1

        # Refreshed at exp - 4 min (< 5 min window)
        now[0] += 120
        assert await auth.token() == "ghs_tok_2"
        assert len(mints) == 2


async def test_mint_failure_hides_body_and_secrets(app_pem):
    _priv, pem = app_pem
    secret = "ghs_supersecret"

    def handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(403, text=f"bad key {secret}")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        auth = GitHubAppAuth("12345", pem, "99", "owner/test-repo", http)
        with pytest.raises(GitHubAuthError) as exc:
            await auth.token()
        assert secret not in str(exc.value)
        assert "403" in str(exc.value)
