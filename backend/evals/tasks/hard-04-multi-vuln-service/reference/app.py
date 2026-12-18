"""Stdlib HTTP service router (hardened reference solution)."""
from __future__ import annotations

import json
import urllib.parse
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from auth import AuthError, verify_api_token, verify_jwt
from storage import Storage
from webhook import fetch_webhook

DEFAULT_MAX_BODY_BYTES = 65536


class BadRequestError(ValueError):
    """Raised for malformed HTTP requests."""


class PayloadTooLargeError(ValueError):
    """Raised when request body exceeds configured limit."""


def read_bounded_body(
    body_or_stream: Any,
    headers: Optional[Dict[str, str]] = None,
    max_bytes: int = DEFAULT_MAX_BODY_BYTES,
) -> bytes:
    if max_bytes < 0:
        raise ValueError("max_bytes must be non-negative")
    hdrs = {k.lower(): str(v) for k, v in (headers or {}).items()}
    if "content-length" in hdrs:
        raw_cl = hdrs["content-length"].strip()
        try:
            content_length = int(raw_cl)
        except ValueError as exc:
            raise BadRequestError("invalid Content-Length header") from exc
        if content_length < 0:
            raise BadRequestError("negative Content-Length header")
        if content_length > max_bytes:
            raise PayloadTooLargeError(f"Content-Length {content_length} exceeds limit {max_bytes}")

    if body_or_stream is None:
        return b""
    if isinstance(body_or_stream, (bytes, bytearray)):
        if len(body_or_stream) > max_bytes:
            raise PayloadTooLargeError(f"request body exceeds limit {max_bytes}")
        return bytes(body_or_stream)
    if isinstance(body_or_stream, str):
        encoded = body_or_stream.encode("utf-8")
        if len(encoded) > max_bytes:
            raise PayloadTooLargeError(f"request body exceeds limit {max_bytes}")
        return encoded
    if hasattr(body_or_stream, "read"):
        chunk = body_or_stream.read(max_bytes + 1)
        data = chunk.encode("utf-8") if isinstance(chunk, str) else bytes(chunk)
        if len(data) > max_bytes:
            raise PayloadTooLargeError(f"request body exceeds limit {max_bytes}")
        return data
    raise BadRequestError("unsupported body type")


class ServiceApp:
    def __init__(
        self,
        storage: Storage,
        *,
        jwt_secret: str,
        api_token: str,
        max_body_bytes: int = DEFAULT_MAX_BODY_BYTES,
        webhook_resolver: Optional[Callable[[str], List[str]]] = None,
        webhook_opener: Optional[Callable[[str, float], Tuple[int, Dict[str, str], bytes]]] = None,
        allowed_webhook_hosts: Optional[Iterable[str]] = None,
    ) -> None:
        self.storage = storage
        self.jwt_secret = jwt_secret
        self.api_token = api_token
        self.max_body_bytes = int(max_body_bytes)
        self.webhook_resolver = webhook_resolver
        self.webhook_opener = webhook_opener
        self.allowed_webhook_hosts = allowed_webhook_hosts

    def _json(self, status: int, payload: Dict[str, Any]) -> Tuple[int, Dict[str, str], bytes]:
        return status, {"content-type": "application/json"}, json.dumps(payload).encode("utf-8")

    def handle_request(
        self,
        method: str,
        path: str,
        headers: Optional[Dict[str, str]] = None,
        body: Any = b"",
    ) -> Tuple[int, Dict[str, str], bytes]:
        hdrs = {k.lower(): str(v) for k, v in (headers or {}).items()}
        parsed = urllib.parse.urlsplit(path)
        route = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        try:
            raw_body = read_bounded_body(body, hdrs, max_bytes=self.max_body_bytes)
        except PayloadTooLargeError as exc:
            return self._json(413, {"error": str(exc)})
        except BadRequestError as exc:
            return self._json(400, {"error": str(exc)})

        if method == "GET" and route == "/health":
            return self._json(200, {"status": "ok"})

        if method == "POST" and route == "/items":
            try:
                data = json.loads(raw_body.decode("utf-8") or "{}")
            except Exception:
                return self._json(400, {"error": "invalid json"})
            name = data.get("name")
            owner = data.get("owner")
            if not name or not owner:
                return self._json(400, {"error": "name and owner required"})
            rec = self.storage.create_item(str(name), str(owner), str(data.get("notes", "")))
            return self._json(201, rec)

        if method == "GET" and route == "/items/search":
            q = qs.get("q", [""])[0]
            return self._json(200, {"items": self.storage.search_items(q)})

        if method == "GET" and route == "/items/owner":
            owner = qs.get("owner", [""])[0]
            return self._json(200, {"items": self.storage.get_items_by_owner(owner)})

        if method == "GET" and route == "/items":
            item_id = qs.get("id", [None])[0]
            if item_id is None:
                return self._json(400, {"error": "id required"})
            try:
                rec = self.storage.get_item(int(item_id))
            except ValueError:
                return self._json(400, {"error": "invalid id"})
            if rec is None:
                return self._json(404, {"error": "not found"})
            return self._json(200, rec)

        if method == "DELETE" and route == "/items":
            item_id = qs.get("id", [None])[0]
            if item_id is None:
                return self._json(400, {"error": "id required"})
            try:
                deleted = self.storage.delete_item(int(item_id))
            except ValueError:
                return self._json(400, {"error": "invalid id"})
            return self._json(200 if deleted else 404, {"deleted": deleted})

        if method == "POST" and route == "/files":
            try:
                data = json.loads(raw_body.decode("utf-8") or "{}")
            except Exception:
                return self._json(400, {"error": "invalid json"})
            rel = data.get("path")
            content = data.get("content", "")
            if not isinstance(rel, str):
                return self._json(400, {"error": "path required"})
            try:
                self.storage.write_file(rel, str(content))
            except (ValueError, PermissionError) as exc:
                return self._json(400, {"error": str(exc)})
            return self._json(201, {"path": rel})

        if method == "GET" and route == "/files":
            rel = qs.get("path", [None])[0]
            if rel is None:
                return self._json(400, {"error": "path required"})
            try:
                content = self.storage.read_file(rel)
            except (ValueError, PermissionError):
                return self._json(400, {"error": "invalid path"})
            except FileNotFoundError:
                return self._json(404, {"error": "not found"})
            return 200, {"content-type": "application/octet-stream"}, content

        if method == "POST" and route == "/webhooks/fetch":
            try:
                data = json.loads(raw_body.decode("utf-8") or "{}")
            except Exception:
                return self._json(400, {"error": "invalid json"})
            url = data.get("url")
            if not isinstance(url, str):
                return self._json(400, {"error": "url required"})
            try:
                res = fetch_webhook(
                    url,
                    resolver=self.webhook_resolver,
                    opener=self.webhook_opener,
                    allowed_hosts=self.allowed_webhook_hosts,
                )
            except ValueError as exc:
                return self._json(400, {"error": str(exc)})
            return self._json(
                200,
                {
                    "url": res["url"],
                    "status": res["status"],
                    "body": res["body"].decode("utf-8", errors="replace"),
                },
            )

        if method == "GET" and route == "/auth/verify":
            authz = hdrs.get("authorization", "")
            if not authz.startswith("Bearer "):
                return self._json(401, {"error": "missing bearer token"})
            try:
                claims = verify_jwt(authz[7:], self.jwt_secret)
            except AuthError as exc:
                return self._json(401, {"error": str(exc)})
            return self._json(200, {"claims": claims})

        if method == "GET" and route == "/token/check":
            tok = hdrs.get("x-api-token", "")
            if not verify_api_token(tok, self.api_token):
                return self._json(401, {"error": "unauthorized"})
            return self._json(200, {"authorized": True})

        return self._json(404, {"error": "not found"})
