"""Model router + resilient call engine with mandatory Egress Firewall middleware."""
from __future__ import annotations
import asyncio
import itertools
import random
from dataclasses import dataclass, field
from typing import Any, Callable, Protocol
from .breaker import CircuitBreaker
from .cache import SemanticCache
from .clock import Clock
from .estimator import TokenEstimator
from .lane import GatewayBusy, Hub, LaneConfig, ProviderLane
from ..swarm.privacy.egress import (
    DataClass,
    EgressFirewall,
    EgressFirewallViolation,
)


class ContextTooLong(Exception):
    """No model in the chain can hold this prompt. The caller must compress (map-reduce) or fail clearly."""


class AllModelsFailed(Exception):
    def __init__(self, last: Exception | None, tried: list[str]) -> None:
        super().__init__(f"all models failed: {tried} (last: {last})")
        self.last, self.tried = last, tried


class UpstreamError(Exception):
    """kind: rate | server | timeout | context | auth | notfound | stream"""
    def __init__(self, kind: str, status: int | None = None, retry_after: float | None = None, msg: str = "") -> None:
        super().__init__(msg or f"{kind} {status}")
        self.kind, self.status, self.retry_after = kind, status, retry_after


@dataclass
class UpstreamResponse:
    content: str
    tokens_in: int
    tokens_out: int
    raw: Any = None
    rate_limits: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ModelSpec:
    id: str            # fully qualified, e.g. "openrouter/google/gemma-4-31b-it:free"
    provider: str      # lane family, e.g. "openrouter"
    context: int       # EFFECTIVE context window in tokens
    upstream_id: str = ""
    scope: str = "per_key"   # "per_key" -> one lane per provider; "per_model" -> one lane per model


class Upstream(Protocol):
    async def send(self, model: ModelSpec, request: dict) -> UpstreamResponse: ...


class ModelRouter:
    def __init__(self, models: list[ModelSpec], aliases: dict[str, list[str]]) -> None:
        self.models = {m.id: m for m in models}
        self.aliases = aliases
        for a, chain in aliases.items():
            for mid in chain:
                if mid not in self.models:
                    raise ValueError(f"alias {a!r} references unknown model {mid!r}")

    def chain(self, alias: str) -> list[ModelSpec]:
        if alias in self.aliases:
            return [self.models[m] for m in self.aliases[alias]]
        if alias in self.models:
            return [self.models[alias]]
        raise KeyError(f"unknown alias or model: {alias}")

    def chain_for_request(
        self,
        alias: str,
        preferred_model: str | None = None,
        complexity_tier: str | None = None,
    ) -> list[ModelSpec]:
        effective_alias = alias
        if not preferred_model:
            if complexity_tier == "low" and "fast" in self.aliases and alias in ("code", "lead", "qa", "triage"):
                effective_alias = "fast"
            elif complexity_tier == "high" and "manager_escalation" in self.aliases and alias in ("manager", "lead"):
                effective_alias = "manager_escalation"
        base = self.chain(effective_alias)
        if preferred_model and preferred_model in self.models:
            pref = self.models[preferred_model]
            return [pref] + [m for m in base if m.id != pref.id]
        return base


class Gateway:
    CONTEXT_USE = 0.85            # admit a prompt only if prompt + max_tokens <= 85 % of the window
    RATE_RETRIES_PER_MODEL = 2
    SERVER_RETRIES_PER_MODEL = 2

    def __init__(
        self,
        router: ModelRouter,
        lanes: dict[str, LaneConfig],
        upstream: Upstream,
        clock: Clock,
        *,
        max_concurrency: int = 4,
        max_wait_s: float = 180.0,
        estimator: TokenEstimator | None = None,
        on_event: Callable[[str, dict], None] | None = None,
        rng: random.Random | None = None,
        poll_s: float = 0.05,
        firewall: EgressFirewall | None = None,
        semantic_cache: SemanticCache | None = None,
        edge_fallback_model: ModelSpec | None = None,
    ) -> None:
        self.router, self.upstream, self.clock = router, upstream, clock
        self.max_wait_s = max_wait_s
        self.estimator = estimator or TokenEstimator()
        self.on_event = on_event or (lambda t, p: None)
        self.rng = rng or random.Random(11)
        self.hub = Hub(clock, max_concurrency)
        self.lane_cfgs, self._poll = lanes, poll_s
        self.breakers: dict[str, CircuitBreaker] = {}
        self.dead_providers: set[str] = set()
        self._ids = itertools.count(1)
        self._last_gate = (0.0, None)
        self._paused = False
        # Mandatory fail-closed egress firewall middleware (H9)
        self.firewall = firewall or EgressFirewall()
        self.semantic_cache = semantic_cache
        self.edge_fallback_model = edge_fallback_model
        self.stats: dict[str, int] = {
            "cache_hits": 0,
            "cache_misses": 0,
            "tokens_saved": 0,
            "edge_fallbacks": 0,
            "complexity_routes": 0,
        }

    @property
    def is_paused(self) -> bool:
        return self._paused

    def pause(self) -> None:
        self._paused = True
        if hasattr(self.clock, "pause_elapsed"):
            self.clock.pause_elapsed()
        for lane in self.hub.lanes.values():
            lane.paused = True

    def resume(self) -> None:
        self._paused = False
        if hasattr(self.clock, "resume_elapsed"):
            self.clock.resume_elapsed()
        for lane in self.hub.lanes.values():
            lane.paused = False
            lane._refill()
            lane.wake()
            lane._changed()

    # ---- lanes ------------------------------------------------------------------------------
    def lane_for(self, model: ModelSpec) -> ProviderLane:
        key = f"{model.provider}:{model.id}" if model.scope == "per_model" else model.provider
        lane = self.hub.lanes.get(key)
        if lane is None:
            base = self.lane_cfgs[model.provider]
            cfg = LaneConfig(**{**base.__dict__, "name": key})
            lane = ProviderLane(cfg, self.clock, self.hub, self.rng, self._poll)
            lane.paused = self._paused
            lane.on_change = self._emit_gate
        return lane

    def _breaker(self, model: ModelSpec) -> CircuitBreaker:
        return self.breakers.setdefault(model.id, CircuitBreaker(self.clock))

    def clear_dead_provider(self, provider: str) -> None:
        self.dead_providers.discard(provider)
        for mid, m in self.router.models.items():
            if m.provider == provider:
                self.breakers.pop(mid, None)

    def reset_dead_providers(self) -> None:
        for prov in list(self.dead_providers):
            self.clear_dead_provider(prov)

    def _emit_gate(self, force: bool = False) -> None:
        now = self.clock.now()
        st = self.hub.gate_state()
        if not force and now - self._last_gate[0] < 0.25 and st == self._last_gate[1]:
            return
        if st != self._last_gate[1] and (force or now - self._last_gate[0] >= 0.25):
            self._last_gate = (now, st)
            self.on_event("gate.state", st)

    # ---- the call ---------------------------------------------------------------------------
    async def call(
        self,
        alias: str,
        request: dict,
        *,
        priority: int = 3,
        agent_id: str | None = None,
        role: str = "worker",
        run_id: str = "run_0",
        source_files: list[str] | None = None,
        data_class: DataClass | None = None,
    ) -> UpstreamResponse:
        est_in = self.estimator.estimate_messages(request.get("messages", []))
        max_out = int(request.get("max_tokens", 1024))
        started = self.clock.now()
        tried: list[str] = []
        last: Exception | None = None
        skipped_for_context = 0
        skipped_for_policy = 0
        complexity_tier = request.get("complexity_tier")
        if complexity_tier:
            self.stats["complexity_routes"] += 1
        effective_class: DataClass = data_class or self.firewall.data_class
        temp = float(request.get("temperature", 0.3))
        repo_state_hash = str(request.get("repo_state_hash", "default"))
        cacheable = (
            self.semantic_cache is not None
            and (temp == 0.0 or request.get("cacheable") is True)
            and not request.get("stream")
        )
        if cacheable and self.semantic_cache is not None:
            hit = self.semantic_cache.lookup(
                messages=request.get("messages", []),
                data_class=effective_class,
                privacy_mode=self.firewall.privacy_mode,
                repo_state_hash=repo_state_hash,
                model_alias=alias,
            )
            if hit is not None:
                self.stats["cache_hits"] += 1
                self.stats["tokens_saved"] += hit.tokens_in + hit.tokens_out
                self.on_event("llm.cache_hit", {"alias": alias, "similarity": hit.similarity, "tokens_saved": hit.tokens_in + hit.tokens_out})
                return UpstreamResponse(content=hit.content, tokens_in=hit.tokens_in, tokens_out=hit.tokens_out, raw={"cache_hit": True, "similarity": hit.similarity})
            self.stats["cache_misses"] += 1

        chain = self.router.chain_for_request(alias, request.get("model"), complexity_tier=complexity_tier)
        attempted: set[str] = set()
        wait_passes = (False, True) if len(chain) > 1 else (True,)

        for allow_busy in wait_passes:
            for model in chain:
                if model.id in attempted:
                    continue
                if model.provider in self.dead_providers or self._breaker(model).state == "dead":
                    attempted.add(model.id)
                    continue
                if est_in + max_out > model.context * self.CONTEXT_USE:
                    skipped_for_context += 1
                    attempted.add(model.id)
                    continue
                # C6 fix: skip lanes whose raw TPM budget is smaller than the single request
                lane_cfg = self.lane_cfgs.get(model.provider)
                if lane_cfg and lane_cfg.tpm is not None and (est_in + max_out) > lane_cfg.tpm:
                    skipped_for_context += 1
                    attempted.add(model.id)
                    continue

                lane = self.lane_for(model)
                if lane.cfg.daily is not None and lane.daily_used >= lane.cfg.daily:
                    last = GatewayBusy(retry_after=3600.0, msg=f"daily quota exhausted on {lane.cfg.name}")
                    attempted.add(model.id)
                    continue

                last_wait = max(0.0, lane._time_until_ready(est_in + max_out))
                if not allow_busy and last_wait > 6.0:
                    continue

                # Mandatory Egress Firewall middleware (WP-09 / H9)
                try:
                    filtered_msgs = self.firewall.filter_payload(
                        provider=model.provider,
                        model=model.id,
                        key_id=f"env:{model.provider}",
                        messages=request.get("messages", []),
                        run_id=run_id,
                        source_files=source_files,
                        data_class=data_class,
                    )
                except EgressFirewallViolation as fw_err:
                    last = fw_err
                    skipped_for_policy += 1
                    attempted.add(model.id)
                    continue

                br = self._breaker(model)
                if not br.allow():
                    attempted.add(model.id)
                    continue

                attempted.add(model.id)
                safe_req = dict(request)
                safe_req["messages"] = filtered_msgs
                tried.append(model.id)
                rate_tries = server_tries = 0
                prio = priority
                on_cooldown = False
                while True:
                    remaining = self.max_wait_s - (self.clock.now() - started)
                    if remaining <= 0:
                        if on_cooldown and agent_id:
                            self.on_event("agent.cooldown_end", {"run_id": run_id, "agent_id": agent_id})
                        br.cancel_probe()
                        raise GatewayBusy(retry_after=lane._retry_hint())
                    wait_eta = lane._time_until_ready(est_in + max_out)
                    if wait_eta >= 2.0 and agent_id and not on_cooldown:
                        on_cooldown = True
                        self.on_event(
                            "agent.cooldown_start",
                            {
                                "run_id": run_id,
                                "agent_id": agent_id,
                                "kind": "coffee",
                                "duration_sim_s": min(240, max(60, int(wait_eta * 30))),
                                "reason": f"Rate-limit cooldown on {model.provider} (~{int(wait_eta)}s)",
                            },
                        )
                    try:
                        lease = await lane.acquire(prio, est_in + max_out, remaining)
                    except GatewayBusy as gb:
                        if on_cooldown and agent_id:
                            self.on_event("agent.cooldown_end", {"run_id": run_id, "agent_id": agent_id})
                            on_cooldown = False
                        br.cancel_probe()
                        last = gb
                        break
                    if on_cooldown and agent_id:
                        self.on_event("agent.cooldown_end", {"run_id": run_id, "agent_id": agent_id})
                        on_cooldown = False
                    call_id = f"c{next(self._ids)}"
                    self.on_event("llm.call_started", {"call_id": call_id, "run_id": run_id, "agent_id": agent_id or "", "model": model.id, "role": role})
                    self._emit_gate()
                    t0 = self.clock.now()
                    try:
                        resp = await self.upstream.send(model, safe_req)
                    except asyncio.CancelledError:
                        lease.release(0)
                        br.cancel_probe()
                        self._emit_gate()
                        raise
                    except UpstreamError as e:
                        lease.release(0)
                        last = e
                        self.on_event("llm.call_failed", {
                            "call_id": call_id,
                            "run_id": run_id,
                            "agent_id": agent_id or "",
                            "model": model.id,
                            "role": role,
                            "kind": e.kind,
                            "status": e.status,
                            "error": str(e)[:180],
                            "latency_ms": int((self.clock.now() - t0) * 1000),
                        })
                        self._emit_gate()
                        if e.kind == "rate":
                            br.cancel_probe()
                            delay = lane.on_rate_limited(e.retry_after)
                            self._emit_gate(force=True)
                            if delay >= 2.0 and agent_id and not on_cooldown:
                                on_cooldown = True
                                self.on_event(
                                    "agent.cooldown_start",
                                    {
                                        "run_id": run_id,
                                        "agent_id": agent_id,
                                        "kind": "coffee",
                                        "duration_sim_s": min(240, max(60, int(delay * 30))),
                                        "reason": f"429 backoff on {model.provider} (~{int(delay)}s)",
                                    },
                                )
                            prio = min(prio, 1)
                            rate_tries += 1
                            if len(chain) > 1 and (e.retry_after or 0.0) > 25.0:
                                if on_cooldown and agent_id:
                                    self.on_event("agent.cooldown_end", {"run_id": run_id, "agent_id": agent_id})
                                    on_cooldown = False
                                break
                            if rate_tries > self.RATE_RETRIES_PER_MODEL:
                                if on_cooldown and agent_id:
                                    self.on_event("agent.cooldown_end", {"run_id": run_id, "agent_id": agent_id})
                                    on_cooldown = False
                                break
                            continue
                        if e.kind in ("server", "timeout", "stream"):
                            br.record_failure()
                            server_tries += 1
                            prio = min(prio, 1)
                            if e.kind == "timeout" and len(chain) > 1 and server_tries >= 1:
                                break
                            if server_tries > self.SERVER_RETRIES_PER_MODEL:
                                break
                            await self.clock.sleep(min(30.0, 2.0 ** server_tries) * (0.75 + 0.5 * self.rng.random()))
                            continue
                        if e.kind == "context":
                            br.cancel_probe()
                            break
                        if e.kind == "auth":
                            br.cancel_probe()
                            self.dead_providers.add(model.provider)
                            self.on_event("run.error", {"message": f"provider '{model.provider}' rejected the key (check its env var)", "recoverable": True})
                            break
                        if e.kind == "notfound":
                            br.dead_for_run = True
                            break
                        br.cancel_probe()
                        break
                    else:
                        lease.release(resp.tokens_in + resp.tokens_out)
                        lane.on_success()
                        if getattr(resp, "rate_limits", None):
                            rl = resp.rate_limits
                            lane.learn_limits(
                                rpm=rl.get("rpm"),
                                tpm=rl.get("tpm"),
                                remaining=rl.get("remaining_requests"),
                                reset_s=rl.get("reset_requests_s") or rl.get("reset_tokens_s"),
                            )
                        br.record_success()
                        restored_content = self.firewall.restore_response(resp.content)
                        resp = UpstreamResponse(
                            content=restored_content,
                            tokens_in=resp.tokens_in,
                            tokens_out=resp.tokens_out,
                            raw=resp.raw,
                        )
                        chars = sum(len(str(m.get("content", ""))) for m in request.get("messages", []))
                        self.estimator.learn(model.id, chars, resp.tokens_in)
                        self.on_event("llm.call_finished", {
                            "call_id": call_id,
                            "run_id": run_id,
                            "tokens_in": resp.tokens_in,
                            "tokens_out": resp.tokens_out,
                            "latency_ms": int((self.clock.now() - t0) * 1000),
                        })
                        if cacheable and self.semantic_cache is not None:
                            self.semantic_cache.store(
                                messages=request.get("messages", []),
                                data_class=effective_class,
                                privacy_mode=self.firewall.privacy_mode,
                                repo_state_hash=repo_state_hash,
                                model_alias=alias,
                                content=resp.content,
                                tokens_in=resp.tokens_in,
                                tokens_out=resp.tokens_out,
                            )
                        self._emit_gate()
                        return resp

        # Patient cooldown recovery pass: when all providers tripped transient rate limits/busy,
        # let the agent take a coffee break while waiting for the shortest lane window to reset cleanly.
        remaining = self.max_wait_s - (self.clock.now() - started)
        if (
            remaining > 8.0
            and self.edge_fallback_model is None
            and (isinstance(last, GatewayBusy) or (isinstance(last, UpstreamError) and last.kind in ("rate", "timeout")))
        ):
            best_cand = None
            best_eta = float("inf")
            for model in chain:
                if model.provider in self.dead_providers or self._breaker(model).state == "dead":
                    continue
                if est_in + max_out > model.context * self.CONTEXT_USE:
                    continue
                lane = self.lane_for(model)
                if lane.cfg.daily is not None and lane.daily_used >= lane.cfg.daily:
                    continue
                if lane.cfg.tpm is not None and (est_in + max_out) > lane.cfg.tpm:
                    continue
                eta = lane._time_until_ready(est_in + max_out)
                if eta < best_eta and eta <= min(65.0, remaining - 3.0):
                    best_eta = eta
                    best_cand = (model, lane)
            if best_cand is not None:
                model, lane = best_cand
                try:
                    filtered_msgs = self.firewall.filter_payload(
                        provider=model.provider,
                        model=model.id,
                        key_id=f"env:{model.provider}",
                        messages=request.get("messages", []),
                        run_id=run_id,
                        source_files=source_files,
                        data_class=data_class,
                    )
                    if agent_id and best_eta >= 1.5:
                        self.on_event(
                            "agent.cooldown_start",
                            {
                                "run_id": run_id,
                                "agent_id": agent_id,
                                "kind": "coffee",
                                "duration_sim_s": min(240, max(60, int(best_eta * 30))),
                                "reason": f"Waiting {int(best_eta)}s for {model.provider} limit reset",
                            },
                        )
                    lease = await lane.acquire(min(priority, 1), est_in + max_out, min(remaining, best_eta + 12.0))
                    if agent_id and best_eta >= 1.5:
                        self.on_event("agent.cooldown_end", {"run_id": run_id, "agent_id": agent_id})
                    safe_req = dict(request)
                    safe_req["messages"] = filtered_msgs
                    call_id = f"c{next(self._ids)}"
                    self.on_event("llm.call_started", {"call_id": call_id, "run_id": run_id, "agent_id": agent_id or "", "model": model.id, "role": role})
                    self._emit_gate()
                    t0 = self.clock.now()
                    try:
                        resp = await self.upstream.send(model, safe_req)
                    except Exception as exc:
                        lease.release(0)
                        last = exc
                    else:
                        lease.release(resp.tokens_in + resp.tokens_out)
                        lane.on_success()
                        restored_content = self.firewall.restore_response(resp.content)
                        resp = UpstreamResponse(content=restored_content, tokens_in=resp.tokens_in, tokens_out=resp.tokens_out, raw=resp.raw)
                        chars = sum(len(str(m.get("content", ""))) for m in request.get("messages", []))
                        self.estimator.learn(model.id, chars, resp.tokens_in)
                        self.on_event("llm.call_finished", {"call_id": call_id, "tokens_in": resp.tokens_in, "tokens_out": resp.tokens_out, "latency_ms": int((self.clock.now() - t0) * 1000)})
                        self._emit_gate()
                        return resp
                except Exception as exc:
                    if agent_id and best_eta >= 1.5:
                        self.on_event("agent.cooldown_end", {"run_id": run_id, "agent_id": agent_id})
                    last = exc

        if self.edge_fallback_model is not None and self.edge_fallback_model.id not in attempted and self.edge_fallback_model.provider in self.lane_cfgs:
            edge = self.edge_fallback_model
            try:
                filtered_edge = self.firewall.filter_payload(
                    provider=edge.provider,
                    model=edge.id,
                    key_id=f"env:{edge.provider}",
                    messages=request.get("messages", []),
                    run_id=run_id,
                    source_files=source_files,
                    data_class=data_class,
                )
                edge_lane = self.lane_for(edge)
                edge_lease = await edge_lane.acquire(priority, est_in + max_out, self.max_wait_s)
                edge_req = dict(request)
                edge_req["messages"] = filtered_edge
                try:
                    resp = await self.upstream.send(edge, edge_req)
                    edge_lease.release(resp.tokens_in + resp.tokens_out)
                    self.stats["edge_fallbacks"] += 1
                    restored = self.firewall.restore_response(resp.content)
                    self.on_event("llm.edge_fallback", {"model": edge.id, "alias": alias})
                    return UpstreamResponse(content=restored, tokens_in=resp.tokens_in, tokens_out=resp.tokens_out, raw=resp.raw)
                except Exception:
                    edge_lease.release(0)
            except Exception:
                pass

        if skipped_for_policy and not tried and isinstance(last, EgressFirewallViolation):
            raise last
        if skipped_for_context and not tried:
            raise ContextTooLong(f"prompt ~{est_in}+{max_out} tokens exceeds every model in '{alias}'")
        if isinstance(last, GatewayBusy):
            raise last
        raise AllModelsFailed(last, tried)

    async def stream_chat(
        self,
        alias: str,
        request: dict,
        *,
        priority: int = 3,
        agent_id: str | None = None,
        role: str = "worker",
        run_id: str = "run_0",
        data_class: DataClass | None = None,
    ):
        """Yield OpenAI-compatible SSE lines (`data: ...\\n\\n`) through EgressFirewall + Gateway."""
        import json as _json
        stream_fn = getattr(self.upstream, "stream_send", None)
        chain = self.router.chain_for_request(alias, request.get("model"))
        if callable(stream_fn):
            est_in = self.estimator.estimate_messages(request.get("messages", []))
            max_out = int(request.get("max_tokens", 1024))
            for model in chain:
                if model.provider in self.dead_providers or self._breaker(model).state == "dead":
                    continue
                if est_in + max_out > model.context * self.CONTEXT_USE:
                    continue
                try:
                    filtered_msgs = self.firewall.filter_payload(
                        provider=model.provider,
                        model=model.id,
                        key_id=f"env:{model.provider}",
                        messages=request.get("messages", []),
                        run_id=run_id,
                        data_class=data_class,
                    )
                except EgressFirewallViolation:
                    continue
                safe_req = dict(request)
                safe_req["messages"] = filtered_msgs
                lane = self.lane_for(model)
                lease = await lane.acquire(priority, est_in + max_out, self.max_wait_s)
                try:
                    async for line in stream_fn(model, safe_req):
                        yield line
                    lane.on_success()
                    return
                except Exception:
                    continue
                finally:
                    lease.release(est_in)

        resp = await self.call(
            alias,
            request,
            priority=priority,
            agent_id=agent_id,
            role=role,
            run_id=run_id,
            data_class=data_class,
        )
        chunk = {
            "id": f"chatcmpl-{run_id}",
            "object": "chat.completion.chunk",
            "model": request.get("model") or alias,
            "choices": [{"index": 0, "delta": {"role": "assistant", "content": resp.content}, "finish_reason": "stop"}],
        }
        yield f"data: {_json.dumps(chunk)}\n\n"
        yield "data: [DONE]\n\n"
