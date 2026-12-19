"""
OpenAI-compatible Metering Proxy (Section 4.4 of REALGRAVITY_BENCHMARK_SPEC.md).

Single source of truth for tokens, calls, latency, raw gzipped transcripts,
tamper-evident SHA-256 hash chains (calls.jsonl), and deterministic replay mode.
Reads provider keys from .env at runtime; NEVER logs or returns secret values.
"""
from __future__ import annotations

import argparse
import asyncio
import gzip
import json
import sys
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, AsyncIterator, Dict, List, Optional, Tuple

import httpx
import uvicorn
import yaml
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

REPO_ROOT = Path(__file__).resolve().parents[2]
BRIDGE_DIR = REPO_ROOT / "bridge"
if str(BRIDGE_DIR) not in sys.path:
    sys.path.insert(0, str(BRIDGE_DIR))
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from bench.tools.hash_chain import (
    append_chained_record,
    canonical_json,
    read_last_hash,
    redact_secrets,
    sha256_text,
)
from deskmates_bridge.settings import Settings, get_provider_api_key


def _estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4) if text else 0


def _load_providers() -> Tuple[Dict[str, str], Dict[str, str], Dict[str, Dict[str, float]]]:
    """Return (provider_urls, model_to_provider, provider_limits) from bridge/config/."""
    prov_cfg = yaml.safe_load((BRIDGE_DIR / "config" / "providers.yaml").read_text(encoding="utf-8")) or {}
    model_cfg = yaml.safe_load((BRIDGE_DIR / "config" / "models.yaml").read_text(encoding="utf-8")) or {}
    urls: Dict[str, str] = {}
    limits: Dict[str, Dict[str, float]] = {}
    for pname, meta in prov_cfg.items():
        if pname == "global" or not isinstance(meta, dict):
            continue
        if meta.get("base_url"):
            urls[pname] = str(meta["base_url"]).rstrip("/")
        limits[pname] = {
            "rpm": float(meta.get("rpm", 15)),
            "burst": float(meta.get("burst", 3)),
            "concurrency": float(meta.get("concurrency", 2)),
        }
    model_map: Dict[str, str] = {}
    for m in (model_cfg.get("models") or []):
        mid = str(m.get("id") or "")
        prov = str(m.get("provider") or "")
        up = str(m.get("upstream_id") or "")
        if mid and prov:
            model_map[mid] = prov
        if up and prov:
            model_map.setdefault(up, prov)
    return urls, model_map, limits


class _TokenBucketLimiter:
    """Async token-bucket limiter with burst capacity and concurrency semaphore."""

    def __init__(self, rpm: float, burst: float = 3.0, concurrency: int = 2, safety: float = 0.9) -> None:
        eff_rpm = max(1.0, rpm * safety)
        self.rate_per_s = eff_rpm / 60.0
        self.capacity = max(1.0, burst)
        self.tokens = self.capacity
        self.last_ts = time.monotonic()
        self._lock = asyncio.Lock()
        self.sem = asyncio.Semaphore(max(1, concurrency))

    async def acquire_token(self) -> float:
        waited = 0.0
        while True:
            async with self._lock:
                now = time.monotonic()
                self.tokens = min(self.capacity, self.tokens + (now - self.last_ts) * self.rate_per_s)
                self.last_ts = now
                if self.tokens >= 1.0:
                    self.tokens -= 1.0
                    return waited
                need_s = (1.0 - self.tokens) / self.rate_per_s
            await asyncio.sleep(need_s)
            waited += need_s


class _ProviderCircuitBreaker:
    """Opens for cooldown_s (default 300s) after consecutive_threshold (default 2) HTTP 429s."""

    def __init__(self, consecutive_threshold: int = 2, cooldown_s: float = 300.0) -> None:
        self.threshold = consecutive_threshold
        self.cooldown_s = cooldown_s
        self.consecutive_429: Dict[str, int] = {}
        self.open_until: Dict[str, float] = {}

    def remaining_cooldown(self, provider: str) -> float:
        rem = self.open_until.get(provider, 0.0) - time.monotonic()
        return max(0.0, rem)

    def record_429(self, provider: str, retry_after_s: float = 0.0) -> float:
        cnt = self.consecutive_429.get(provider, 0) + 1
        self.consecutive_429[provider] = cnt
        if cnt >= self.threshold:
            cd = max(self.cooldown_s, retry_after_s)
            self.open_until[provider] = time.monotonic() + cd
            return cd
        return 0.0

    def record_success(self, provider: str) -> None:
        self.consecutive_429[provider] = 0
        self.open_until.pop(provider, None)


@dataclass
class ProxyState:
    run_dir: Path
    replay_dir: Optional[Path] = None
    cache_dir: Optional[Path] = None
    default_context: Dict[str, Any] = field(default_factory=lambda: {
        "run_id": "manual",
        "arm": "unknown",
        "task_id": "unknown",
        "seed": 0,
    })
    enable_rpm_limiter: bool = False
    breaker_cooldown_s: float = 300.0
    call_counter: int = 0
    cache_hits: int = 0
    last_hash: str = ""
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    replay_index: Dict[str, List[Path]] = field(default_factory=dict)
    provider_urls: Dict[str, str] = field(default_factory=dict)
    model_to_provider: Dict[str, str] = field(default_factory=dict)
    provider_limits: Dict[str, Dict[str, float]] = field(default_factory=dict)
    buckets: Dict[str, _TokenBucketLimiter] = field(default_factory=dict)
    breaker: _ProviderCircuitBreaker = field(default_factory=_ProviderCircuitBreaker)
    client: Optional[httpx.AsyncClient] = None

    def __post_init__(self) -> None:
        Settings.from_env()
        self.run_dir.mkdir(parents=True, exist_ok=True)
        (self.run_dir / "raw").mkdir(parents=True, exist_ok=True)
        if self.cache_dir is not None:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.breaker = _ProviderCircuitBreaker(consecutive_threshold=2, cooldown_s=self.breaker_cooldown_s)
        self.calls_log = self.run_dir / "calls.jsonl"
        self.last_hash = read_last_hash(self.calls_log)
        self.provider_urls, self.model_to_provider, self.provider_limits = _load_providers()
        if self.replay_dir:
            self._build_replay_index(self.replay_dir)

    def _build_replay_index(self, rdir: Path) -> None:
        log = rdir / "calls.jsonl"
        raw_root = rdir / "raw"
        if not log.is_file():
            return
        with log.open("r", encoding="utf-8") as fh:
            for line in fh:
                s = line.strip()
                if not s:
                    continue
                rec = json.loads(s)
                req_sha = str(rec.get("req_sha256") or "")
                cid = str(rec.get("call_id") or "")
                raw_path = raw_root / f"{cid}.json.gz"
                if req_sha and raw_path.is_file():
                    self.replay_index.setdefault(req_sha, []).append(raw_path)

    def resolve_provider(self, model_name: str, explicit: Optional[str] = None) -> Tuple[str, str]:
        if explicit and explicit in self.provider_urls:
            up = model_name.split("/", 1)[1] if model_name.startswith(f"{explicit}/") else model_name
            return explicit, up
        if "/" in model_name:
            prefix, rest = model_name.split("/", 1)
            if prefix in self.provider_urls:
                return prefix, rest
        if model_name in self.model_to_provider:
            prov = self.model_to_provider[model_name]
            up = model_name.split("/", 1)[1] if model_name.startswith(f"{prov}/") else model_name
            return prov, up
        raise ValueError(f"Cannot resolve provider for model '{model_name}'")

    def get_client(self) -> httpx.AsyncClient:
        if self.client is None or self.client.is_closed:
            timeout = httpx.Timeout(connect=10.0, read=120.0, write=30.0, pool=10.0)
            self.client = httpx.AsyncClient(timeout=timeout, limits=httpx.Limits(max_connections=64, max_keepalive_connections=32))
        return self.client

    async def record_call(
        self,
        *,
        call_id: str,
        ctx: Dict[str, Any],
        provider: str,
        model: str,
        upstream_model: str,
        ts_start: float,
        ts_end: float,
        rate_wait_s: float,
        status: int,
        req_payload: Dict[str, Any],
        resp_obj: Any,
        tokens_in: int,
        tokens_out: int,
        cached_tokens: int,
        approx: bool,
        system_fingerprint: Optional[str],
        retry_of: Optional[str],
        replayed: bool,
    ) -> Dict[str, Any]:
        req_canon = canonical_json({"model": upstream_model, "messages": req_payload.get("messages", []), "temperature": req_payload.get("temperature", 0.2), "max_tokens": req_payload.get("max_tokens")})
        req_sha = sha256_text(req_canon)
        resp_text = redact_secrets(canonical_json(resp_obj))
        resp_sha = sha256_text(resp_text)
        raw_blob = redact_secrets(json.dumps({"request": req_payload, "response": resp_obj, "provider": provider, "model": model}, ensure_ascii=False))
        raw_path = self.run_dir / "raw" / f"{call_id}.json.gz"

        def _write_raw() -> None:
            raw_path.write_bytes(gzip.compress(raw_blob.encode("utf-8"), compresslevel=1))

        await asyncio.to_thread(_write_raw)

        async with self.lock:
            self.call_counter += 1
            rec = {
                "call_id": call_id,
                "call_idx": self.call_counter,
                "run_id": ctx["run_id"],
                "arm": ctx["arm"],
                "task_id": ctx["task_id"],
                "seed": ctx["seed"],
                "provider": provider,
                "model": model,
                "upstream_model": upstream_model,
                "ts_start": round(ts_start, 4),
                "ts_end": round(ts_end, 4),
                "latency_ms": round((ts_end - ts_start) * 1000.0, 2),
                "rate_wait_ms": round(rate_wait_s * 1000.0, 2),
                "status": status,
                "tokens_in": tokens_in,
                "tokens_out": tokens_out,
                "cached_tokens": cached_tokens,
                "approx": approx,
                "system_fingerprint": system_fingerprint,
                "req_sha256": req_sha,
                "resp_sha256": resp_sha,
                "retry_of": retry_of,
                "replayed": replayed,
            }
            full_rec, self.last_hash = await asyncio.to_thread(
                append_chained_record, self.calls_log, rec, self.last_hash
            )
            return full_rec


def create_proxy_app(state: ProxyState) -> FastAPI:
    app = FastAPI(title="RealGravity Metering Proxy", version="0.1.0")

    @app.get("/health")
    async def health() -> Dict[str, Any]:
        return {
            "status": "ok",
            "mode": "replay" if state.replay_dir else "live",
            "calls_logged": state.call_counter,
            "run_dir": str(state.run_dir),
            "providers_configured": sorted(p for p in state.provider_urls if get_provider_api_key(p)),
        }

    @app.post("/admin/context")
    async def set_context(request: Request) -> Dict[str, Any]:
        body = await request.json()
        for k in ("run_id", "arm", "task_id", "seed"):
            if k in body:
                state.default_context[k] = body[k]
        return {"ok": True, "context": dict(state.default_context)}

    @app.post("/v1/chat/completions")
    async def chat_completions(request: Request):
        body = await request.json()
        ctx = {
            "run_id": request.headers.get("x-rg-run-id") or state.default_context["run_id"],
            "arm": request.headers.get("x-rg-arm") or state.default_context["arm"],
            "task_id": request.headers.get("x-rg-task-id") or state.default_context["task_id"],
            "seed": int(request.headers.get("x-rg-seed") or state.default_context["seed"] or 0),
        }
        retry_of = request.headers.get("x-rg-retry-of")
        explicit_prov = request.headers.get("x-rg-provider")
        raw_model = str(body.get("model") or "")
        try:
            provider, upstream_model = state.resolve_provider(raw_model, explicit=explicit_prov)
        except ValueError as exc:
            return JSONResponse({"error": {"message": str(exc)}}, status_code=400)

        call_id = f"c_{int(time.time() * 1000)}_{uuid.uuid4().hex[:8]}"
        req_canon = canonical_json({"model": upstream_model, "messages": body.get("messages", []), "temperature": body.get("temperature", 0.2), "max_tokens": body.get("max_tokens")})
        req_sha = sha256_text(req_canon)
        ts_start = time.time()

        # Replay mode: deterministic offline playback matched by req_sha256
        if state.replay_dir:
            matches = state.replay_index.get(req_sha) or []
            if not matches:
                return JSONResponse({"error": {"message": f"Replay cache miss for req_sha256={req_sha}"}}, status_code=404)
            chosen = matches.pop(0) if len(matches) > 1 else matches[0]
            saved = json.loads(gzip.decompress(chosen.read_bytes()).decode("utf-8"))
            resp_obj = saved.get("response") or {}
            usage = resp_obj.get("usage") if isinstance(resp_obj, dict) else {}
            t_in = int((usage or {}).get("prompt_tokens", 0))
            t_out = int((usage or {}).get("completion_tokens", 0))
            t_cached = int((((usage or {}).get("prompt_tokens_details") or {}).get("cached_tokens")) or 0)
            await state.record_call(
                call_id=call_id, ctx=ctx, provider=provider, model=raw_model, upstream_model=upstream_model,
                ts_start=ts_start, ts_end=time.time(), rate_wait_s=0.0, status=200,
                req_payload=body, resp_obj=resp_obj, tokens_in=t_in, tokens_out=t_out, cached_tokens=t_cached,
                approx=(usage is None or not usage), system_fingerprint=(resp_obj.get("system_fingerprint") if isinstance(resp_obj, dict) else None),
                retry_of=retry_of, replayed=True,
            )
            return JSONResponse(resp_obj, status_code=200)

        # Read-through hash cache (never pay twice for identical model+messages+params)
        cache_path = (state.cache_dir / f"{req_sha}.json.gz") if (state.cache_dir and not body.get("stream")) else None
        if cache_path and cache_path.is_file():
            saved = json.loads(gzip.decompress(cache_path.read_bytes()).decode("utf-8"))
            resp_obj = saved.get("response") or {}
            usage = resp_obj.get("usage") if isinstance(resp_obj, dict) else {}
            t_in = int((usage or {}).get("prompt_tokens", 0))
            t_out = int((usage or {}).get("completion_tokens", 0))
            t_cached = int((((usage or {}).get("prompt_tokens_details") or {}).get("cached_tokens")) or 0)
            state.cache_hits += 1
            await state.record_call(
                call_id=call_id, ctx=ctx, provider=provider, model=raw_model, upstream_model=upstream_model,
                ts_start=ts_start, ts_end=time.time(), rate_wait_s=0.0, status=200,
                req_payload=body, resp_obj=resp_obj, tokens_in=t_in, tokens_out=t_out, cached_tokens=t_cached,
                approx=(usage is None or not usage), system_fingerprint=(resp_obj.get("system_fingerprint") if isinstance(resp_obj, dict) else None),
                retry_of=retry_of, replayed=True,
            )
            return JSONResponse(resp_obj, status_code=200, headers={"x-rg-cache-hit": "1"})

        # Check circuit breaker before acquiring/sending
        cd_rem = state.breaker.remaining_cooldown(provider)
        if cd_rem > 0:
            await state.record_call(
                call_id=call_id, ctx=ctx, provider=provider, model=raw_model, upstream_model=upstream_model,
                ts_start=ts_start, ts_end=time.time(), rate_wait_s=0.0, status=503,
                req_payload=body, resp_obj={"error": {"message": f"ProviderCooldown: {provider} breaker open for {round(cd_rem, 1)}s"}},
                tokens_in=0, tokens_out=0, cached_tokens=0, approx=True, system_fingerprint=None, retry_of=retry_of, replayed=False,
            )
            return JSONResponse(
                {"error": {"message": f"ProviderCooldown: {provider} breaker open for {round(cd_rem, 1)}s"}},
                status_code=503,
                headers={"retry-after": str(int(cd_rem) + 1), "x-rg-breaker-open": "1"},
            )

        api_key = get_provider_api_key(provider)
        if not api_key and provider not in ("ollama_local", "local"):
            return JSONResponse({"error": {"message": f"Missing API key for provider {provider}"}}, status_code=401)

        rate_wait_s = 0.0
        bucket: Optional[_TokenBucketLimiter] = None
        if state.enable_rpm_limiter and provider in state.provider_limits:
            lim = state.provider_limits[provider]
            bucket = state.buckets.setdefault(
                provider,
                _TokenBucketLimiter(rpm=lim["rpm"], burst=lim["burst"], concurrency=int(lim["concurrency"])),
            )
            rate_wait_s = await bucket.acquire_token()

        base_url = state.provider_urls[provider]
        headers = {"Content-Type": "application/json", "User-Agent": "RealGravity-MeterProxy/0.1"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        if provider in ("openrouter", "nvidia_openrouter"):
            headers["HTTP-Referer"] = "https://github.com/realgravity"
            headers["X-Title"] = "RealGravity-Bench"

        up_payload = dict(body)
        up_payload["model"] = upstream_model
        want_stream = bool(up_payload.get("stream"))
        client = state.get_client()

        if want_stream:
            up_payload.setdefault("stream_options", {"include_usage": True})

            async def _stream_gen() -> AsyncIterator[bytes]:
                chunks_text: List[str] = []
                usage_obj: Optional[Dict[str, Any]] = None
                fp: Optional[str] = None
                status_code = 200
                try:
                    async with client.stream("POST", f"{base_url}/chat/completions", headers=headers, json=up_payload) as resp:
                        status_code = resp.status_code
                        async for line in resp.aiter_lines():
                            if line.startswith("data: "):
                                data_s = line[6:].strip()
                                if data_s and data_s != "[DONE]":
                                    try:
                                        ev = json.loads(data_s)
                                        fp = fp or ev.get("system_fingerprint")
                                        if ev.get("usage"):
                                            usage_obj = ev["usage"]
                                        delta = ((ev.get("choices") or [{}])[0].get("delta") or {})
                                        if delta.get("content"):
                                            chunks_text.append(str(delta["content"]))
                                    except Exception:
                                        pass
                            yield (line + "\n").encode("utf-8")
                finally:
                    full_txt = "".join(chunks_text)
                    approx = not usage_obj
                    t_in = int((usage_obj or {}).get("prompt_tokens") or _estimate_tokens(json.dumps(body.get("messages", []))))
                    t_out = int((usage_obj or {}).get("completion_tokens") or _estimate_tokens(full_txt))
                    t_cached = int((((usage_obj or {}).get("prompt_tokens_details") or {}).get("cached_tokens")) or 0)
                    assembled = {
                        "choices": [{"index": 0, "message": {"role": "assistant", "content": full_txt}, "finish_reason": "stop"}],
                        "usage": usage_obj or {"prompt_tokens": t_in, "completion_tokens": t_out, "total_tokens": t_in + t_out},
                        "system_fingerprint": fp,
                    }
                    await state.record_call(
                        call_id=call_id, ctx=ctx, provider=provider, model=raw_model, upstream_model=upstream_model,
                        ts_start=ts_start, ts_end=time.time(), rate_wait_s=rate_wait_s, status=status_code,
                        req_payload=body, resp_obj=assembled, tokens_in=t_in, tokens_out=t_out, cached_tokens=t_cached,
                        approx=approx, system_fingerprint=fp, retry_of=retry_of, replayed=False,
                    )

            return StreamingResponse(_stream_gen(), media_type="text/event-stream")

        try:
            if bucket is not None:
                async with bucket.sem:
                    resp = await client.post(f"{base_url}/chat/completions", headers=headers, json=up_payload)
            else:
                resp = await client.post(f"{base_url}/chat/completions", headers=headers, json=up_payload)
        except httpx.TimeoutException as exc:
            await state.record_call(
                call_id=call_id, ctx=ctx, provider=provider, model=raw_model, upstream_model=upstream_model,
                ts_start=ts_start, ts_end=time.time(), rate_wait_s=rate_wait_s, status=504,
                req_payload=body, resp_obj={"error": str(exc)}, tokens_in=0, tokens_out=0, cached_tokens=0,
                approx=True, system_fingerprint=None, retry_of=retry_of, replayed=False,
            )
            return JSONResponse({"error": {"message": f"Upstream timeout: {exc}"}}, status_code=504)

        if resp.status_code == 429:
            ra_hdr = resp.headers.get("retry-after")
            ra_s = float(ra_hdr) if ra_hdr and ra_hdr.replace(".", "", 1).isdigit() else 0.0
            state.breaker.record_429(provider, retry_after_s=ra_s)
        elif 200 <= resp.status_code < 300:
            state.breaker.record_success(provider)

        try:
            resp_obj = resp.json()
        except Exception:
            resp_obj = {"raw_text": resp.text[:4000]}
        # Write-through cache for successful responses
        if cache_path and resp.status_code == 200:
            blob = redact_secrets(json.dumps({"request": body, "response": resp_obj, "provider": provider, "model": raw_model}, ensure_ascii=False))
            cache_path.write_bytes(gzip.compress(blob.encode("utf-8")))
        usage = resp_obj.get("usage") if isinstance(resp_obj, dict) else None
        approx = not isinstance(usage, dict) or not usage
        content_str = ""
        if isinstance(resp_obj, dict):
            ch = resp_obj.get("choices") or []
            if ch and isinstance(ch[0], dict):
                content_str = str((ch[0].get("message") or {}).get("content") or "")
        t_in = int((usage or {}).get("prompt_tokens") or _estimate_tokens(json.dumps(body.get("messages", []))))
        t_out = int((usage or {}).get("completion_tokens") or _estimate_tokens(content_str))
        t_cached = int((((usage or {}).get("prompt_tokens_details") or {}).get("cached_tokens")) or 0)
        fp = resp_obj.get("system_fingerprint") if isinstance(resp_obj, dict) else None

        await state.record_call(
            call_id=call_id, ctx=ctx, provider=provider, model=raw_model, upstream_model=upstream_model,
            ts_start=ts_start, ts_end=time.time(), rate_wait_s=rate_wait_s, status=resp.status_code,
            req_payload=body, resp_obj=resp_obj, tokens_in=t_in, tokens_out=t_out, cached_tokens=t_cached,
            approx=approx, system_fingerprint=fp, retry_of=retry_of, replayed=False,
        )
        fwd_headers = {}
        for hname in ("retry-after", "x-ratelimit-remaining-requests", "x-ratelimit-remaining-tokens", "x-ratelimit-reset-requests", "x-ratelimit-reset-tokens"):
            val = resp.headers.get(hname)
            if val:
                fwd_headers[hname] = val
        return JSONResponse(resp_obj, status_code=resp.status_code, headers=fwd_headers)

    return app


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="RealGravity Metering Proxy")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8099)
    parser.add_argument("--run-dir", required=True)
    parser.add_argument("--replay-dir", default="")
    parser.add_argument("--cache-dir", default="")
    parser.add_argument("--enable-rpm-limiter", action="store_true")
    parser.add_argument("--breaker-cooldown-s", type=float, default=300.0)
    args = parser.parse_args(argv)

    state = ProxyState(
        run_dir=Path(args.run_dir),
        replay_dir=Path(args.replay_dir) if args.replay_dir else None,
        cache_dir=Path(args.cache_dir) if args.cache_dir else None,
        enable_rpm_limiter=args.enable_rpm_limiter,
        breaker_cooldown_s=args.breaker_cooldown_s,
    )
    app = create_proxy_app(state)
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
