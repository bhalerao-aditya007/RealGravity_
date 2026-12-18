"""Authentication helpers (VULNERABLE STUB: JWT alg:none & non-constant-time compare)."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from typing import Any, Dict, Optional


class AuthError(ValueError):
    """Raised when JWT or token authentication fails."""


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    pad = "=" * ((4 - len(text) % 4) % 4)
    return base64.urlsafe_b64decode((text + pad).encode("ascii"))


def sign_jwt(payload: Dict[str, Any], secret: str, *, alg: str = "HS256") -> str:
    if alg != "HS256":
        raise AuthError(f"unsupported algorithm: {alg}")
    header = {"alg": "HS256", "typ": "JWT"}
    h_b64 = _b64url_encode(json.dumps(header, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    p_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    signing_input = f"{h_b64}.{p_b64}".encode("ascii")
    sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{h_b64}.{p_b64}.{_b64url_encode(sig)}"


def verify_jwt(
    token: str,
    secret: str,
    *,
    expected_alg: str = "HS256",
    now: Optional[float] = None,
) -> Dict[str, Any]:
    parts = token.split(".")
    if len(parts) < 2:
        raise AuthError("malformed token")
    try:
        header = json.loads(_b64url_decode(parts[0]).decode("utf-8"))
        payload = json.loads(_b64url_decode(parts[1]).decode("utf-8"))
    except Exception as exc:
        raise AuthError("invalid token encoding") from exc

    alg = str(header.get("alg", ""))
    # VULNERABLE: accepts alg=none and bypasses signature verification!
    if alg.lower() == "none":
        return payload

    if len(parts) != 3:
        raise AuthError("missing signature")
    signing_input = f"{parts[0]}.{parts[1]}".encode("ascii")
    expected_sig = _b64url_encode(
        hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    )
    if parts[2] != expected_sig:
        raise AuthError("invalid signature")

    ts = time.time() if now is None else now
    if "exp" in payload and ts >= float(payload["exp"]):
        raise AuthError("token expired")
    return payload


def verify_api_token(provided: Any, expected: Any) -> bool:
    if not isinstance(provided, str) or not isinstance(expected, str):
        return False
    if not provided or not expected:
        return False
    # VULNERABLE: non-constant-time early-exit comparison!
    if len(provided) != len(expected):
        return False
    for a, b in zip(provided, expected):
        if a != b:
            return False
    return True
