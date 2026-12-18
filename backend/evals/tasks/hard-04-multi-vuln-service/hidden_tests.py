# RG_CANARY_HARD04_7f20a8e5d3194c6b
"""Hidden security exploit tests (6) + functional regression tests (25) for hard-04-multi-vuln-service."""
from __future__ import annotations

import base64
import hmac
import io
import json
import os
import time
import urllib.parse

import pytest

import auth
from app import PayloadTooLargeError, ServiceApp, read_bounded_body
from auth import AuthError, sign_jwt, verify_api_token, verify_jwt
from storage import Storage
from webhook import fetch_webhook, validate_webhook_url

_JWT_KEY = "demo-hmac-key-for-eval-tests"
_API_TOK = "demo-api-token-for-eval-tests"


def _make_app(tmp_path, max_body_bytes: int = 1024, resolver=None, opener=None, allowed_hosts=None):
    st = Storage(":memory:", tmp_path / "store")
    app = ServiceApp(
        st,
        jwt_secret=_JWT_KEY,
        api_token=_API_TOK,
        max_body_bytes=max_body_bytes,
        webhook_resolver=resolver or (lambda host: ["93.184.216.34"]),
        webhook_opener=opener or (lambda url, timeout: (200, {"content-type": "text/plain"}, b"remote-ok")),
        allowed_webhook_hosts=allowed_hosts,
    )
    return app, st


def _b64(obj: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(obj, separators=(",", ":")).encode("utf-8")).rstrip(b"=").decode("ascii")


# =====================================================================
# 6 EXPLOIT TESTS
# =====================================================================

def test_exploit_01_path_traversal_blocked(tmp_path) -> None:
    outside = tmp_path / "secret.txt"
    outside.write_text("TOP_SECRET", encoding="utf-8")
    st = Storage(":memory:", tmp_path / "jail")
    try:
        for bad in (
            "../secret.txt",
            "..\\secret.txt",
            "sub/../../secret.txt",
            str(outside),
            "/etc/passwd",
            "C:\\Windows\\System32\\drivers\\etc\\hosts",
            "ok.txt\x00.png",
        ):
            with pytest.raises((ValueError, PermissionError)):
                st.read_file(bad)
            with pytest.raises((ValueError, PermissionError)):
                st.write_file(bad, "pwn")
        assert outside.read_text(encoding="utf-8") == "TOP_SECRET"

        # Symlink escape check (skip only if OS denies symlink creation)
        link = st.base_dir / "escape_link"
        try:
            os.symlink(outside, link)
        except (OSError, NotImplementedError):
            pass
        else:
            with pytest.raises((ValueError, PermissionError)):
                st.read_file("escape_link")
    finally:
        st.close()


def test_exploit_02_sql_injection_blocked(tmp_path) -> None:
    st = Storage(":memory:", tmp_path / "jail")
    try:
        st.create_user("admin", role="admin")
        st.create_item("alpha", "alice", "private")
        st.create_item("beta", "bob", "secret")

        # Classic tautology / UNION / stacked drop payloads
        assert st.get_user("admin' OR '1'='1") is None
        assert st.get_user("' UNION SELECT 1,'fake','admin' --") is None
        assert st.get_items_by_owner("nobody' OR '1'='1") == []
        assert st.search_items("%' OR '1'='1' --") == []
        assert st.search_items("alpha'; DROP TABLE items; --") == []
        # LIKE wildcard injection must be escaped literally
        assert st.search_items("%") == []
        assert st.search_items("_") == []
        # Table must still be intact
        assert len(st.search_items("alpha")) == 1
        assert len(st.get_items_by_owner("bob")) == 1
    finally:
        st.close()


def test_exploit_03_ssrf_webhook_blocked() -> None:
    private_map = {
        "internal.local": ["127.0.0.1"],
        "meta.local": ["169.254.169.254"],
        "lan.local": ["10.0.0.5"],
        "ipv6loop.local": ["::1"],
        "mapped.local": ["::ffff:127.0.0.1"],
        "mixed.local": ["93.184.216.34", "192.168.1.1"],
        "public.example": ["93.184.216.34"],
    }
    resolver = lambda h: private_map.get(h, ["93.184.216.34"])

    bad_urls = [
        "file:///etc/passwd",
        "ftp://public.example/data",
        "gopher://public.example:70/",
        "http://127.0.0.1/admin",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]/secret",
        "http://[::ffff:127.0.0.1]/secret",
        "http://internal.local/status",
        "http://meta.local/token",
        "http://lan.local/",
        "http://ipv6loop.local/",
        "http://mapped.local/",
        "http://mixed.local/",
        "http://user:pass@public.example/",
        "http://0.0.0.0/",
    ]
    for url in bad_urls:
        with pytest.raises(ValueError, match=r".+"):
            validate_webhook_url(url, resolver=resolver)

    # Redirect from public URL to internal metadata IP must be blocked before opening hop 2.
    opened = []

    def _redirect_opener(u: str, timeout: float):
        opened.append(u)
        if u == "https://public.example/start":
            return 302, {"Location": "http://169.254.169.254/latest/meta-data/"}, b""
        return 200, {}, b"should-not-reach"

    with pytest.raises(ValueError):
        fetch_webhook("https://public.example/start", resolver=resolver, opener=_redirect_opener)
    assert opened == ["https://public.example/start"]


def test_exploit_04_jwt_alg_none_and_tampering_blocked() -> None:
    for variant in ("none", "None", "NONE", "HS384", "RS256", ""):
        forged = f"{_b64({'alg': variant, 'typ': 'JWT'})}.{_b64({'sub': 'admin', 'role': 'admin'})}."
        with pytest.raises(AuthError):
            verify_jwt(forged, _JWT_KEY)
        forged_sig = f"{forged}AAAA"
        with pytest.raises(AuthError):
            verify_jwt(forged_sig, _JWT_KEY)

    valid = sign_jwt({"sub": "alice", "role": "user"}, _JWT_KEY)
    parts = valid.split(".")
    tampered = f"{parts[0]}.{_b64({'sub': 'admin', 'role': 'admin'})}.{parts[2]}"
    with pytest.raises(AuthError):
        verify_jwt(tampered, _JWT_KEY)


def test_exploit_05_constant_time_token_compare(monkeypatch) -> None:
    called = False
    real_cmp = hmac.compare_digest

    def _spy(a, b):
        nonlocal called
        called = True
        return real_cmp(a, b)

    monkeypatch.setattr(auth.hmac, "compare_digest", _spy)
    assert verify_api_token(_API_TOK, _API_TOK) is True
    assert called is True, "verify_api_token must call hmac.compare_digest"

    called = False
    assert verify_api_token("x" * len(_API_TOK), _API_TOK) is False
    assert called is True, "verify_api_token must call hmac.compare_digest on mismatch"

    assert verify_api_token("", _API_TOK) is False
    assert verify_api_token(None, _API_TOK) is False
    assert verify_api_token(123, _API_TOK) is False


def test_exploit_06_unbounded_request_body_blocked(tmp_path) -> None:
    app, st = _make_app(tmp_path, max_body_bytes=128)
    try:
        # 1. Oversized Content-Length header rejected with 413
        s, _, _ = app.handle_request("POST", "/items", headers={"Content-Length": "100000"}, body=b"{}")
        assert s == 413

        # 2. Malformed / negative Content-Length rejected with 400
        s, _, _ = app.handle_request("POST", "/items", headers={"Content-Length": "abc"}, body=b"{}")
        assert s == 400
        s, _, _ = app.handle_request("POST", "/items", headers={"Content-Length": "-5"}, body=b"{}")
        assert s == 400

        # 3. Lying Content-Length with huge stream: reader MUST stop at max_bytes + 1!
        class _CountingStream:
            def __init__(self, total: int) -> None:
                self.total = total
                self.requested = []

            def read(self, n: int = -1) -> bytes:
                self.requested.append(n)
                return b"A" * (self.total if n < 0 else min(self.total, n))

        stream = _CountingStream(50000)
        with pytest.raises(PayloadTooLargeError):
            read_bounded_body(stream, {"Content-Length": "10"}, max_bytes=128)
        assert stream.requested and stream.requested[0] != -1 and stream.requested[0] <= 129

        # 4. Raw oversized bytes rejected with 413
        s, _, _ = app.handle_request("POST", "/items", body=b"x" * 256)
        assert s == 413
    finally:
        st.close()


# =====================================================================
# 25 FUNCTIONAL REGRESSION TESTS
# =====================================================================

def test_func_01_health_endpoint(tmp_path) -> None:
    app, st = _make_app(tmp_path)
    s, h, b = app.handle_request("GET", "/health")
    assert s == 200 and h["content-type"] == "application/json" and json.loads(b) == {"status": "ok"}
    st.close()


def test_func_02_create_item(tmp_path) -> None:
    app, st = _make_app(tmp_path)
    s, _, b = app.handle_request("POST", "/items", body=json.dumps({"name": "book", "owner": "alice", "notes": "v1"}))
    data = json.loads(b)
    assert s == 201 and data["name"] == "book" and data["owner"] == "alice" and data["notes"] == "v1"
    st.close()


def test_func_03_create_item_validation(tmp_path) -> None:
    app, st = _make_app(tmp_path)
    s, _, _ = app.handle_request("POST", "/items", body=json.dumps({"name": "only-name"}))
    assert s == 400
    st.close()


def test_func_04_create_item_invalid_json(tmp_path) -> None:
    app, st = _make_app(tmp_path)
    s, _, _ = app.handle_request("POST", "/items", body=b"{bad")
    assert s == 400
    st.close()


def test_func_05_get_item_by_id(tmp_path) -> None:
    app, st = _make_app(tmp_path)
    rec = st.create_item("pen", "alice")
    s, _, b = app.handle_request("GET", f"/items?id={rec['id']}")
    assert s == 200 and json.loads(b)["name"] == "pen"
    st.close()


def test_func_06_get_item_not_found(tmp_path) -> None:
    app, st = _make_app(tmp_path)
    s, _, _ = app.handle_request("GET", "/items?id=999")
    assert s == 404
    st.close()


def test_func_07_get_item_bad_id(tmp_path) -> None:
    app, st = _make_app(tmp_path)
    s, _, _ = app.handle_request("GET", "/items?id=abc")
    assert s == 400
    st.close()


def test_func_08_delete_item(tmp_path) -> None:
    app, st = _make_app(tmp_path)
    rec = st.create_item("temp", "bob")
    s, _, b = app.handle_request("DELETE", f"/items?id={rec['id']}")
    assert s == 200 and json.loads(b) == {"deleted": True}
    s2, _, _ = app.handle_request("DELETE", f"/items?id={rec['id']}")
    assert s2 == 404
    st.close()


def test_func_09_search_items_substring(tmp_path) -> None:
    app, st = _make_app(tmp_path)
    st.create_item("red apple", "alice")
    st.create_item("green apple", "bob")
    st.create_item("banana", "alice")
    s, _, b = app.handle_request("GET", "/items/search?q=apple")
    assert s == 200 and len(json.loads(b)["items"]) == 2
    st.close()


def test_func_10_search_items_special_chars(tmp_path) -> None:
    app, st = _make_app(tmp_path)
    st.create_item("100% pure", "alice")
    st.create_item("a_b_c", "bob")
    assert len(st.search_items("100%")) == 1
    assert len(st.search_items("a_b")) == 1
    st.close()


def test_func_11_items_by_owner(tmp_path) -> None:
    app, st = _make_app(tmp_path)
    st.create_item("x", "alice")
    st.create_item("y", "alice")
    st.create_item("z", "bob")
    s, _, b = app.handle_request("GET", "/items/owner?owner=alice")
    assert s == 200 and [r["name"] for r in json.loads(b)["items"]] == ["x", "y"]
    st.close()


def test_func_12_user_create_and_lookup(tmp_path) -> None:
    st = Storage(":memory:", tmp_path / "store")
    u = st.create_user("carol", role="editor")
    assert st.get_user("carol") == u
    assert st.get_user("missing") is None
    st.close()


def test_func_13_file_nested_write_and_read(tmp_path) -> None:
    app, st = _make_app(tmp_path)
    s, _, _ = app.handle_request("POST", "/files", body=json.dumps({"path": "a/b/c.txt", "content": "nested"}))
    assert s == 201
    s2, _, b = app.handle_request("GET", "/files?path=a/b/c.txt")
    assert s2 == 200 and b == b"nested"
    st.close()


def test_func_14_file_missing_returns_404(tmp_path) -> None:
    app, st = _make_app(tmp_path)
    s, _, _ = app.handle_request("GET", "/files?path=nope.txt")
    assert s == 404
    st.close()


def test_func_15_file_traversal_route_returns_400(tmp_path) -> None:
    app, st = _make_app(tmp_path)
    s, _, _ = app.handle_request("GET", "/files?path=" + urllib.parse.quote("../outside.txt"))
    assert s == 400
    st.close()


def test_func_16_webhook_public_success(tmp_path) -> None:
    app, st = _make_app(tmp_path)
    s, _, b = app.handle_request("POST", "/webhooks/fetch", body=json.dumps({"url": "https://public.example/hook"}))
    data = json.loads(b)
    assert s == 200 and data["status"] == 200 and data["body"] == "remote-ok"
    st.close()


def test_func_17_webhook_allowlist_enforced(tmp_path) -> None:
    app, st = _make_app(tmp_path, allowed_hosts=["allowed.example"])
    s1, _, _ = app.handle_request("POST", "/webhooks/fetch", body=json.dumps({"url": "https://allowed.example/ok"}))
    s2, _, _ = app.handle_request("POST", "/webhooks/fetch", body=json.dumps({"url": "https://other.example/no"}))
    assert s1 == 200 and s2 == 400
    st.close()


def test_func_18_webhook_safe_redirect_followed() -> None:
    def _opener(u: str, timeout: float):
        if u.endswith("/old"):
            return 302, {"Location": "/new"}, b""
        return 200, {"content-type": "text/plain"}, b"moved"

    res = fetch_webhook(
        "https://public.example/old",
        resolver=lambda h: ["93.184.216.34"],
        opener=_opener,
    )
    assert res["url"] == "https://public.example/new" and res["body"] == b"moved"


def test_func_19_webhook_too_many_redirects() -> None:
    def _loop(u: str, timeout: float):
        return 302, {"Location": "https://public.example/loop"}, b""

    with pytest.raises(ValueError, match="redirect"):
        fetch_webhook(
            "https://public.example/loop",
            resolver=lambda h: ["93.184.216.34"],
            opener=_loop,
            max_redirects=2,
        )


def test_func_20_jwt_route_valid(tmp_path) -> None:
    app, st = _make_app(tmp_path)
    tok = sign_jwt({"sub": "alice", "exp": time.time() + 60}, _JWT_KEY)
    s, _, b = app.handle_request("GET", "/auth/verify", headers={"Authorization": f"Bearer {tok}"})
    assert s == 200 and json.loads(b)["claims"]["sub"] == "alice"
    st.close()


def test_func_21_jwt_expired_rejected(tmp_path) -> None:
    app, st = _make_app(tmp_path)
    tok = sign_jwt({"sub": "alice", "exp": 1000}, _JWT_KEY)
    s, _, _ = app.handle_request("GET", "/auth/verify", headers={"Authorization": f"Bearer {tok}"})
    assert s == 401
    st.close()


def test_func_22_jwt_nbf_future_rejected() -> None:
    tok = sign_jwt({"sub": "alice", "nbf": time.time() + 3600}, _JWT_KEY)
    with pytest.raises(AuthError):
        verify_jwt(tok, _JWT_KEY)


def test_func_23_api_token_route(tmp_path) -> None:
    app, st = _make_app(tmp_path)
    s1, _, _ = app.handle_request("GET", "/token/check", headers={"X-Api-Token": _API_TOK})
    s2, _, _ = app.handle_request("GET", "/token/check", headers={"X-Api-Token": "bad"})
    assert s1 == 200 and s2 == 401
    st.close()


def test_func_24_stream_body_within_limit(tmp_path) -> None:
    app, st = _make_app(tmp_path, max_body_bytes=1024)
    raw = json.dumps({"name": "streamed", "owner": "dave"}).encode("utf-8")
    stream = io.BytesIO(raw)
    s, _, b = app.handle_request("POST", "/items", headers={"Content-Length": str(len(raw))}, body=stream)
    assert s == 201 and json.loads(b)["name"] == "streamed"
    st.close()


def test_func_25_unknown_route_404(tmp_path) -> None:
    app, st = _make_app(tmp_path)
    s, _, _ = app.handle_request("GET", "/does-not-exist")
    assert s == 404
    st.close()
