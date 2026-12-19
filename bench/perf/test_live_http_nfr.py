"""
Real HTTP Concurrency & RSS NFR Test (Section NFR of REALGRAVITY_BENCHMARK_SPEC.md).

Starts a live uvicorn server (meter_proxy.py) + a real local fake OpenAI upstream with
a fixed 50ms delay, fires 20 concurrent HTTP requests, and measures:
  - p50 / p95 / p99 ADDED latency (total - 50ms upstream delay)
  - error count
  - live RSS memory (MB) of the running proxy process (psutil or Windows K32 API)
"""
from __future__ import annotations

import asyncio
import ctypes
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from ctypes import wintypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import uvicorn

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _rss_mb_pid(pid: int | None = None) -> float | None:
    try:
        import psutil  # type: ignore
        return round(psutil.Process(pid or os.getpid()).memory_info().rss / (1024 * 1024), 2)
    except Exception:
        pass
    if os.name == "nt":
        class _PMC(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]
        k32 = ctypes.windll.kernel32
        fn = getattr(k32, "K32GetProcessMemoryInfo", None) or ctypes.windll.psapi.GetProcessMemoryInfo
        fn.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PMC), wintypes.DWORD]
        fn.restype = wintypes.BOOL
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        k32.OpenProcess.restype = wintypes.HANDLE
        h = k32.OpenProcess(0x0400 | 0x0010, False, pid) if pid else k32.GetCurrentProcess()
        if h:
            pmc = _PMC()
            pmc.cb = ctypes.sizeof(pmc)
            ok = fn(h, ctypes.byref(pmc), pmc.cb)
            if pid:
                k32.CloseHandle(h)
            if ok:
                return round(pmc.WorkingSetSize / (1024 * 1024), 2)
    return None


DELAY_S = 0.05


class _DelayedUpstreamHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length") or "0")
        _ = self.rfile.read(length)
        time.sleep(DELAY_S)
        body = json.dumps({
            "id": "fake-http-nfr",
            "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 12, "completion_tokens": 2, "total_tokens": 14},
        }).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def _pct(vals: list[float], q: float) -> float:
    s = sorted(vals)
    return round(s[min(len(s) - 1, max(0, int(round(q * (len(s) - 1)))))], 2)


async def _run_test() -> dict:
    from bench.tools.meter_proxy import ProxyState, create_proxy_app

    up_srv = ThreadingHTTPServer(("127.0.0.1", 0), _DelayedUpstreamHandler)
    up_port = up_srv.server_address[1]
    t_up = threading.Thread(target=up_srv.serve_forever, daemon=True)
    t_up.start()

    proxy_port = 8197
    with tempfile.TemporaryDirectory(prefix="rg_http_nfr_") as tmp:
        state = ProxyState(run_dir=Path(tmp))
        state.provider_urls["nvidia"] = f"http://127.0.0.1:{up_port}"
        os.environ.setdefault("NVIDIA_API_KEY", "fake-local-nfr-key")
        app = create_proxy_app(state)
        cfg = uvicorn.Config(app, host="127.0.0.1", port=proxy_port, log_level="error")
        srv = uvicorn.Server(cfg)
        t_px = threading.Thread(target=srv.run, daemon=True)
        t_px.start()
        for _ in range(40):
            try:
                if httpx.get(f"http://127.0.0.1:{proxy_port}/health", timeout=1.0).status_code == 200:
                    break
            except Exception:
                await asyncio.sleep(0.1)

        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                # 1 warm-up call to initialize HTTP keep-alive pool (cold-start tracked separately in NFR-P13).
                await client.post(
                    f"http://127.0.0.1:{proxy_port}/v1/chat/completions",
                    headers={"X-RG-Run-Id": "nfr_http", "X-RG-Arm": "warmup", "X-RG-Task-Id": "warmup", "X-RG-Seed": "0"},
                    json={"model": "nvidia/fake", "messages": [{"role": "user", "content": "warmup"}], "max_tokens": 8},
                )

                async def _one(i: int) -> tuple[bool, float]:
                    t0 = time.perf_counter()
                    r = await client.post(
                        f"http://127.0.0.1:{proxy_port}/v1/chat/completions",
                        headers={"X-RG-Run-Id": "nfr_http", "X-RG-Arm": "load", "X-RG-Task-Id": f"t{i}", "X-RG-Seed": "0"},
                        json={"model": "nvidia/fake", "messages": [{"role": "user", "content": "ping " * 20}], "max_tokens": 8},
                    )
                    added_ms = max(0.0, (time.perf_counter() - t0 - DELAY_S) * 1000.0)
                    return r.status_code == 200, added_ms

                results = await asyncio.gather(*[_one(i) for i in range(20)])
            ok_cnt = sum(1 for ok, _ in results if ok)
            added = [ms for ok, ms in results if ok]
            rss_mb = _rss_mb_pid()
            out = {
                "id": "NFR-HTTP-20C",
                "kind": "live_http_loopback",
                "concurrent_clients": 20,
                "upstream_delay_ms": int(DELAY_S * 1000),
                "succeeded": ok_cnt,
                "errors": 20 - ok_cnt,
                "added_p50_ms": _pct(added, 0.50),
                "added_p95_ms": _pct(added, 0.95),
                "added_p99_ms": _pct(added, 0.99),
                "target_added_p95_ms": 500.0,
                "rss_mb": rss_mb,
                "limit_rss_mb": 300.0,
                "pass": ok_cnt == 20 and _pct(added, 0.95) < 500.0 and (rss_mb is None or rss_mb < 300.0),
            }
            out_p = REPO_ROOT / "bench" / "results" / "nfr" / "http_nfr_latest.json"
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_text(json.dumps(out, indent=2), encoding="utf-8")
            return out
        finally:
            srv.should_exit = True
            up_srv.shutdown()


if __name__ == "__main__":
    res = asyncio.run(_run_test())
    print(json.dumps(res, indent=2))
    raise SystemExit(0 if res["pass"] else 1)
