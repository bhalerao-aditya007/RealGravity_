"""Firebase ID token verification tests with local RSA key & stubbed JWKS (MC-3 §11)."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from deskmates_bridge.security.firebase import AuthError, FirebaseVerifier


@pytest.fixture
def rsa_keys():
    priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pub = priv.public_key()
    return priv, pub


@pytest.fixture
def verifier(rsa_keys, monkeypatch):
    _priv, pub = rsa_keys
    v = FirebaseVerifier("demo-project")

    class _StubJWKS:
        def get_signing_key_from_jwt(self, _token: str):
            return SimpleNamespace(key=pub)

    monkeypatch.setattr(v, "_jwks", _StubJWKS())
    return v


def _sign(priv, *, aud="demo-project", iss="https://securetoken.google.com/demo-project", sub="uid-1", exp_delta=300, auth_time_delta=-10):
    now = int(time.time())
    payload = {
        "aud": aud,
        "iss": iss,
        "sub": sub,
        "user_id": sub,
        "iat": now - 5,
        "exp": now + exp_delta,
        "auth_time": now + auth_time_delta,
    }
    return jwt.encode(payload, priv, algorithm="RS256", headers={"kid": "k1"})


async def test_valid_token_passes(verifier, rsa_keys):
    priv, _pub = rsa_keys
    claims = await verifier.verify(_sign(priv))
    assert claims["sub"] == "uid-1"


async def test_invalid_tokens_rejected(verifier, rsa_keys):
    priv, pub = rsa_keys
    pub_pem = pub.public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    now = int(time.time())

    # Wrong audience
    with pytest.raises(AuthError):
        await verifier.verify(_sign(priv, aud="other-project"))
    # Wrong issuer
    with pytest.raises(AuthError):
        await verifier.verify(_sign(priv, iss="https://evil.example/demo-project"))
    # Expired
    with pytest.raises(AuthError):
        await verifier.verify(_sign(priv, exp_delta=-60))
    # Bad sub
    with pytest.raises(AuthError):
        await verifier.verify(_sign(priv, sub=""))
    # Future auth_time
    with pytest.raises(AuthError):
        await verifier.verify(_sign(priv, auth_time_delta=600))
    # alg=none
    none_tok = jwt.encode({"sub": "x", "aud": "demo-project", "iss": "https://securetoken.google.com/demo-project", "iat": now, "exp": now + 60}, key=None, algorithm="none")
    with pytest.raises(AuthError):
        await verifier.verify(none_tok)
    # HS256 confusion with RSA public key as secret (build JWS directly since PyJWT refuses asymmetric keys in HMAC encode)
    def _b64url(data: bytes) -> str:
        return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")

    hs_header = _b64url(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode("utf-8"))
    hs_payload = _b64url(json.dumps({
        "sub": "x",
        "aud": "demo-project",
        "iss": "https://securetoken.google.com/demo-project",
        "iat": now,
        "exp": now + 60,
    }, separators=(",", ":")).encode("utf-8"))
    hs_signing_input = f"{hs_header}.{hs_payload}".encode("ascii")
    hs_sig = _b64url(hmac.new(pub_pem, hs_signing_input, hashlib.sha256).digest())
    hs_tok = f"{hs_header}.{hs_payload}.{hs_sig}"
    with pytest.raises(AuthError):
        await verifier.verify(hs_tok)
