"""Contract tests for bench metering proxy: token bucket, 2-429 circuit breaker, read/write hash cache, and fail-fast."""
from __future__ import annotations

import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from bench.tools.meter_proxy import ProxyState, _ProviderCircuitBreaker, _TokenBucketLimiter, create_proxy_app
from bench.analysis.stats_v2 import balanced_accuracy, clopper_pearson_ci, exact_sign_test_p, paired_sign_flip_p


def test_clopper_pearson_and_balanced_accuracy() -> None:
    lo3, hi3 = clopper_pearson_ci(3, 3)
    assert 0.29 <= lo3 <= 0.30 and hi3 == 1.0
    lo12, hi12 = clopper_pearson_ci(0, 12)
    assert lo12 == 0.0 and 0.26 <= hi12 <= 0.27
    # Constant all-FAIL predictor has balanced accuracy exactly 0.5
    assert balanced_accuracy(tp=0, fp=0, tn=9, fn=7) == 0.5
    assert balanced_accuracy(tp=2, fp=2, tn=4, fn=0) == 0.8333
    assert exact_sign_test_p(3, 0) == 0.25
    assert paired_sign_flip_p([0.6, 0.2, 0.25]) == 0.25


def test_circuit_breaker_opens_after_two_consecutive_429s() -> None:
    br = _ProviderCircuitBreaker(consecutive_threshold=2, cooldown_s=300.0)
    assert br.remaining_cooldown("nvidia") == 0.0
    assert br.record_429("nvidia") == 0.0
    assert br.remaining_cooldown("nvidia") == 0.0
    assert br.record_429("nvidia") >= 300.0
    assert br.remaining_cooldown("nvidia") > 290.0
    br.record_success("nvidia")
    assert br.remaining_cooldown("nvidia") == 0.0


@pytest.mark.asyncio
async def test_proxy_cache_hit_and_breaker_short_circuit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    hits = {"count": 0, "mode": "ok"}

    class _FakeUp(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args) -> None:  # noqa: A002
            return

        def do_POST(self) -> None:  # noqa: N802
            hits["count"] += 1
            _ = self.rfile.read(int(self.headers.get("Content-Length") or "0"))
            if hits["mode"] == "429":
                body = json.dumps({"error": "rate limit"}).encode("utf-8")
                self.send_response(429)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            body = json.dumps({
                "id": "fake",
                "choices": [{"index": 0, "message": {"role": "assistant", "content": "cached_ok"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12},
            }).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), _FakeUp)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    monkeypatch.setenv("NVIDIA_API_KEY", "test-key-local-only")
    try:
        state = ProxyState(
            run_dir=tmp_path / "run",
            cache_dir=tmp_path / "cache",
            enable_rpm_limiter=True,
            breaker_cooldown_s=60.0,
        )
        state.provider_urls["nvidia"] = f"http://127.0.0.1:{port}"
        app = create_proxy_app(state)
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            payload = {"model": "nvidia/qwen/qwen4-35b-a3b", "messages": [{"role": "user", "content": "hello"}], "max_tokens": 8}
            r1 = await client.post("/v1/chat/completions", json=payload)
            assert r1.status_code == 200 and hits["count"] == 1
            r2 = await client.post("/v1/chat/completions", json=payload)
            assert r2.status_code == 200 and r2.headers.get("x-rg-cache-hit") == "1"
            assert hits["count"] == 1  # Never paid twice!

            # 2 consecutive 429s open the circuit breaker; 3rd call returns 503 immediately without hitting upstream.
            hits["mode"] = "429"
            p2 = {"model": "nvidia/qwen/qwen4-35b-a3b", "messages": [{"role": "user", "content": "b1"}], "max_tokens": 8}
            p3 = {"model": "nvidia/qwen/qwen4-35b-a3b", "messages": [{"role": "user", "content": "b2"}], "max_tokens": 8}
            p4 = {"model": "nvidia/qwen/qwen4-35b-a3b", "messages": [{"role": "user", "content": "b3"}], "max_tokens": 8}
            assert (await client.post("/v1/chat/completions", json=p2)).status_code == 429
            assert (await client.post("/v1/chat/completions", json=p3)).status_code == 429
            assert hits["count"] == 3
            r_cd = await client.post("/v1/chat/completions", json=p4)
            assert r_cd.status_code == 503 and r_cd.headers.get("x-rg-breaker-open") == "1"
            assert hits["count"] == 3  # Blocked without hitting upstream!
    finally:
        srv.shutdown()
