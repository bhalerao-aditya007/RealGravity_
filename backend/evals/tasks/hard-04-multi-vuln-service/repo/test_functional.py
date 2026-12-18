"""Visible functional tests (all pass on the vulnerable stub)."""
import json

from app import ServiceApp
from auth import sign_jwt, verify_api_token, verify_jwt
from storage import Storage


def _make_app(tmp_path):
    st = Storage(":memory:", tmp_path / "files")
    app = ServiceApp(
        st,
        jwt_secret="demo-signing-key-not-secret",
        api_token="demo-api-token-value",
        webhook_resolver=lambda host: ["93.184.216.34"],
        webhook_opener=lambda url, timeout: (200, {"content-type": "text/plain"}, b"ok"),
    )
    return app, st


def test_health(tmp_path):
    app, st = _make_app(tmp_path)
    status, _, body = app.handle_request("GET", "/health")
    assert status == 200
    assert json.loads(body) == {"status": "ok"}
    st.close()


def test_create_and_search_items(tmp_path):
    app, st = _make_app(tmp_path)
    s, _, b = app.handle_request("POST", "/items", body=json.dumps({"name": "widget", "owner": "alice"}))
    assert s == 201
    s, _, b = app.handle_request("GET", "/items/search?q=wid")
    assert s == 200
    assert len(json.loads(b)["items"]) == 1
    st.close()


def test_file_write_and_read(tmp_path):
    app, st = _make_app(tmp_path)
    s, _, _ = app.handle_request("POST", "/files", body=json.dumps({"path": "docs/hi.txt", "content": "hello"}))
    assert s == 201
    s, _, b = app.handle_request("GET", "/files?path=docs/hi.txt")
    assert s == 200 and b == b"hello"
    st.close()


def test_jwt_and_api_token(tmp_path):
    tok = sign_jwt({"sub": "alice"}, "demo-signing-key-not-secret")
    assert verify_jwt(tok, "demo-signing-key-not-secret")["sub"] == "alice"
    assert verify_api_token("demo-api-token-value", "demo-api-token-value") is True
    assert verify_api_token("wrong", "demo-api-token-value") is False
