"""
FastAPI REST and WebSocket Router for the unified RealGravity Control Plane (WP-05, WP-06, WP-08).
"""
from __future__ import annotations
import asyncio
import hmac
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional
import yaml
from fastapi import APIRouter, Depends, Header, HTTPException, Query, WebSocket, WebSocketDisconnect
from pydantic import BaseModel
from ..gateway.upstream import build_default_gateway
from ..office.runner import OfficeRunner
from ..settings import BRIDGE_ROOT, Settings
from .controller import SwarmController
from .rounds.estimator import RunEstimator
from .scheduler.admission import AdmissionController
from .scheduler.planner_capacity import CapacityMap
from .store.repo import SwarmRepository

api_router = APIRouter()

_SETTINGS = Settings.from_env()
GLOBAL_REPO = SwarmRepository(_SETTINGS.db_path)
GLOBAL_GATEWAY = build_default_gateway(settings=_SETTINGS)
GLOBAL_CAPACITY_MAP = CapacityMap.from_gateway(GLOBAL_GATEWAY)

ACTIVE_RUNS: Dict[str, SwarmController] = {}
ACTIVE_OFFICE_RUNS: Dict[str, OfficeRunner] = {}
ACTIVE_TASKS: Dict[str, asyncio.Task] = {}
WS_SUBSCRIPTIONS: Dict[str, List[WebSocket]] = {}
RUNTIME_CONFIG: Dict[str, Any] = {
    "model_id": "openrouter/google/gemma-4-31b-it:free",
    "concurrency_limit": 4,
    "speed_factor": 1,
    "break_policy": {"enabled": True, "energy_threshold": 30},
}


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


def emit_and_broadcast(
    run_id: str,
    event_name: str,
    payload: Dict[str, Any],
    *,
    mode: Literal["LIVE", "REPLAY", "SIMULATION"] = "LIVE",
    agent_id: Optional[str] = None,
    task_id: Optional[str] = None,
) -> Dict[str, Any]:
    envelope = GLOBAL_REPO.append_event(
        run_id=run_id,
        event_type=event_name,
        payload=payload,
        mode=mode,
        agent_id=agent_id or payload.get("agent_id") or payload.get("moderator_id"),
        task_id=task_id or payload.get("task_id"),
    )
    clients = list(WS_SUBSCRIPTIONS.get(run_id, []))
    for client in clients:
        try:
            loop = asyncio.get_running_loop()
            loop.create_task(client.send_json(envelope))
        except RuntimeError:
            pass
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
    return dict(RUNTIME_CONFIG)


@api_router.get("/api/runs", dependencies=[Depends(require_auth)])
def list_runs():
    return GLOBAL_REPO.list_runs()


@api_router.get("/api/org", dependencies=[Depends(require_auth)])
def get_org():
    return {"agents": []}


@api_router.get("/api/metrics", dependencies=[Depends(require_auth)])
def get_metrics(run_id: str = ""):
    if run_id and run_id in ACTIVE_OFFICE_RUNS:
        return ACTIVE_OFFICE_RUNS[run_id].metrics
    return {"llm_calls": 0, "tool_calls": 0, "tokens_in": 0, "tokens_out": 0}


@api_router.post("/api/tasks", dependencies=[Depends(require_auth)])
@api_router.post("/runs", dependencies=[Depends(require_auth)])
@api_router.post("/api/runs", dependencies=[Depends(require_auth)])
async def create_task(req: SwarmRunRequest):
    run_id = f"run_{int(time.time() * 1000)}_{os.getpid() % 1000}"
    swarm_opts = req.swarm or (req.options.get("swarm", {}) if req.options else {})
    size = req.swarm_size or (req.options.get("swarm_size") if req.options else None) or int(swarm_opts.get("size", 10))
    kind = str(swarm_opts.get("task_kind", "deliberative"))
    privacy = str(swarm_opts.get("privacy_mode", "free_with_redaction"))
    data_class = str(swarm_opts.get("data_class", "P"))
    root = str(swarm_opts.get("root", "."))
    effective_mode = (req.options.get("mode") if req.options else None) or req.mode
    auto_approve = req.options.get("auto_approve_plans", False) if req.options else False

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
        )
        ACTIVE_OFFICE_RUNS[run_id] = office_runner
        ACTIVE_TASKS[run_id] = asyncio.create_task(office_runner.run())
        return {"task_id": run_id, "run_id": run_id, "mode": effective_mode, "status": "RUNNING"}

    async def _gw_caller(call_req: dict, **kwargs):
        alias = call_req.get("alias") or call_req.get("model") or "manager"
        return await GLOBAL_GATEWAY.call(
            alias,
            call_req,
            run_id=run_id,
            agent_id=kwargs.get("agent_id"),
            role=kwargs.get("role", "worker"),
            data_class="R" if data_class == "R" else "P",
        )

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
def cancel_task(run_id: str):
    if run_id in ACTIVE_RUNS:
        ACTIVE_RUNS[run_id].steer("cancel")
    if run_id in ACTIVE_OFFICE_RUNS:
        ACTIVE_OFFICE_RUNS[run_id].cancel()
    t = ACTIVE_TASKS.get(run_id)
    if t and not t.done():
        t.cancel()
    return {"ok": True, "run_id": run_id}


@api_router.post("/api/tasks/cancel_all", dependencies=[Depends(require_auth)])
def cancel_all_tasks():
    for rid in list(ACTIVE_TASKS.keys()):
        cancel_task(rid)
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
    for p in sorted(target.rglob("*")):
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
def submit_consent(run_id: str, consent: ConsentRequest):
    emit_and_broadcast(run_id, "swarm.consent", {"run_id": run_id, "accepted": consent.accepted_providers})
    return {"status": "ok", "accepted": consent.accepted_providers}


@api_router.post("/api/swarm/{run_id}/steer", dependencies=[Depends(require_auth)])
def steer_swarm(run_id: str, steer: SteerRequest):
    if run_id in ACTIVE_OFFICE_RUNS:
        runner = ACTIVE_OFFICE_RUNS[run_id]
        if steer.type == "pause":
            runner.pause()
        elif steer.type == "resume":
            runner.resume()
        elif steer.type == "cancel":
            cancel_task(run_id)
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
    return {"status": "profiled", "ts": time.time()}


@api_router.post("/api/swarm/{run_id}/frame/approve", dependencies=[Depends(require_auth)])
def approve_frame(run_id: str, app: FrameApproveRequest):
    emit_and_broadcast(run_id, "swarm.frame", {"run_id": run_id, "approved": app.approved})
    return {"status": "ok", "approved": app.approved}


@api_router.post("/api/runs/{run_id}/premortem/select", dependencies=[Depends(require_auth)])
def select_premortem(run_id: str, req: PremortemSelectRequest):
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
def approve_plan(run_id: str, req: PlanApproveRequest):
    ctrl = ACTIVE_RUNS.get(run_id)
    if ctrl and hasattr(ctrl, "plan_approval_event"):
        ctrl.plan_approval_event.set()
    emit_and_broadcast(run_id, "plan.approved", {"run_id": run_id, "plan_version": 1, "approved": req.approved})
    return {"status": "ok"}


@api_router.post("/api/runs/{run_id}/plan/edit", dependencies=[Depends(require_auth)])
def edit_plan(run_id: str, req: PlanEditRequest):
    emit_and_broadcast(run_id, "plan.edited", {"run_id": run_id, "version": 2, "changes": list(req.edits.keys())})
    return {"status": "ok"}


@api_router.post("/api/runs/{run_id}/plan/replan", dependencies=[Depends(require_auth)])
def replan(run_id: str, req: PlanReplanRequest):
    emit_and_broadcast(run_id, "plan.replanned", {"run_id": run_id, "feedback": req.feedback})
    return {"status": "ok"}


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
    try:
        # Replay missed events from durable SQLite WAL log (C2 fix)
        last_sent = since_seq
        backlog = GLOBAL_REPO.get_events(run_id=run_id, since_seq=last_sent, limit=1000)
        for ev in backlog:
            await websocket.send_json(ev)
            last_sent = ev["seq"]

        # Catch any events emitted while sending backlog, then register live subscription
        tail = GLOBAL_REPO.get_events(run_id=run_id, since_seq=last_sent, limit=1000)
        WS_SUBSCRIPTIONS.setdefault(run_id, []).append(websocket)
        for ev in tail:
            await websocket.send_json(ev)
            last_sent = ev["seq"]

        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        subs = WS_SUBSCRIPTIONS.get(run_id, [])
        if websocket in subs:
            subs.remove(websocket)
