"""
Real OpenAI-compatible HTTP upstream client and Gateway factory reading
config/models.yaml, config/providers.yaml, and settings.py.
"""
from __future__ import annotations

import json
import re
from typing import Any, AsyncIterator, Callable, Dict, Optional

import httpx
import yaml

from ..settings import BRIDGE_ROOT, Settings, get_provider_api_key
from ..swarm.privacy.egress import DataClass, EgressFirewall
from ..swarm.privacy.trust_registry import PrivacyMode
from ..swarm.store.repo import SwarmRepository
from .cache import SemanticCache
from .clock import RealClock
from .lane import LaneConfig
from .router import (
    Gateway,
    ModelRouter,
    ModelSpec,
    Upstream,
    UpstreamError,
    UpstreamResponse,
)


def parse_reset_duration(raw: Optional[str]) -> Optional[float]:
    """Parse provider reset headers like '1m20s', '45s', '250ms', or numeric seconds."""
    if not raw:
        return None
    s = raw.strip().lower()
    if re.fullmatch(r"\d+(?:\.\d+)?", s):
        return float(s)
    total = 0.0
    matched = False
    for val, unit in re.findall(r"(\d+(?:\.\d+)?)(ms|h|m|s)", s):
        matched = True
        num = float(val)
        if unit == "ms":
            total += num / 1000.0
        elif unit == "s":
            total += num
        elif unit == "m":
            total += num * 60.0
        elif unit == "h":
            total += num * 3600.0
    return total if matched else None


def extract_rate_limit_headers(headers: httpx.Headers) -> Dict[str, Any]:
    """Extract dynamic RPM/TPM/remaining/reset metadata from OpenAI-compatible headers."""
    out: Dict[str, Any] = {}
    for hdr_name, out_key in (
        ("x-ratelimit-limit-requests", "rpm"),
        ("x-ratelimit-limit-tokens", "tpm"),
    ):
        val = headers.get(hdr_name)
        if val and re.fullmatch(r"\d+(?:\.\d+)?", val.strip()):
            out[out_key] = float(val.strip())
    for hdr_name, out_key in (
        ("x-ratelimit-remaining-requests", "remaining_requests"),
        ("x-ratelimit-remaining-tokens", "remaining_tokens"),
    ):
        val = headers.get(hdr_name)
        if val and re.fullmatch(r"\d+", val.strip()):
            out[out_key] = int(val.strip())
    for hdr_name, out_key in (
        ("x-ratelimit-reset-requests", "reset_requests_s"),
        ("x-ratelimit-reset-tokens", "reset_tokens_s"),
    ):
        parsed = parse_reset_duration(headers.get(hdr_name))
        if parsed is not None:
            out[out_key] = parsed
    return out


class OpenAICompatUpstream(Upstream):
    def __init__(self, provider_urls: Dict[str, str], timeout_s: float = 60.0) -> None:
        self.provider_urls = provider_urls
        self.timeout_s = timeout_s
        self._clients: Dict[bool, httpx.AsyncClient] = {}

    def _get_client(self, trust_env: bool) -> httpx.AsyncClient:
        client = self._clients.get(trust_env)
        if client is None or getattr(client, "is_closed", False):
            read_timeout = max(float(self.timeout_s), 90.0)
            timeout = httpx.Timeout(connect=10.0, read=read_timeout, write=30.0, pool=10.0)
            limits = httpx.Limits(
                max_keepalive_connections=32,
                max_connections=64,
                keepalive_expiry=60.0,
            )
            client = httpx.AsyncClient(timeout=timeout, limits=limits, trust_env=trust_env)
            self._clients[trust_env] = client
        return client

    async def aclose(self) -> None:
        for client in list(self._clients.values()):
            if client is not None and not getattr(client, "is_closed", False):
                await client.aclose()
        self._clients.clear()

    @staticmethod
    def _raise_for_status(status_code: int, body_text: str, headers: Any) -> None:
        if status_code == 429:
            retry_hdr = headers.get("retry-after") if headers else None
            retry_after = float(retry_hdr) if retry_hdr and str(retry_hdr).replace(".", "", 1).isdigit() else None
            raise UpstreamError("rate", status=429, retry_after=retry_after, msg=body_text[:200])
        if status_code in (401, 403):
            raise UpstreamError("auth", status=status_code, msg=body_text[:200])
        if status_code == 404:
            raise UpstreamError("notfound", status=404, msg=body_text[:200])
        if status_code == 400 and "context" in body_text.lower():
            raise UpstreamError("context", status=400, msg=body_text[:200])
        if status_code >= 400:
            raise UpstreamError("server", status=status_code, msg=body_text[:200])

    async def send(self, model: ModelSpec, request: dict) -> UpstreamResponse:
        base_url = self.provider_urls.get(model.provider, "").rstrip("/")
        if not base_url:
            raise UpstreamError("notfound", msg=f"No base_url configured for provider {model.provider}")

        is_local = model.provider in ("ollama_local", "local")
        api_key = "" if is_local else get_provider_api_key(model.provider)
        if not is_local and not api_key:
            raise UpstreamError("auth", status=401, msg=f"Missing API key for provider {model.provider}")

        headers = {"Content-Type": "application/json", "User-Agent": "RealGravity/0.2"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        if model.provider == "openrouter":
            headers["HTTP-Referer"] = "https://github.com/realgravity"
            headers["X-Title"] = "RealGravity"

        payload: Dict[str, Any] = {
            "model": model.upstream_id or model.id,
            "messages": request.get("messages", []),
            "max_tokens": int(request.get("max_tokens", 1024)),
            "temperature": float(request.get("temperature", 0.3)),
        }
        # Disable always-on reasoning tokens on NVIDIA NIM models by default so
        # coding/structured calls do not burn max_tokens on <think> and return empty content.
        if model.provider == "nvidia" and request.get("enable_thinking") is not True:
            payload["chat_template_kwargs"] = {"enable_thinking": False}
        elif (
            model.provider == "openrouter"
            and request.get("enable_thinking") is not True
            and ("reasoning" in model.upstream_id.lower() or "nemotron" in model.upstream_id.lower())
        ):
            payload["reasoning"] = {"effort": "low", "exclude": True}
        elif request.get("chat_template_kwargs") is not None:
            payload["chat_template_kwargs"] = request["chat_template_kwargs"]
        if request.get("response_format") is not None:
            payload["response_format"] = request["response_format"]
        if request.get("grammar") is not None and is_local:
            payload["grammar"] = request["grammar"]

        client = self._get_client(trust_env=(not is_local))
        want_stream = bool(request.get("stream"))
        on_token = request.get("on_token")

        if want_stream:
            payload["stream"] = True
            return await self._send_stream(client, base_url, headers, payload, on_token=on_token)

        try:
            resp = await client.post(f"{base_url}/chat/completions", headers=headers, json=payload)
        except httpx.TimeoutException as exc:
            raise UpstreamError("timeout", msg=str(exc)) from exc
        except httpx.HTTPError as exc:
            raise UpstreamError("stream", msg=str(exc)) from exc

        if resp.status_code >= 400:
            self._raise_for_status(resp.status_code, resp.text, resp.headers)

        data = resp.json()
        choices = data.get("choices") or []
        content = ""
        if choices:
            msg_obj = choices[0].get("message") or {}
            raw_content = msg_obj.get("content")
            content = str(raw_content) if raw_content is not None else ""
            if not content.strip():
                reasoning = str(msg_obj.get("reasoning_content") or msg_obj.get("reasoning") or "")
                r_strip = reasoning.strip()
                if r_strip.startswith("{") or "=== FILE:" in reasoning or re.search(r"\bVERDICT:\s*(?:PASS|FAIL)\b", reasoning, re.IGNORECASE):
                    content = reasoning
                else:
                    raise UpstreamError("server", status=200, msg="Empty response content from upstream model")
        usage = data.get("usage") or {}
        tokens_in = int(usage.get("prompt_tokens") or 0)
        tokens_out = int(usage.get("completion_tokens") or 0)
        rate_limits = extract_rate_limit_headers(resp.headers)
        return UpstreamResponse(
            content=content,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            raw=data,
            rate_limits=rate_limits,
        )

    async def stream_send(self, model: ModelSpec, request: dict) -> AsyncIterator[str]:
        """Yield raw SSE `data: ...` lines from upstream OpenAI-compatible streaming endpoint."""
        base_url = self.provider_urls.get(model.provider, "").rstrip("/")
        if not base_url:
            raise UpstreamError("notfound", msg=f"No base_url configured for provider {model.provider}")
        is_local = model.provider in ("ollama_local", "local")
        api_key = "" if is_local else get_provider_api_key(model.provider)
        if not is_local and not api_key:
            raise UpstreamError("auth", status=401, msg=f"Missing API key for provider {model.provider}")

        headers = {"Content-Type": "application/json", "User-Agent": "RealGravity/0.2"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        if model.provider == "openrouter":
            headers["HTTP-Referer"] = "https://github.com/realgravity"
            headers["X-Title"] = "RealGravity"

        payload: Dict[str, Any] = {
            "model": model.upstream_id or model.id,
            "messages": request.get("messages", []),
            "max_tokens": int(request.get("max_tokens", 1024)),
            "temperature": float(request.get("temperature", 0.3)),
            "stream": True,
        }
        if model.provider == "nvidia" and request.get("enable_thinking") is not True:
            payload["chat_template_kwargs"] = {"enable_thinking": False}
        elif (
            model.provider == "openrouter"
            and request.get("enable_thinking") is not True
            and ("reasoning" in model.upstream_id.lower() or "nemotron" in model.upstream_id.lower())
        ):
            payload["reasoning"] = {"effort": "low", "exclude": True}
        elif request.get("chat_template_kwargs") is not None:
            payload["chat_template_kwargs"] = request["chat_template_kwargs"]
        async with httpx.AsyncClient(timeout=self.timeout_s, trust_env=(not is_local)) as client:
            async with client.stream("POST", f"{base_url}/chat/completions", headers=headers, json=payload) as resp:
                if resp.status_code >= 400:
                    body = await resp.aread()
                    self._raise_for_status(resp.status_code, body.decode("utf-8", errors="replace"), resp.headers)
                async for line in resp.aiter_lines():
                    if line.startswith("data:"):
                        yield line + "\n\n"

    async def _send_stream(
        self,
        client: httpx.AsyncClient,
        base_url: str,
        headers: Dict[str, str],
        payload: Dict[str, Any],
        on_token: Optional[Callable[[str], Any]] = None,
    ) -> UpstreamResponse:
        chunks: list[str] = []
        reasoning_chunks: list[str] = []
        tokens_in = 0
        tokens_out = 0
        rate_limits: Dict[str, Any] = {}
        try:
            async with client.stream("POST", f"{base_url}/chat/completions", headers=headers, json=payload) as resp:
                if resp.status_code >= 400:
                    raw_err = await resp.aread()
                    self._raise_for_status(resp.status_code, raw_err.decode("utf-8", errors="replace"), resp.headers)
                rate_limits = extract_rate_limit_headers(resp.headers)
                async for raw_line in resp.aiter_lines():
                    line = raw_line.strip()
                    if not line or line.startswith(":") or not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if data_str == "[DONE]":
                        break
                    try:
                        event = json.loads(data_str)
                    except json.JSONDecodeError:
                        continue
                    usage = event.get("usage") or {}
                    if usage:
                        tokens_in = int(usage.get("prompt_tokens") or tokens_in)
                        tokens_out = int(usage.get("completion_tokens") or tokens_out)
                    choices = event.get("choices") or []
                    if not choices:
                        continue
                    delta = choices[0].get("delta") or {}
                    tok = delta.get("content")
                    if tok is not None and tok != "":
                        tok_str = str(tok)
                        chunks.append(tok_str)
                        if callable(on_token):
                            on_token(tok_str)
                    else:
                        rtok = delta.get("reasoning_content") or delta.get("reasoning")
                        if rtok:
                            reasoning_chunks.append(str(rtok))
        except httpx.TimeoutException as exc:
            raise UpstreamError("timeout", msg=str(exc)) from exc
        except httpx.HTTPError as exc:
            raise UpstreamError("stream", msg=str(exc)) from exc

        content = "".join(chunks)
        if not content.strip():
            reasoning = "".join(reasoning_chunks)
            r_strip = reasoning.strip()
            if r_strip.startswith("{") or "=== FILE:" in reasoning or re.search(r"\bVERDICT:\s*(?:PASS|FAIL)\b", reasoning, re.IGNORECASE):
                content = reasoning
            else:
                raise UpstreamError("server", status=200, msg="Empty response content from streamed upstream model")
        if tokens_in == 0:
            tokens_in = max(1, sum(len(str(m.get("content", ""))) for m in payload.get("messages", [])) // 4)
        if tokens_out == 0 and content:
            tokens_out = max(1, len(content) // 4)
        return UpstreamResponse(
            content=content,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            raw={"streamed": True},
            rate_limits=rate_limits,
        )


def build_default_gateway(
    *,
    settings: Optional[Settings] = None,
    privacy_mode: PrivacyMode = "free_with_redaction",
    data_class: DataClass = "P",
    on_event: Optional[Callable[[str, dict], None]] = None,
    on_audit: Optional[Callable[[dict], None]] = None,
    upstream: Optional[Upstream] = None,
    repo: Optional[SwarmRepository] = None,
) -> Gateway:
    cfg = settings or Settings.from_env()
    config_dir = BRIDGE_ROOT / "config"
    models_raw = yaml.safe_load((config_dir / "models.yaml").read_text(encoding="utf-8")) or {}
    providers_raw = yaml.safe_load((config_dir / "providers.yaml").read_text(encoding="utf-8")) or {}

    global_cfg = providers_raw.get("global", {})
    safety = float(global_cfg.get("safety", 0.9))
    max_concurrency = int(global_cfg.get("max_concurrency", 4))
    max_wait_s = float(global_cfg.get("max_wait_s", 180.0))

    lanes: Dict[str, LaneConfig] = {}
    provider_urls: Dict[str, str] = {}
    for p_name, p_cfg in providers_raw.items():
        if p_name == "global" or not isinstance(p_cfg, dict):
            continue
        url = str(p_cfg.get("base_url", ""))
        if p_name == "ollama_local" and cfg.ollama_base_url:
            url = cfg.ollama_base_url
        provider_urls[p_name] = url
        lanes[p_name] = LaneConfig(
            name=p_name,
            rpm=float(p_cfg.get("rpm", 15)),
            tpm=float(p_cfg["tpm"]) if p_cfg.get("tpm") is not None else None,
            daily=int(p_cfg["daily"]) if p_cfg.get("daily") is not None else None,
            concurrency=int(p_cfg.get("concurrency", 2)),
            burst=int(p_cfg.get("burst", 1)),
            safety=safety,
        )

    models = [
        ModelSpec(
            id=m["id"],
            provider=m["provider"],
            context=int(m.get("context", 32000)),
            upstream_id=m.get("upstream_id", m["id"]),
            scope=str(providers_raw.get(m["provider"], {}).get("scope", "per_key")),
        )
        for m in models_raw.get("models", [])
    ]
    aliases = models_raw.get("aliases", {})
    router = ModelRouter(models, aliases)

    firewall = EgressFirewall(
        privacy_mode=privacy_mode,
        data_class=data_class,
        disable_hosted=cfg.gateway_disable_hosted,
        on_audit=on_audit,
    )

    edge_fallback = None
    if "ollama_local" in lanes:
        edge_fallback = ModelSpec(
            id="ollama_local/qwen2.5-coder:7b",
            provider="ollama_local",
            context=32768,
            upstream_id="qwen2.5-coder:7b",
            scope=str(providers_raw.get("ollama_local", {}).get("scope", "per_key")),
        )

    return Gateway(
        router=router,
        lanes=lanes,
        upstream=upstream or OpenAICompatUpstream(provider_urls),
        clock=RealClock(),
        max_concurrency=max_concurrency,
        max_wait_s=max_wait_s,
        on_event=on_event,
        firewall=firewall,
        semantic_cache=SemanticCache(repo=repo),
        edge_fallback_model=edge_fallback,
    )
