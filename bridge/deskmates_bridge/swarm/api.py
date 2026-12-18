"""
FastAPI REST and WebSocket Router for the unified RealGravity Control Plane (WP-05, WP-06, WP-08).
"""
from __future__ import annotations

import asyncio
import hmac
import json
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

import httpx
import yaml
from fastapi import (
    APIRouter,
    Depends,
    Header,
    HTTPException,
    Query,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from ..gateway.upstream import build_default_gateway
from ..observability import GLOBAL_TRACER, get_finops_summary
from ..office.runner import OfficeRunner
from ..settings import BRIDGE_ROOT, Settings, get_provider_api_key, refresh_provider_env
from ..telemetry import TelemetryCollector
from .controller import SwarmController
from .privacy.policy_engine import PolicyEngine
from .rounds.estimator import RunEstimator
from .scheduler.admission import AdmissionController
from .scheduler.planner_capacity import CapacityMap
from .scheduler.profiler import CapacityProfiler
from .store.repo import SwarmRepository

api_router = APIRouter()

_SETTINGS = Settings.from_env()
GLOBAL_REPO = SwarmRepository(_SETTINGS.db_path)
GLOBAL_POLICY_ENGINE = PolicyEngine()
GLOBAL_TELEMETRY = TelemetryCollector()
ACTIVE_RUNS: Dict[str, SwarmController] = {}
ACTIVE_OFFICE_RUNS: Dict[str, OfficeRunner] = {}
ACTIVE_TASKS: Dict[str, asyncio.Task] = {}
PENDING_PERMISSIONS: Dict[str, Dict[str, Any]] = {}


class WSSubscriber:
    """Bounded per-WebSocket event queue with backpressure & resync tracking (B8)."""

    def __init__(self, ws: Any, maxsize: int = 256) -> None:
        self.ws = ws
        self.queue: asyncio.Queue[dict] = asyncio.Queue(maxsize=maxsize)
        self.dropped_count: int = 0
        self.needs_resync: bool = False
        self.closed: bool = False
        self.sender_task: Optional[asyncio.Task] = None

    def offer(self, envelope: Dict[str, Any]) -> None:
        if self.closed:
            return
        if self.queue.full():
            try:
                self.queue.get_nowait()
                self.queue.task_done()
            except asyncio.QueueEmpty:
                pass
            self.dropped_count += 1
            self.needs_resync = True
        try:
            self.queue.put_nowait(envelope)
        except asyncio.QueueFull:
            self.dropped_count += 1
            self.needs_resync = True


WS_SUBSCRIPTIONS: Dict[str, List[WSSubscriber]] = {}
_ACTIVE_CALL_META: Dict[str, Dict[str, Any]] = {}
_COOLDOWN_AGENTS: Dict[str, str] = {}
_LATEST_RUN_ID: Optional[str] = None


def _on_gateway_event(event_type: str, payload: Dict[str, Any]) -> None:
    if event_type == "agent.cooldown_start":
        aid = str(payload.get("agent_id") or "")
        target_rid = str(payload.get("run_id") or _LATEST_RUN_ID or "")
        if aid and target_rid and GLOBAL_REPO.get_run(target_rid) and _COOLDOWN_AGENTS.get(aid) != target_rid:
            _COOLDOWN_AGENTS[aid] = target_rid
            try:
                emit_and_broadcast(
                    target_rid,
                    "agent.break_start",
                    {
                        "agent_id": aid,
                        "kind": str(payload.get("kind") or "coffee"),
                        "duration_sim_s": int(payload.get("duration_sim_s") or 120),
                        "reason": str(payload.get("reason") or "rate-limit cooldown"),
                    },
                    agent_id=aid,
                )
            except Exception:
                pass
        return
    if event_type == "agent.cooldown_end":
        aid = str(payload.get("agent_id") or "")
        target_rid = _COOLDOWN_AGENTS.pop(aid, "") or str(payload.get("run_id") or _LATEST_RUN_ID or "")
        if aid and target_rid and GLOBAL_REPO.get_run(target_rid):
            try:
                emit_and_broadcast(target_rid, "agent.break_end", {"agent_id": aid}, agent_id=aid)
            except Exception:
                pass
        return
    if event_type == "llm.call_started":
        cid = str(payload.get("call_id", ""))
        if cid:
            _ACTIVE_CALL_META[cid] = dict(payload)
        target_rid = str(payload.get("run_id") or _LATEST_RUN_ID or "")
        if target_rid and GLOBAL_REPO.get_run(target_rid):
            try:
                emit_and_broadcast(target_rid, "llm.call_started", dict(payload), agent_id=payload.get("agent_id") or None)
            except Exception:
                pass
        return
    elif event_type == "llm.call_finished":
        cid = str(payload.get("call_id", ""))
        meta = _ACTIVE_CALL_META.pop(cid, {})
        agent_id = str(meta.get("agent_id") or "")
        target_rid = str(payload.get("run_id") or meta.get("run_id") or _LATEST_RUN_ID or "")
        GLOBAL_TELEMETRY.record_llm_span(
            run_id=target_rid or "gateway",
            model=str(meta.get("model") or "unknown"),
            tokens_in=int(payload.get("tokens_in", 0)),
            tokens_out=int(payload.get("tokens_out", 0)),
            duration_ms=float(payload.get("latency_ms", 0)),
            attributes={"agent_id": agent_id, "role": meta.get("role", "")},
        )
        if target_rid and GLOBAL_REPO.get_run(target_rid):
            try:
                emit_and_broadcast(
                    target_rid,
                    "llm.call_finished",
                    {**payload, "agent_id": agent_id, "model": str(meta.get("model") or "unknown"), "role": str(meta.get("role") or "")},
                    agent_id=agent_id or None,
                )
            except Exception:
                pass
        return
    elif event_type == "llm.call_failed":
        cid = str(payload.get("call_id", ""))
        meta = _ACTIVE_CALL_META.pop(cid, {})
        agent_id = str(payload.get("agent_id") or meta.get("agent_id") or "")
        target_rid = str(payload.get("run_id") or meta.get("run_id") or _LATEST_RUN_ID or "")
        if target_rid and GLOBAL_REPO.get_run(target_rid):
            try:
                emit_and_broadcast(
                    target_rid,
                    "llm.call_failed",
                    {
                        **payload,
                        "agent_id": agent_id,
                        "model": str(payload.get("model") or meta.get("model") or "unknown"),
                        "role": str(payload.get("role") or meta.get("role") or ""),
                    },
                    agent_id=agent_id or None,
                )
            except Exception:
                pass
        return
    if event_type == "gate.state" and _LATEST_RUN_ID and GLOBAL_REPO.get_run(_LATEST_RUN_ID):
        try:
            emit_and_broadcast(_LATEST_RUN_ID, "gate.state", dict(payload))
        except Exception:
            pass


GLOBAL_GATEWAY = build_default_gateway(settings=_SETTINGS, on_event=_on_gateway_event)
GLOBAL_CAPACITY_MAP = CapacityMap.from_gateway(GLOBAL_GATEWAY)
RUNTIME_CONFIG: Dict[str, Any] = {
    "model_id": "groq/openai/gpt-oss-120b",
    "concurrency_limit": 4,
    "speed_factor": 1,
    "break_policy": {"enabled": True, "energy_threshold": 30},
}
_persisted_cfg = GLOBAL_REPO.load_runtime_config()
if _persisted_cfg:
    RUNTIME_CONFIG.update(_persisted_cfg)


def register_ws_subscriber(run_id: str, ws: Any, maxsize: int = 256) -> WSSubscriber:
    sub = WSSubscriber(ws, maxsize=maxsize)
    WS_SUBSCRIPTIONS.setdefault(run_id, []).append(sub)
    return sub


def unregister_ws_subscriber(run_id: str, sub: WSSubscriber) -> None:
    sub.closed = True
    subs = WS_SUBSCRIPTIONS.get(run_id, [])
    if sub in subs:
        subs.remove(sub)
    if not subs and run_id in WS_SUBSCRIPTIONS:
        WS_SUBSCRIPTIONS.pop(run_id, None)


def _expected_token() -> str:
    return os.environ.get("BRIDGE_TOKEN", "").strip() or _SETTINGS.bridge_token


def require_auth(authorization: Optional[str] = Header(default=None)) -> str:
    expected = _expected_token()
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing or invalid Bearer token")
    supplied = authorization[len("Bearer "):].strip()
    if not hmac.compare_digest(supplied, expected):
        raise HTTPException(status_code=401, detail="Invalid Bearer token")
    return supplied


_RUN_SIM_TS: Dict[str, str] = {}


def emit_and_broadcast(
    run_id: str,
    event_name: str,
    payload: Dict[str, Any],
    *,
    mode: Literal["LIVE", "REPLAY", "SIMULATION"] = "LIVE",
    agent_id: Optional[str] = None,
    task_id: Optional[str] = None,
    ts_sim: Optional[str] = None,
) -> Dict[str, Any]:
    if not ts_sim and event_name == "clock.tick":
        ts_sim = str(payload.get("sim_time") or "")
    if ts_sim:
        _RUN_SIM_TS[run_id] = ts_sim
    effective_ts_sim = ts_sim or _RUN_SIM_TS.get(run_id, "09:00")
    envelope = GLOBAL_REPO.append_event(
        run_id=run_id,
        event_type=event_name,
        payload=payload,
        mode=mode,
        agent_id=agent_id or payload.get("agent_id") or payload.get("moderator_id"),
        task_id=task_id or payload.get("task_id"),
        ts_sim=effective_ts_sim,
    )
    for sub in list(WS_SUBSCRIPTIONS.get(run_id, [])):
        sub.offer(envelope)
    return envelope


# Request Models
class SwarmRunRequest(BaseModel):
    mode: Literal["monolithic", "swarm", "office"] = "swarm"
    goal: str = "Decompose and execute objective."
    swarm_size: Optional[int] = None
    swarm: Optional[Dict[str, Any]] = None
    model: Optional[str] = None
    profile: Optional[str] = None
    options: Optional[Dict[str, Any]] = None


class ConsentRequest(BaseModel):
    accepted_providers: List[str]


class SteerRequest(BaseModel):
    type: Literal["pause", "resume", "cancel", "hint", "kill_agent", "raise_n_cell", "reduce_active"]
    args: Optional[Dict[str, Any]] = None


class FrameApproveRequest(BaseModel):
    approved: bool = True
    edits: Optional[Dict[str, Any]] = None


class PremortemSelectRequest(BaseModel):
    selections: List[str]


class PlanApproveRequest(BaseModel):
    approved: bool = True


class PlanEditRequest(BaseModel):
    edits: Dict[str, Any]


class PlanReplanRequest(BaseModel):
    feedback: str


class DirectiveRequest(BaseModel):
    prompt: str
    system: Optional[str] = None


# Public / Read-only config & catalog endpoints
@api_router.get("/api/swarm/estimate")
def get_swarm_estimate(
    n: int = Query(10, ge=1, le=50),
    kind: str = Query("deliberative"),
    cells: int = Query(0, ge=0),
    privacy: str = Query("free_with_redaction"),
):
    estimate = RunEstimator.calculate_estimate(
        n=n,
        task_kind=kind,
        cells_count=cells,
        capacity_map=GLOBAL_CAPACITY_MAP,
    )
    return estimate.to_dict()


@api_router.get("/api/models")
def get_models():
    """Return catalog of available models loaded dynamically from config/models.yaml."""
    models_path = BRIDGE_ROOT / "config" / "models.yaml"
    catalog: List[Dict[str, Any]] = []
    if models_path.is_file():
        data = yaml.safe_load(models_path.read_text(encoding="utf-8")) or {}
        for m in data.get("models", []):
            mid = m.get("id", "")
            prov = m.get("provider", "openrouter")
            ctx = m.get("context", 32768)
            catalog.append({
                "id": mid,
                "label": f"{prov.capitalize()} · {mid.split('/')[-1]}",
                "provider": prov,
                "context_tokens": ctx,
            })
    return catalog


@api_router.get("/api/config", dependencies=[Depends(require_auth)])
def get_config():
    return dict(RUNTIME_CONFIG)


@api_router.patch("/api/config", dependencies=[Depends(require_auth)])
def patch_config(patch: Dict[str, Any]):
    RUNTIME_CONFIG.update(patch)
    GLOBAL_REPO.enqueue_write(lambda: GLOBAL_REPO.save_runtime_config(dict(RUNTIME_CONFIG)))
    return dict(RUNTIME_CONFIG)


@api_router.get("/api/runs", dependencies=[Depends(require_auth)])
def list_runs():
    return GLOBAL_REPO.list_runs()


@api_router.get("/api/org", dependencies=[Depends(require_auth)])
def get_org(run_id: str = ""):
    if run_id and run_id in ACTIVE_OFFICE_RUNS:
        return {"agents": list(ACTIVE_OFFICE_RUNS[run_id].agents.values())}
    if run_id and run_id in ACTIVE_RUNS:
        seats = GLOBAL_REPO.get_seats(run_id)
        return {"agents": seats}
    agents: List[Dict[str, Any]] = []
    for r in ACTIVE_OFFICE_RUNS.values():
        agents.extend(r.agents.values())
    return {"agents": agents}


@api_router.get("/api/tasks/{run_id}", dependencies=[Depends(require_auth)])
def get_task_status(run_id: str):
    if run_id in ACTIVE_OFFICE_RUNS:
        r = ACTIVE_OFFICE_RUNS[run_id]
        return {"run_id": run_id, "mode": "office", "state": r.state, "goal": r.goal, "files": list(r.files.keys()), "triage": r.triage_result}
    if run_id in ACTIVE_RUNS:
        c = ACTIVE_RUNS[run_id]
        return {"run_id": run_id, "mode": "swarm", "state": c.state}
    rec = GLOBAL_REPO.get_run(run_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Run not found")
    return rec


@api_router.get("/api/tasks/{run_id}/dag", dependencies=[Depends(require_auth)])
def get_task_dag(run_id: str):
    if run_id in ACTIVE_OFFICE_RUNS:
        r = ACTIVE_OFFICE_RUNS[run_id]
        return {"nodes": r.nodes, "edges": r.edges}
    cells = GLOBAL_REPO.get_cells(run_id)
    return {"nodes": cells, "edges": []}


@api_router.get("/api/tasks/{run_id}/result", dependencies=[Depends(require_auth)])
def get_task_result(run_id: str):
    if run_id in ACTIVE_OFFICE_RUNS:
        r = ACTIVE_OFFICE_RUNS[run_id]
        return r.final_report or {"state": r.state, "files": list(r.files.keys())}
    rec = GLOBAL_REPO.get_run(run_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Run not found")
    return rec


@api_router.get("/api/agents/{agent_id}", dependencies=[Depends(require_auth)])
def get_agent_info(agent_id: str, run_id: str = ""):
    runs = [ACTIVE_OFFICE_RUNS[run_id]] if run_id in ACTIVE_OFFICE_RUNS else list(ACTIVE_OFFICE_RUNS.values())
    for r in reversed(runs):
        if agent_id in r.agents:
            return r.agents[agent_id]
    raise HTTPException(status_code=404, detail="Agent not found")


@api_router.get("/api/agents/{agent_id}/outputs", dependencies=[Depends(require_auth)])
def get_agent_outputs(agent_id: str, run_id: str = ""):
    runs = [ACTIVE_OFFICE_RUNS[run_id]] if run_id in ACTIVE_OFFICE_RUNS else list(ACTIVE_OFFICE_RUNS.values())
    for r in reversed(runs):
        if agent_id in r.agent_outputs:
            return r.agent_outputs[agent_id]
    return []


@api_router.get("/api/blackboard", dependencies=[Depends(require_auth)])
def get_blackboard(run_id: str = ""):
    if run_id in ACTIVE_OFFICE_RUNS:
        return ACTIVE_OFFICE_RUNS[run_id].blackboard_notes
    if run_id:
        return GLOBAL_REPO.get_facts(run_id)
    notes: List[Dict[str, Any]] = []
    for r in ACTIVE_OFFICE_RUNS.values():
        notes.extend(r.blackboard_notes)
    return notes


@api_router.get("/api/metrics", dependencies=[Depends(require_auth)])
def get_metrics(run_id: str = ""):
    base = {"llm_calls": 0, "tool_calls": 0, "tokens_in": 0, "tokens_out": 0}
    if run_id and run_id in ACTIVE_OFFICE_RUNS:
        base = dict(ACTIVE_OFFICE_RUNS[run_id].metrics)
    base["finops"] = get_finops_summary(GLOBAL_GATEWAY)
    return base


@api_router.get("/api/finops", dependencies=[Depends(require_auth)])
def get_finops():
    return get_finops_summary(GLOBAL_GATEWAY)


@api_router.get("/api/gateway/status", dependencies=[Depends(require_auth)])
def get_gateway_status():
    return {
        "gate": GLOBAL_GATEWAY.hub.gate_state(),
        "finops": get_finops_summary(GLOBAL_GATEWAY),
        "traces": GLOBAL_TRACER.recent_spans(limit=20),
    }


@api_router.post("/api/tasks", dependencies=[Depends(require_auth)])
@api_router.post("/runs", dependencies=[Depends(require_auth)])
@api_router.post("/api/runs", dependencies=[Depends(require_auth)])
async def create_task(req: SwarmRunRequest):
    global _LATEST_RUN_ID
    if req.options and req.options.get("replace_active"):
        for prev_rid, t in list(ACTIVE_TASKS.items()):
            if not t.done():
                await cancel_task(prev_rid)
    for prov in refresh_provider_env():
        GLOBAL_GATEWAY.clear_dead_provider(prov)
    run_id = f"run_{int(time.time() * 1000)}_{os.getpid() % 1000}"
    _LATEST_RUN_ID = run_id
    swarm_opts = req.swarm or (req.options.get("swarm", {}) if req.options else {})
    size = req.swarm_size or (req.options.get("swarm_size") if req.options else None) or int(swarm_opts.get("size", 10))
    kind = str(swarm_opts.get("task_kind", "deliberative"))
    privacy = str(swarm_opts.get("privacy_mode", "free_with_redaction"))
    data_class = str(swarm_opts.get("data_class", "P"))
    root = str(swarm_opts.get("root") or (req.options.get("workspace_root") if req.options else None) or ".")
    workspace_mode = str(
        (req.options.get("workspace_mode") if req.options else None)
        or swarm_opts.get("workspace_mode")
        or ("live_repo" if root != "." else "output_dir")
    )
    effective_mode = (req.options.get("mode") if req.options else None) or req.mode
    auto_approve = req.options.get("auto_approve_plans", False) if req.options else False
    triage_override = req.options.get("triage_override") if req.options else None

    if effective_mode == "office":
        GLOBAL_REPO.create_run(
            run_id=run_id,
            mode="office",
            n=1,
            privacy_mode=privacy,
            root_path=root,
            task_kind="build",
        )
        office_runner = OfficeRunner(
            run_id=run_id,
            goal=req.goal,
            gateway=GLOBAL_GATEWAY,
            emit=lambda rid, ev, pl, **kw: emit_and_broadcast(rid, ev, pl, **kw),
            settings=_SETTINGS,
            root_path=Path(root) if root != "." else None,
            on_assurance=lambda rid, passed, cj, md, sig, pub: GLOBAL_REPO.save_assurance_case(
                run_id=rid,
                passed=passed,
                case_json=cj,
                markdown=md,
                signature_b64=sig,
                public_key_b64=pub,
            ),
            workspace_mode=workspace_mode if root != "." else "output_dir",
            preferred_model=req.model,
            max_rework=3,
            triage_override=triage_override if isinstance(triage_override, dict) else None,
        )
        ACTIVE_OFFICE_RUNS[run_id] = office_runner
        ACTIVE_TASKS[run_id] = asyncio.create_task(office_runner.run())
        return {"task_id": run_id, "run_id": run_id, "mode": effective_mode, "status": "RUNNING"}

    swarm_agent_state: Dict[str, Dict[str, int]] = {}

    async def _gw_caller(call_req: dict, **kwargs):
        alias = call_req.get("alias") or call_req.get("model") or "manager"
        aid = str(kwargs.get("agent_id") or call_req.get("agent_id") or "")
        role = str(kwargs.get("role") or call_req.get("role") or "worker")
        eff_req = dict(call_req)
        if req.model and (aid == "M0" or role == "synthesizer") and not eff_req.get("model"):
            eff_req["model"] = req.model

        model_key = str(eff_req.get("model") or alias)
        spec = GLOBAL_GATEWAY.router.models.get(model_key)
        cmax = int(spec.context) if spec else 32768
        msgs = eff_req.get("messages") or []
        est_in = max(16, sum(len(str(m.get("content", ""))) for m in msgs) // 4)
        st = swarm_agent_state.setdefault(aid, {"ctx": 0, "cmax": cmax, "done": 0, "failed": 0, "ticks": 0}) if aid else None
        if st is not None:
            st["cmax"] = cmax
            st["ticks"] += 1
            live_ctx = st["ctx"] + est_in
            frac = min(1.0, live_ctx / max(1, cmax))
            energy = max(10, int(round((1.0 - min(0.88, frac * 0.70 + st["ticks"] * 0.05)) * 100)))
            emit_and_broadcast(
                run_id,
                "agent.metrics",
                {"agent_id": aid, "energy": energy, "context_tokens": live_ctx, "context_max": cmax, "pending": 1, "done": st["done"], "failed": st["failed"]},
                agent_id=aid,
            )

        try:
            resp = await GLOBAL_GATEWAY.call(
                alias,
                eff_req,
                run_id=run_id,
                agent_id=aid or None,
                role=role,
                data_class="R" if data_class == "R" else "P",
            )
        except Exception:
            if st is not None:
                st["failed"] += 1
                st["ctx"] += est_in
                frac = min(1.0, st["ctx"] / max(1, cmax))
                energy = max(10, int(round((1.0 - min(0.88, frac * 0.70 + st["ticks"] * 0.05)) * 100)))
                emit_and_broadcast(
                    run_id,
                    "agent.metrics",
                    {"agent_id": aid, "energy": energy, "context_tokens": st["ctx"], "context_max": cmax, "pending": 0, "done": st["done"], "failed": st["failed"]},
                    agent_id=aid,
                )
            raise

        if st is not None:
            tin = int(resp.tokens_in or est_in)
            tout = int(resp.tokens_out or max(1, len(resp.content) // 4))
            st["ctx"] += tin + tout
            st["done"] += 1
            frac = min(1.0, st["ctx"] / max(1, cmax))
            energy = max(10, int(round((1.0 - min(0.88, frac * 0.70 + st["ticks"] * 0.05)) * 100)))
            emit_and_broadcast(
                run_id,
                "agent.metrics",
                {"agent_id": aid, "energy": energy, "context_tokens": st["ctx"], "context_max": cmax, "pending": 0, "done": st["done"], "failed": st["failed"]},
                agent_id=aid,
            )
        return resp

    controller = SwarmController(
        run_id=run_id,
        n=size,
        task_kind=kind,
        privacy_mode=privacy,  # type: ignore[arg-type]
        root_path=root,
        repo=GLOBAL_REPO,
        capacity_map=GLOBAL_CAPACITY_MAP,
        on_event=lambda ev, pl: emit_and_broadcast(run_id, ev, pl),
        llm_caller=_gw_caller,
        interactive=True,
        auto_approve_plans=auto_approve,
        data_class="R" if data_class == "R" else "P",
    )
    ACTIVE_RUNS[run_id] = controller
    controller.initialize(topic=req.goal)

    est = RunEstimator.calculate_estimate(n=size, task_kind=kind, capacity_map=GLOBAL_CAPACITY_MAP)
    GLOBAL_REPO.record_estimate(
        run_id=run_id,
        n=size,
        task_kind=kind,
        calls_planned=est.planned_calls,
        tokens_planned=est.planned_tokens,
        time_low_s=est.time_low_s,
        time_high_s=est.time_high_s,
        cooldown_pressure=est.cooldown_pressure,
        profile_age_s=est.profile_age_s,
    )

    if effective_mode == "swarm":
        ACTIVE_TASKS[run_id] = asyncio.create_task(controller.run_deliberation(req.goal))

    return {"task_id": run_id, "run_id": run_id, "mode": effective_mode, "status": controller.state}


@api_router.post("/api/tasks/{run_id}/cancel", dependencies=[Depends(require_auth)])
async def cancel_task(run_id: str):
    if run_id in ACTIVE_RUNS:
        ctrl = ACTIVE_RUNS[run_id]
        ctrl.steer("cancel")
        if ctrl.phase_engine and getattr(ctrl.phase_engine, "premortem_selection_event", None):
            ctrl.phase_engine.premortem_selection_event.set()
        if getattr(ctrl, "plan_approval_event", None):
            ctrl.plan_approval_event.set()
    if run_id in ACTIVE_OFFICE_RUNS:
        ACTIVE_OFFICE_RUNS[run_id].cancel()
    t = ACTIVE_TASKS.get(run_id)
    if t and not t.done():
        t.cancel()
    return {"ok": True, "run_id": run_id}


@api_router.post("/api/tasks/cancel_all", dependencies=[Depends(require_auth)])
async def cancel_all_tasks():
    for rid in list(ACTIVE_TASKS.keys()):
        await cancel_task(rid)
    return {"ok": True}


@api_router.post("/api/runs/{run_id}/directive", dependencies=[Depends(require_auth)])
async def send_directive(run_id: str, req: DirectiveRequest):
    sys_prompt = req.system or "You are Diya, engineering manager of RealGravity. Be concise and factual."
    try:
        resp = await GLOBAL_GATEWAY.call(
            "manager",
            {
                "messages": [
                    {"role": "system", "content": sys_prompt},
                    {"role": "user", "content": req.prompt},
                ],
                "max_tokens": 512,
                "temperature": 0.2,
            },
            priority=1,
            agent_id="M0",
            role="manager",
            run_id=run_id,
        )
        return {"reply": resp.content, "tokens_in": resp.tokens_in, "tokens_out": resp.tokens_out}
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Manager LLM unavailable: {exc}") from exc


@api_router.get("/api/deliverables", dependencies=[Depends(require_auth)])
def get_deliverables(dir: str = Query("")):
    """Return real files from a scoped output directory under workspace_root (never fabricates files)."""
    if not dir:
        return {"files": {}}
    base = _SETTINGS.workspace_root.resolve()
    target = Path(dir).resolve()
    try:
        target.relative_to(base)
    except ValueError:
        return {"files": {}}
    if not target.is_dir():
        return {"files": {}}
    files: Dict[str, str] = {}
    skip_dirs = {".git", ".pytest_cache", "__pycache__", "node_modules", ".venv"}
    for p in sorted(target.rglob("*")):
        if any(part in skip_dirs for part in p.parts) or p.name == ".realgravity-init":
            continue
        if p.is_file() and p.stat().st_size <= 256_000:
            rel = p.relative_to(target).as_posix()
            files[rel] = p.read_text(encoding="utf-8", errors="replace")
    return {"files": files}


@api_router.get("/api/assurance/{run_id}", dependencies=[Depends(require_auth)])
def get_assurance(run_id: str):
    rec = GLOBAL_REPO.get_assurance_case(run_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Assurance case not found")
    return rec


@api_router.get("/api/swarm/{run_id}/admission", dependencies=[Depends(require_auth)])
def get_admission(run_id: str):
    ctrl = ACTIVE_RUNS.get(run_id)
    n = ctrl.n if ctrl else 10
    admit_ctrl = AdmissionController(GLOBAL_CAPACITY_MAP)
    res = admit_ctrl.evaluate(n=n)
    return res.__dict__


@api_router.post("/api/swarm/{run_id}/consent", dependencies=[Depends(require_auth)])
async def submit_consent(run_id: str, consent: ConsentRequest):
    emit_and_broadcast(run_id, "swarm.consent", {"run_id": run_id, "accepted": consent.accepted_providers})
    return {"status": "ok", "accepted": consent.accepted_providers}


@api_router.post("/api/swarm/{run_id}/steer", dependencies=[Depends(require_auth)])
async def steer_swarm(run_id: str, steer: SteerRequest):
    if run_id in ACTIVE_OFFICE_RUNS:
        runner = ACTIVE_OFFICE_RUNS[run_id]
        if steer.type == "pause":
            runner.pause()
        elif steer.type == "resume":
            runner.resume()
        elif steer.type == "cancel":
            await cancel_task(run_id)
        return {"status": "ok", "state": runner.state}
    ctrl = ACTIVE_RUNS.get(run_id)
    if not ctrl:
        raise HTTPException(status_code=404, detail="Run not found")
    ctrl.steer(steer.type, steer.args)
    if steer.type == "cancel":
        t = ACTIVE_TASKS.get(run_id)
        if t and not t.done():
            t.cancel()
    return {"status": "ok", "state": ctrl.state}


@api_router.get("/api/swarm/{run_id}/board", dependencies=[Depends(require_auth)])
def get_board(run_id: str):
    ctrl = ACTIVE_RUNS.get(run_id)
    return {
        "run_id": run_id,
        "state": ctrl.state if ctrl else "UNKNOWN",
        "cells": GLOBAL_REPO.get_cells(run_id),
        "seats": GLOBAL_REPO.get_seats(run_id),
        "facts": GLOBAL_REPO.get_facts(run_id),
    }


@api_router.get("/api/swarm/{run_id}/egress", dependencies=[Depends(require_auth)])
def get_egress_audit(run_id: str):
    return {"run_id": run_id, "audits": GLOBAL_REPO.get_egress_audits(run_id)}


@api_router.get("/api/providers/health", dependencies=[Depends(require_auth)])
def get_providers_health():
    buckets = [
        {
            "provider": b.provider,
            "model": b.model,
            "state": b.state,
            "rpm": b.rpm,
            "tpm": b.tpm,
            "quota_group": b.quota_group,
        }
        for b in GLOBAL_CAPACITY_MAP.buckets.values()
    ]
    return {"buckets": buckets}


@api_router.post("/api/providers/profile", dependencies=[Depends(require_auth)])
async def trigger_profile():
    providers_cfg = yaml.safe_load((BRIDGE_ROOT / "config" / "providers.yaml").read_text(encoding="utf-8")) or {}
    profiler = CapacityProfiler(GLOBAL_CAPACITY_MAP)

    async def _probe(bucket):
        pcfg = providers_cfg.get(bucket.provider, {})
        base_url = str(pcfg.get("base_url", "")).rstrip("/")
        is_local = bool(pcfg.get("local_only"))
        key = "" if is_local else get_provider_api_key(bucket.provider)
        if not base_url or (not is_local and not key):
            bucket.state = "unconfigured"
            return {}
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        async with httpx.AsyncClient(timeout=8.0, trust_env=(not is_local)) as client:
            resp = await client.get(f"{base_url}/models", headers=headers)
        bucket.state = "healthy" if resp.status_code == 200 else f"http_{resp.status_code}"
        return {}

    buckets = list(GLOBAL_CAPACITY_MAP.buckets.values())
    await profiler.run_full_profile(buckets, probe_func=_probe)
    return {
        "status": "profiled",
        "ts": GLOBAL_CAPACITY_MAP.last_profiled_ts,
        "buckets": [
            {
                "provider": b.provider,
                "model": b.model,
                "state": b.state,
                "p50_latency_s": round(b.p50_latency_s, 3),
                "rpm": b.rpm,
                "tpm": b.tpm,
            }
            for b in GLOBAL_CAPACITY_MAP.buckets.values()
        ],
    }


@api_router.post("/api/swarm/{run_id}/frame/approve", dependencies=[Depends(require_auth)])
async def approve_frame(run_id: str, app: FrameApproveRequest):
    emit_and_broadcast(run_id, "swarm.frame", {"run_id": run_id, "approved": app.approved})
    return {"status": "ok", "approved": app.approved}


@api_router.post("/api/runs/{run_id}/premortem/select", dependencies=[Depends(require_auth)])
async def select_premortem(run_id: str, req: PremortemSelectRequest):
    ctrl = ACTIVE_RUNS.get(run_id)
    if ctrl and ctrl.phase_engine:
        ctrl.phase_engine.selected_premortem_failures = req.selections
        ctrl.phase_engine.premortem_selection_event.set()
    emit_and_broadcast(
        run_id,
        "swarm.premortem_selected",
        {"run_id": run_id, "selected_ids": req.selections, "constraints": [f"Avoid: {s}" for s in req.selections]},
    )
    return {"status": "ok"}


@api_router.post("/api/runs/{run_id}/plan/approve", dependencies=[Depends(require_auth)])
async def approve_plan(run_id: str, req: PlanApproveRequest):
    ctrl = ACTIVE_RUNS.get(run_id)
    if ctrl and hasattr(ctrl, "plan_approval_event"):
        ctrl.plan_approval_event.set()
    emit_and_broadcast(run_id, "plan.approved", {"run_id": run_id, "plan_version": 1, "approved": req.approved})
    return {"status": "ok"}


@api_router.post("/api/runs/{run_id}/plan/edit", dependencies=[Depends(require_auth)])
async def edit_plan(run_id: str, req: PlanEditRequest):
    if run_id in ACTIVE_OFFICE_RUNS:
        try:
            dag = ACTIVE_OFFICE_RUNS[run_id].edit_plan(req.edits)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        emit_and_broadcast(run_id, "plan.edited", {"run_id": run_id, "version": 2, "changes": list(req.edits.keys())})
        return {"status": "ok", "dag": dag}
    emit_and_broadcast(run_id, "plan.edited", {"run_id": run_id, "version": 2, "changes": list(req.edits.keys())})
    return {"status": "ok"}


@api_router.post("/api/runs/{run_id}/plan/replan", dependencies=[Depends(require_auth)])
async def replan(run_id: str, req: PlanReplanRequest):
    if run_id in ACTIVE_OFFICE_RUNS:
        dag = ACTIVE_OFFICE_RUNS[run_id].replan(req.feedback)
        return {"status": "ok", "dag": dag}
    if run_id in ACTIVE_RUNS:
        ctrl = ACTIVE_RUNS[run_id]
        ctrl.blackboard.post("operator_replan", req.feedback, author="operator")
    emit_and_broadcast(run_id, "plan.replanned", {"run_id": run_id, "feedback": req.feedback})
    return {"status": "ok"}


@api_router.post("/api/runs/{run_id}/control", dependencies=[Depends(require_auth)])
def run_branch_control(run_id: str, payload: Dict[str, Any]):
    action = str(payload.get("action", ""))
    branch = str(payload.get("branch", ""))
    if run_id in ACTIVE_OFFICE_RUNS and action in ("merge_branch", "discard_branch"):
        res = ACTIVE_OFFICE_RUNS[run_id].run_branch_control(action, branch)
        return {"status": "ok", **res}
    return {"status": "ok", "action": action, "branch": branch}


class OpenAIChatRequest(BaseModel):
    model: Optional[str] = None
    messages: List[Dict[str, Any]]
    max_tokens: int = 1024
    temperature: float = 0.2
    stream: bool = False


@api_router.post("/v1/chat/completions", dependencies=[Depends(require_auth)])
async def openai_chat_proxy(req: OpenAIChatRequest):
    """OpenAI-compatible proxy route (:8000/v1/chat/completions) routed through Gateway + EgressFirewall."""
    alias_or_model = req.model or "code"
    alias = alias_or_model if alias_or_model in GLOBAL_GATEWAY.router.aliases else "code"
    call_req: Dict[str, Any] = {
        "messages": req.messages,
        "max_tokens": req.max_tokens,
        "temperature": req.temperature,
    }
    if alias_or_model in GLOBAL_GATEWAY.router.models:
        call_req["model"] = alias_or_model
    run_id = _LATEST_RUN_ID or "proxy_v1"

    if req.stream:
        return StreamingResponse(
            GLOBAL_GATEWAY.stream_chat(alias, call_req, run_id=run_id, agent_id="proxy", role="worker"),
            media_type="text/event-stream",
        )

    resp = await GLOBAL_GATEWAY.call(alias, call_req, run_id=run_id, agent_id="proxy", role="worker")
    return {
        "id": f"chatcmpl-{int(time.time() * 1000)}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": alias_or_model,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": resp.content},
                "finish_reason": "stop",
            }
        ],
        "usage": {
            "prompt_tokens": resp.tokens_in,
            "completion_tokens": resp.tokens_out,
            "total_tokens": resp.tokens_in + resp.tokens_out,
        },
    }


@api_router.get("/api/swarm/{run_id}/phase", dependencies=[Depends(require_auth)])
def get_phase_state(run_id: str):
    return {
        "run_id": run_id,
        "phases": GLOBAL_REPO.get_phases(run_id),
        "estimate": GLOBAL_REPO.get_estimate(run_id),
    }


@api_router.get("/api/swarm/{run_id}/ideas", dependencies=[Depends(require_auth)])
def get_ideas(run_id: str):
    return {
        "run_id": run_id,
        "proposals": GLOBAL_REPO.get_proposals(run_id),
        "clusters": GLOBAL_REPO.get_clusters(run_id),
        "critiques": GLOBAL_REPO.get_critiques(run_id),
        "votes": GLOBAL_REPO.get_votes(run_id),
    }


class PermissionRespondRequest(BaseModel):
    request_id: str
    decision: Literal["once", "always", "reject"]


def resolve_permission_request(run_id: str, request_id: str, decision: Literal["once", "always", "reject"]) -> bool:
    entry = PENDING_PERMISSIONS.get(request_id)
    if not entry or entry.get("run_id") != run_id:
        return False
    entry["decision"] = decision
    entry["event"].set()
    emit_and_broadcast(
        entry.get("run_id") or run_id,
        "permission.resolved",
        {"request_id": request_id, "decision": decision},
        agent_id=entry.get("agent_id"),
    )
    return True


@api_router.post("/api/runs/{run_id}/permission/respond", dependencies=[Depends(require_auth)])
async def respond_permission_endpoint(run_id: str, req: PermissionRespondRequest):
    ok = resolve_permission_request(run_id, req.request_id, req.decision)
    if not ok:
        raise HTTPException(status_code=404, detail="Permission request not found")
    return {"status": "ok", "request_id": req.request_id, "decision": req.decision}


@api_router.post("/internal/permission")
async def internal_permission_hook(body: Dict[str, Any]):
    action = str(body.get("action", "tool"))
    resource = str(body.get("resource") or body.get("command") or "")
    profile = str(body.get("profile", "assist"))
    agent_id = str(body.get("agent_id") or "W_backend_0")
    policy = GLOBAL_POLICY_ENGINE.evaluate(action=action, resource=resource, profile=profile)
    if policy.effect == "forbid":
        return {"decision": "reject", "rule_id": policy.rule_id, "reason": policy.reason}
    if policy.effect == "permit":
        return {"decision": "once", "rule_id": policy.rule_id, "reason": policy.reason}
    run_id = _active_hook_run_id(body)
    if not run_id:
        return {"decision": "reject", "rule_id": policy.rule_id, "reason": "No active run to approve permission"}
    request_id = f"perm_{int(time.time() * 1000)}_{os.getpid() % 1000}_{len(PENDING_PERMISSIONS) + 1}"
    ev = asyncio.Event()
    PENDING_PERMISSIONS[request_id] = {
        "event": ev,
        "decision": "reject",
        "run_id": run_id,
        "agent_id": agent_id,
        "payload": body,
    }
    emit_and_broadcast(
        run_id,
        "permission.requested",
        {
            "request_id": request_id,
            "agent_id": agent_id,
            "action": action,
            "resource": resource,
            "preview": body.get("preview", ""),
            "risk_level": body.get("risk_level", "medium"),
            "risk_reasoning": body.get("risk_reasoning", policy.reason),
            "risk_factors": body.get("risk_factors", []),
            "action_summary": body.get("action_summary", action),
            "command": body.get("command", resource),
        },
        agent_id=agent_id,
    )
    timeout_s = float(body.get("wait_timeout_s", body.get("timeout_s", 120.0)))
    try:
        await asyncio.wait_for(ev.wait(), timeout=timeout_s)
    except asyncio.TimeoutError:
        PENDING_PERMISSIONS[request_id]["decision"] = "reject"
    decision = PENDING_PERMISSIONS.pop(request_id, {}).get("decision", "reject")
    return {"request_id": request_id, "decision": decision}


@api_router.post("/internal/compaction")
async def internal_compaction_hook(body: Dict[str, Any]):
    run_id = str(body.get("run_id") or next(iter(ACTIVE_OFFICE_RUNS.keys()), None) or next(iter(ACTIVE_RUNS.keys()), None) or "internal")
    agent_id = str(body.get("agent_id") or "W0")
    stage = int(body.get("stage", 2))
    frac = float(body.get("frac", 0.75))
    emit_and_broadcast(
        run_id,
        "context.stage_changed",
        {"agent_id": agent_id, "stage": stage, "frac": frac, "sessionID": body.get("sessionID")},
        agent_id=agent_id,
    )
    emit_and_broadcast(
        run_id,
        "agent.break_start",
        {"agent_id": agent_id, "kind": "coffee", "reason": "compaction", "duration_s": 5.0, "duration_sim_s": 120},
        agent_id=agent_id,
    )
    emit_and_broadcast(run_id, "agent.break_end", {"agent_id": agent_id}, agent_id=agent_id)
    return {"ok": True, "run_id": run_id}


@api_router.post("/internal/tool")
async def internal_tool_hook(body: Dict[str, Any]):
    run_id = str(body.get("run_id") or next(iter(ACTIVE_OFFICE_RUNS.keys()), None) or next(iter(ACTIVE_RUNS.keys()), None) or "internal")
    agent_id = str(body.get("agent_id") or "W0")
    kind = str(body.get("kind") or "terminal")
    data = str(body.get("data") or "")
    emit_and_broadcast(
        run_id,
        "runtime.stream",
        {"agent_id": agent_id, "stream": kind, "line": data, "kind": kind, "data": data[:400]},
        agent_id=agent_id,
        task_id=body.get("task_id"),
    )
    return {"ok": True, "run_id": run_id}


@api_router.get("/api/runs/{run_id}/events", dependencies=[Depends(require_auth)])
def get_run_events(run_id: str, since_seq: int = 0, limit: int = 100):
    events = GLOBAL_REPO.get_events(run_id=run_id, since_seq=since_seq, limit=limit)
    next_seq = events[-1]["seq"] if events else since_seq
    return {"events": events, "next_seq": next_seq}


@api_router.websocket("/ws/events")
async def websocket_events(
    websocket: WebSocket,
    run_id: Optional[str] = None,
    since_seq: int = 0,
    token: Optional[str] = None,
):
    expected = _expected_token()
    auth_hdr = websocket.headers.get("authorization", "")
    supplied = token or (auth_hdr[len("Bearer "):].strip() if auth_hdr.startswith("Bearer ") else "")
    if not supplied or not hmac.compare_digest(supplied, expected):
        await websocket.close(code=4401)
        return
    if not run_id:
        await websocket.close(code=4400)
        return

    await websocket.accept()
    sub: Optional[WSSubscriber] = None
    sender_task: Optional[asyncio.Task] = None
    try:
        # Replay missed events from durable SQLite WAL log (C2 fix)
        last_sent = since_seq
        backlog = GLOBAL_REPO.get_events(run_id=run_id, since_seq=last_sent, limit=1000)
        for ev in backlog:
            await websocket.send_json(ev)
            last_sent = ev["seq"]

        # Catch any events emitted while sending backlog, then register bounded subscriber
        sub = register_ws_subscriber(run_id, websocket, maxsize=256)
        tail = GLOBAL_REPO.get_events(run_id=run_id, since_seq=last_sent, limit=1000)
        for ev in tail:
            await websocket.send_json(ev)
            last_sent = ev["seq"]

        async def _sender_loop() -> None:
            nonlocal last_sent
            assert sub is not None
            while not sub.closed:
                ev = await sub.queue.get()
                try:
                    if sub.needs_resync:
                        sub.needs_resync = False
                        missed = GLOBAL_REPO.get_events(run_id=run_id, since_seq=last_sent, limit=1000)
                        for m_ev in missed:
                            await websocket.send_json(m_ev)
                            last_sent = m_ev["seq"]
                        if ev.get("seq", 0) <= last_sent:
                            continue
                    if ev.get("seq", 0) > last_sent:
                        await websocket.send_json(ev)
                        last_sent = ev["seq"]
                finally:
                    sub.queue.task_done()

        sender_task = asyncio.create_task(_sender_loop())
        sub.sender_task = sender_task

        while True:
            raw_msg = await websocket.receive_text()
            try:
                cmd = json.loads(raw_msg)
            except Exception:
                continue
            if not isinstance(cmd, dict):
                continue
            if cmd.get("type") == "run.control":
                runner = ACTIVE_OFFICE_RUNS.get(run_id)
                if runner is not None:
                    runner.run_branch_control(str(cmd.get("action", "")), str(cmd.get("branch", "")))
            elif cmd.get("type") == "permission.respond":
                req_id = str(cmd.get("request_id") or "")
                decision = str(cmd.get("decision") or "reject")
                if decision in ("once", "always", "reject"):
                    resolve_permission_request(run_id, req_id, decision)  # type: ignore[arg-type]
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        if sub is not None:
            unregister_ws_subscriber(run_id, sub)
        if sender_task is not None and not sender_task.done():
            sender_task.cancel()
            await asyncio.gather(sender_task, return_exceptions=True)

# ---- WP-18 / WP-19 / WP-22: Internal Plugin Hooks, Policy & FinOps Telemetry ----
@api_router.get("/api/telemetry", dependencies=[Depends(require_auth)])
def get_telemetry():
    return GLOBAL_TELEMETRY.summary()


@api_router.post("/api/telemetry/budget", dependencies=[Depends(require_auth)])
def set_telemetry_budget(payload: Dict[str, Any]):
    cap = float(payload.get("budget_cap_usd", GLOBAL_TELEMETRY.budget_cap_usd))
    GLOBAL_TELEMETRY.budget_cap_usd = max(0.01, cap)
    return GLOBAL_TELEMETRY.summary()


@api_router.post("/api/policy/evaluate", dependencies=[Depends(require_auth)])
def evaluate_policy(payload: Dict[str, Any]):
    dec = GLOBAL_POLICY_ENGINE.evaluate(
        action=str(payload.get("action", "")),
        resource=str(payload.get("resource", "")),
        profile=str(payload.get("profile", "assist")),
        data_class=str(payload.get("data_class", "P")),
        is_hosted=bool(payload.get("is_hosted", False)),
    )
    return {"effect": dec.effect, "rule_id": dec.rule_id, "reason": dec.reason, "matched_rules": dec.matched_rules}


@api_router.post("/api/runs/{run_id}/permission", dependencies=[Depends(require_auth)])
async def resolve_permission_rest(run_id: str, payload: Dict[str, Any]):
    req_id = str(payload.get("request_id", ""))
    decision = str(payload.get("decision", "reject"))
    if decision not in ("once", "always", "reject"):
        raise HTTPException(status_code=400, detail="Invalid permission decision")
    if not resolve_permission_request(run_id, req_id, decision):
        raise HTTPException(status_code=404, detail="Permission request not found")
    return {"ok": True, "request_id": req_id, "decision": decision}


def _active_hook_run_id(payload: Dict[str, Any]) -> Optional[str]:
    rid = str(payload.get("run_id") or _LATEST_RUN_ID or "")
    if rid and GLOBAL_REPO.get_run(rid):
        return rid
    return None


@api_router.post("/internal/audit")
async def internal_audit_hook(payload: Dict[str, Any]):
    rid = _active_hook_run_id(payload)
    agent_id = str(payload.get("agent_id", "W_backend_0"))
    rows = payload.get("rows") or ([payload] if payload.get("file") else [])
    if rid:
        for r in rows:
            fpath = str(r.get("file") or r.get("path") or "")
            if not fpath:
                continue
            hunks = r.get("hunks") or []
            ranges = [[int(h.get("newStart", 1)), int(h.get("newStart", 1)) + max(1, int(h.get("newLen", 1)))] for h in hunks] or [[1, 1]]
            emit_and_broadcast(rid, "file.edit", {"agent_id": agent_id, "path": fpath, "line_ranges": ranges}, agent_id=agent_id)
    return {"ok": True, "recorded": len(rows)}


@api_router.post("/internal/context")
async def internal_context_hook(payload: Dict[str, Any]):
    rid = _active_hook_run_id(payload)
    agent_id = str(payload.get("agent_id", "W_backend_0"))
    stage = int(payload.get("stage", 0))
    frac = float(payload.get("frac", 0.0))
    if rid:
        emit_and_broadcast(rid, "context.stage_changed", {"agent_id": agent_id, "stage": stage, "frac": frac}, agent_id=agent_id)
    return {"ok": True}
