"""
Real OpenAI-compatible HTTP upstream client and Gateway factory reading
config/models.yaml, config/providers.yaml, and settings.py.
"""
from __future__ import annotations
from pathlib import Path
from typing import Any, Callable, Dict, Optional
import json
import httpx
import yaml
from .cache import SemanticCache
from .clock import RealClock
from .lane import LaneConfig
from .router import Gateway, ModelRouter, ModelSpec, Upstream, UpstreamError, UpstreamResponse
from ..settings import BRIDGE_ROOT, Settings, get_provider_api_key
from ..swarm.privacy.egress import DataClass, EgressFirewall
from ..swarm.privacy.trust_registry import PrivacyMode
from ..swarm.store.repo import SwarmRepository


class OpenAICompatUpstream(Upstream):
    def __init__(self, provider_urls: Dict[str, str], timeout_s: float = 120.0) -> None:
        self.provider_urls = provider_urls
        self.timeout_s = timeout_s
        self._clients: Dict[bool, httpx.AsyncClient] = {}

    def _get_client(self, trust_env: bool) -> httpx.AsyncClient:
        client = self._clients.get(trust_env)
        if client is None or getattr(client, "is_closed", False):
            read_timeout = max(float(self.timeout_s), 60.0)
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
                if reasoning.strip().startswith("{"):
                    content = reasoning
                else:
                    raise UpstreamError("server", status=200, msg="Empty response content from upstream model")
        usage = data.get("usage") or {}
        tokens_in = int(usage.get("prompt_tokens") or 0)
        tokens_out = int(usage.get("completion_tokens") or 0)
        return UpstreamResponse(content=content, tokens_in=tokens_in, tokens_out=tokens_out, raw=data)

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
        try:
            async with client.stream("POST", f"{base_url}/chat/completions", headers=headers, json=payload) as resp:
                if resp.status_code >= 400:
                    raw_err = await resp.aread()
                    self._raise_for_status(resp.status_code, raw_err.decode("utf-8", errors="replace"), resp.headers)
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
            if reasoning.strip().startswith("{"):
                content = reasoning
            else:
                raise UpstreamError("server", status=200, msg="Empty response content from streamed upstream model")
        if tokens_out == 0 and content:
            tokens_out = max(1, len(content) // 4)
        return UpstreamResponse(content=content, tokens_in=tokens_in, tokens_out=tokens_out, raw={"streamed": True})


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
