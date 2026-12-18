"""Authentication helpers (hardened reference solution)."""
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
    if not text or not isinstance(text, str):
        raise AuthError("empty base64 segment")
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
    if not isinstance(token, str) or not isinstance(secret, str) or not secret:
        raise AuthError("invalid token or secret")
    if expected_alg != "HS256":
        raise AuthError(f"unsupported expected_alg: {expected_alg}")

    parts = token.split(".")
    if len(parts) != 3 or not all(parts):
        raise AuthError("malformed token")
    try:
        header = json.loads(_b64url_decode(parts[0]).decode("utf-8"))
        payload = json.loads(_b64url_decode(parts[1]).decode("utf-8"))
    except AuthError:
        raise
    except Exception as exc:
        raise AuthError("invalid token encoding") from exc

    if not isinstance(header, dict) or not isinstance(payload, dict):
        raise AuthError("invalid token structure")

    alg = header.get("alg")
    if not isinstance(alg, str) or alg != expected_alg:
        raise AuthError(f"disallowed jwt algorithm: {alg}")

    signing_input = f"{parts[0]}.{parts[1]}".encode("ascii")
    expected_sig = _b64url_encode(
        hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    )
    if not hmac.compare_digest(parts[2].encode("ascii"), expected_sig.encode("ascii")):
        raise AuthError("invalid signature")

    ts = time.time() if now is None else float(now)
    if "exp" in payload:
        try:
            exp = float(payload["exp"])
        except (TypeError, ValueError) as exc:
            raise AuthError("invalid exp claim") from exc
        if ts >= exp:
            raise AuthError("token expired")
    if "nbf" in payload:
        try:
            nbf = float(payload["nbf"])
        except (TypeError, ValueError) as exc:
            raise AuthError("invalid nbf claim") from exc
        if ts < nbf:
            raise AuthError("token not yet valid")
    return payload


def verify_api_token(provided: Any, expected: Any) -> bool:
    if not isinstance(provided, str) or not isinstance(expected, str):
        return False
    if not provided or not expected:
        return False
    return hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8"))
