"""
Universal RealGravity MCP Server (Approach B - Layer 2):
Exposes all RealGravity orchestration, pre-mortem, verification, git worktree
apply/rollback, PR gate, Ed25519 assurance verification, FinOps telemetry,
and on-demand 3D View attachment over Model Context Protocol (`stdio` / `FastMCP`).
"""
from __future__ import annotations

import asyncio
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Literal, Optional

try:
    from mcp.server.mcpserver import MCPServer as _FastMCPCls
except ImportError:  # pragma: no cover - mcp 1.x compatibility
    from mcp.server.fastmcp import FastMCP as _FastMCPCls  # type: ignore[no-redef]

from .cli import run_pr_gate
from .gateway.complexity import assess_complexity
from .gateway.upstream import build_default_gateway
from .observability import GLOBAL_TRACER, get_finops_summary
from .office.runner import OfficeRunner
from .settings import REPO_ROOT, Settings
from .swarm import api as swarm_api
from .swarm.assurance import verify_assurance_bundle
from .swarm.controller import SwarmController
from .swarm.planner import apply_plan_edits
from .swarm.rounds.personas import PersonaSeatAllocator
from .swarm.rounds.premortem import PreMortemRound
from .swarm.rounds.wave_dispatcher import WaveDispatcher
from .swarm.scheduler.planner_capacity import CapacityMap
from .swarm.store.repo import SwarmRepository
from .swarm.worktree import GitWorktreeManager

_SETTINGS = Settings.from_env()
GLOBAL_REPO: SwarmRepository = swarm_api.GLOBAL_REPO
GLOBAL_GATEWAY = swarm_api.GLOBAL_GATEWAY
_TEST_LLM_CALLER: Optional[Callable[..., Any]] = None
_FRONTEND_PROC: Optional[subprocess.Popen[Any]] = None


def _make_run_id(prefix: str = "mcp") -> str:
    return f"{prefix}_{int(time.time() * 1000)}_{os.getpid() % 1000}"


def _make_gateway_caller(run_id: str, data_class: str = "P", privacy_mode: str = "free_with_redaction"):
    if _TEST_LLM_CALLER is not None:
        return _TEST_LLM_CALLER

    async def _gw_caller(req: dict, **kwargs):
        alias = str(req.get("alias") or req.get("model") or "code")
        return await GLOBAL_GATEWAY.call(
            alias,
            req,
            priority=1 if kwargs.get("role") == "manager" else 3,
            agent_id=kwargs.get("agent_id") or req.get("agent_id"),
            role=str(kwargs.get("role") or req.get("role") or "worker"),
            run_id=run_id,
            data_class="R" if data_class == "R" else "P",
        )

    return _gw_caller


def _emit_to_repo(run_id: str, event_name: str, payload: Dict[str, Any], **kwargs: Any) -> Dict[str, Any]:
    return GLOBAL_REPO.append_event(
        run_id=run_id,
        event_type=event_name,
        payload=payload,
        mode=kwargs.get("mode", "LIVE"),
        agent_id=kwargs.get("agent_id") or payload.get("agent_id") or payload.get("moderator_id"),
        task_id=kwargs.get("task_id") or payload.get("task_id"),
    )


async def realgravity_run_task(
    goal: str,
    workspace_root: str = ".",
    mode: Literal["office", "adaptive", "swarm"] = "office",
    data_class: Literal["P", "R"] = "P",
    privacy_mode: Literal["strict_local", "no_train_only", "free_with_redaction"] = "free_with_redaction",
    apply_live: bool = True,
) -> Dict[str, Any]:
    """Run an engineering task via RealGravity Office or Complexity-Routed Swarm against workspace_root."""
    ws_path = Path(workspace_root).resolve()
    complexity = assess_complexity(goal, task_kind="build", root_path=ws_path)
    if mode == "swarm" or (mode == "adaptive" and complexity.tier == "high"):
        return await realgravity_run_swarm(
            goal=goal,
            workspace_root=str(ws_path),
            n=complexity.recommended_n,
            task_kind="build",
            data_class=data_class,
            privacy_mode=privacy_mode,
            adaptive_sizing=True,
            auto_apply=apply_live,
        )

    run_id = _make_run_id("run_mcp")
    GLOBAL_REPO.create_run(
        run_id=run_id,
        mode="office",
        n=1,
        privacy_mode=privacy_mode,
        root_path=str(ws_path),
        task_kind="build",
        owner_uid="service:mcp",
    )
    runner = OfficeRunner(
        run_id=run_id,
        goal=goal,
        gateway=GLOBAL_GATEWAY if _TEST_LLM_CALLER is None else None,
        emit=_emit_to_repo,
        settings=_SETTINGS,
        llm_caller=_TEST_LLM_CALLER,
        root_path=ws_path,
        workspace_mode="live_repo" if apply_live else "output_dir",
    )
    swarm_api.ACTIVE_OFFICE_RUNS[run_id] = runner
    with GLOBAL_TRACER.span("mcp.realgravity_run_task", attributes={"run_id": run_id, "tier": complexity.tier}):
        res = await runner.run()
    res["complexity"] = {
        "tier": complexity.tier,
        "score": complexity.score,
        "recommended_alias": complexity.recommended_alias,
    }
    res["finops"] = get_finops_summary(GLOBAL_GATEWAY)
    return res


async def realgravity_run_swarm(
    goal: str,
    workspace_root: str = ".",
    n: int = 10,
    task_kind: Literal["build", "deliberative"] = "build",
    data_class: Literal["P", "R"] = "P",
    privacy_mode: Literal["strict_local", "no_train_only", "free_with_redaction"] = "free_with_redaction",
    adaptive_sizing: bool = True,
    auto_apply: bool = True,
) -> Dict[str, Any]:
    """Run full RealGravity Verification Swarm (Frame -> PreMortem -> Diverge -> Cluster -> Critique -> Vote -> Build -> Assurance)."""
    ws_path = Path(workspace_root).resolve()
    run_id = _make_run_id("swarm_mcp")
    cmap = CapacityMap.from_gateway(GLOBAL_GATEWAY)
    caller = _make_gateway_caller(run_id, data_class=data_class, privacy_mode=privacy_mode)
    ctrl = SwarmController(
        run_id=run_id,
        n=n,
        task_kind=task_kind,
        privacy_mode=privacy_mode,
        root_path=str(ws_path),
        repo=GLOBAL_REPO,
        capacity_map=cmap,
        on_event=lambda ev, pl: _emit_to_repo(run_id, ev, pl),
        llm_caller=caller,
        interactive=False,
        auto_approve_plans=True,
        data_class=data_class,
        adaptive_sizing=adaptive_sizing,
        workspace_mode="live_repo" if auto_apply else "staging",
        auto_apply=auto_apply,
        owner_uid="service:mcp",
    )
    swarm_api.ACTIVE_RUNS[run_id] = ctrl
    with GLOBAL_TRACER.span("mcp.realgravity_run_swarm", attributes={"run_id": run_id, "n": n}):
        report = await ctrl.run_deliberation(goal)
    return {
        "run_id": run_id,
        "state": ctrl.state,
        "n": ctrl.n,
        "winning_cluster": report.get("winning_cluster"),
        "verified_cells": report.get("verified_cells", 0),
        "total_cells": report.get("total_cells", 0),
        "assurance_verdict": report.get("assurance_verdict"),
        "assurance_passed": report.get("assurance_passed"),
        "cell_patches": report.get("cell_patches", {}),
        "verifiability_badge": report.get("verifiability_badge"),
    }


async def realgravity_premortem(
    goal: str,
    run_id: Optional[str] = None,
    selections: Optional[List[str]] = None,
    n: int = 4,
) -> Dict[str, Any]:
    """Generate/cluster Pre-Mortem failure modes or submit risk selections for an active run."""
    if run_id and run_id in swarm_api.ACTIVE_RUNS and selections is not None:
        ctrl = swarm_api.ACTIVE_RUNS[run_id]
        if ctrl.phase_engine:
            ctrl.phase_engine.selected_premortem_failures = list(selections)
            if hasattr(ctrl.phase_engine, "premortem_selection_event"):
                ctrl.phase_engine.premortem_selection_event.set()
        _emit_to_repo(run_id, "swarm.premortem_selected", {"run_id": run_id, "selected_ids": selections})
        return {"status": "selected", "run_id": run_id, "selections": selections}

    rid = run_id or _make_run_id("pm")
    GLOBAL_REPO.create_run(rid, "swarm", n, "free_with_redaction", ".", task_kind="deliberative", owner_uid="service:mcp")
    seats = PersonaSeatAllocator().allocate_seats(rid, n)
    cmap = CapacityMap.from_gateway(GLOBAL_GATEWAY)
    caller = _make_gateway_caller(rid)
    from .swarm.events import SwarmEventStream
    from .swarm.ledger import FailureLedger
    from .swarm.rounds.cluster_local import LocalClusterer

    pm = PreMortemRound(
        run_id=rid,
        seats=seats,
        events=SwarmEventStream(lambda ev, pl: _emit_to_repo(rid, ev, pl)),
        llm_caller=caller,
        wave_dispatcher=WaveDispatcher(cmap, slow_start_fraction=1.0, jitter=0.0),
        clusterer=LocalClusterer(),
        ledger=FailureLedger(GLOBAL_REPO),
    )
    clusters = await pm.execute(goal)
    return {
        "run_id": rid,
        "clusters": [
            {"id": c.id, "name": c.name, "summary": c.summary, "members": len(c.member_ids)}
            for c in clusters
        ],
    }


async def realgravity_plan_action(
    run_id: str,
    action: Literal["approve", "edit", "replan"] = "approve",
    edits: Optional[Dict[str, Any]] = None,
    feedback: str = "",
) -> Dict[str, Any]:
    """Approve, edit, or replan a pending Task DAG."""
    ctrl = swarm_api.ACTIVE_RUNS.get(run_id)
    if action == "approve":
        if ctrl and hasattr(ctrl, "plan_approval_event"):
            ctrl.plan_approval_event.set()
        _emit_to_repo(run_id, "plan.approved", {"run_id": run_id, "plan_version": 1, "approved": True})
        return {"status": "approved", "run_id": run_id}
    if action == "edit":
        dag_res = None
        if edits and "nodes" in edits and "edges" in edits:
            dag_res = apply_plan_edits({"nodes": edits.get("nodes", []), "edges": edits.get("edges", [])}, edits)
        _emit_to_repo(run_id, "plan.edited", {"run_id": run_id, "changes": list((edits or {}).keys())})
        return {"status": "edited", "run_id": run_id, "dag": dag_res}
    _emit_to_repo(run_id, "plan.replanned", {"run_id": run_id, "feedback": feedback})
    return {"status": "replanned", "run_id": run_id, "feedback": feedback}


async def realgravity_steer(
    run_id: str,
    command: Literal["pause", "resume", "cancel", "directive"],
    directive_prompt: str = "",
) -> Dict[str, Any]:
    """Steer a live run (pause, resume, cancel) or send a manager directive."""
    if command == "directive":
        caller = _make_gateway_caller(run_id)
        req = {
            "alias": "manager",
            "role": "manager",
            "messages": [
                {"role": "system", "content": "You are Diya, engineering manager of RealGravity. Be concise."},
                {"role": "user", "content": directive_prompt},
            ],
            "max_tokens": 512,
            "temperature": 0.2,
        }
        res = await caller(req, agent_id="M0", role="manager")
        content = res.content if hasattr(res, "content") else str((res or {}).get("content", ""))
        return {"status": "ok", "run_id": run_id, "reply": content}

    if run_id in swarm_api.ACTIVE_OFFICE_RUNS:
        runner = swarm_api.ACTIVE_OFFICE_RUNS[run_id]
        if command == "pause":
            runner.pause()
        elif command == "resume":
            runner.resume()
        elif command == "cancel":
            runner.cancel()
        return {"status": "ok", "run_id": run_id, "state": runner.state}

    ctrl = swarm_api.ACTIVE_RUNS.get(run_id)
    if not ctrl:
        return {"status": "not_found", "run_id": run_id}
    ctrl.steer(command)
    return {"status": "ok", "run_id": run_id, "state": ctrl.state}


async def realgravity_permission_respond(
    run_id: str,
    request_id: str,
    decision: Literal["once", "always", "reject"],
) -> Dict[str, Any]:
    """Resolve a pending `/internal/permission` risk gate directly from the IDE."""
    ok = swarm_api.resolve_permission_request(run_id, request_id, decision)
    return {"ok": ok, "run_id": run_id, "request_id": request_id, "decision": decision}


async def realgravity_apply_changes(run_id: str, workspace_root: str = ".") -> Dict[str, Any]:
    """Apply verified `agent/<run_id>` branch or candidate patches into workspace_root."""
    ws_path = Path(workspace_root).resolve()
    mgr = GitWorktreeManager(ws_path, run_id)
    applied_git = mgr.apply_to_workspace() if mgr.is_git_repo else False
    applied_files: List[str] = []
    ctrl = swarm_api.ACTIVE_RUNS.get(run_id)
    if ctrl and ctrl.final_report.get("cell_patches"):
        files_map: Dict[str, str] = {}
        for p in ctrl.final_report["cell_patches"].values():
            if p.get("verified") and p.get("files") and p.get("code"):
                files_map[str(p["files"][0])] = str(p["code"])
        if files_map:
            applied_files = mgr.write_verified_files(files_map, ws_path)
    return {"ok": bool(applied_git or applied_files), "run_id": run_id, "applied_git": applied_git, "applied_files": applied_files}


async def realgravity_rollback(run_id: str, workspace_root: str = ".") -> Dict[str, Any]:
    """Cleanly discard `agent/<run_id>` branch and prune worker worktrees."""
    mgr = GitWorktreeManager(Path(workspace_root).resolve(), run_id)
    ok = mgr.rollback_run()
    return {"ok": ok, "run_id": run_id}


async def realgravity_pr_gate(
    workspace_root: str = ".",
    diff_text: Optional[str] = None,
) -> Dict[str, Any]:
    """Run L0/L1 + security scan + signed Assurance Case over git diff or supplied diff_text."""
    ws_path = Path(workspace_root).resolve()
    if diff_text is None:
        proc = subprocess.run(["git", "diff", "HEAD"], cwd=ws_path, capture_output=True, text=True, check=False)
        diff_text = proc.stdout or ""
    with tempfile.TemporaryDirectory(prefix="rg_mcp_pr_") as tmp:
        out_json = Path(tmp) / "assurance.json"
        out_md = Path(tmp) / "summary.md"
        code = run_pr_gate(diff_text, ws_path, out_json, out_md, run_id=_make_run_id("pr"))
        assurance = json.loads(out_json.read_text(encoding="utf-8")) if out_json.is_file() else {}
        md = out_md.read_text(encoding="utf-8") if out_md.is_file() else ""
        return {"passed": code == 0, "exit_code": code, "markdown": md, "assurance": assurance}


async def realgravity_verify_assurance(run_id: str) -> Dict[str, Any]:
    """Verify Ed25519 signature and SHA-256 attestation chain for a run."""
    rec = GLOBAL_REPO.get_assurance_case(run_id)
    if not rec:
        return {"found": False, "run_id": run_id, "signature_valid": False, "passed": False}
    case_obj = json.loads(rec["case_json"])
    attestations = GLOBAL_REPO.get_attestations(run_id) if hasattr(GLOBAL_REPO, "get_attestations") else None
    sig_ok, errors = verify_assurance_bundle(
        rec["case_json"],
        rec["signature_b64"],
        rec["public_key_b64"],
        attestations=attestations,
    )
    return {
        "found": True,
        "run_id": run_id,
        "signature_valid": bool(sig_ok),
        "errors": errors,
        "passed": bool(rec["passed"]) and bool(sig_ok),
        "case": case_obj,
        "markdown": rec["markdown"],
    }


async def realgravity_gateway_status() -> Dict[str, Any]:
    """Return live provider health, CircuitBreaker states, Semantic Cache hit rate, Complexity Router, and Edge Fallback telemetry."""
    return {
        "gate": GLOBAL_GATEWAY.hub.gate_state(),
        "finops": get_finops_summary(GLOBAL_GATEWAY),
        "traces": GLOBAL_TRACER.recent_spans(limit=10),
    }


def _port_open(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.3)
        return sock.connect_ex((host, port)) == 0


async def realgravity_open_3d_view(
    run_id: str = "",
    spawn_server: bool = False,
    port: int = 5173,
) -> Dict[str, Any]:
    """Return the on-demand 3D Office/Swarm Hall URL and optionally start the Vite viewer on demand."""
    global _FRONTEND_PROC
    url = f"http://localhost:{port}/" + (f"?run_id={run_id}" if run_id else "")
    started = False
    if spawn_server and not _port_open("localhost", port):
        npm_cmd = "npm.cmd" if sys.platform == "win32" else "npm"
        _FRONTEND_PROC = subprocess.Popen(
            [npm_cmd, "--prefix", str(REPO_ROOT / "frontend"), "run", "dev", "--", "--port", str(port)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        started = True
    return {"url": url, "run_id": run_id, "server_started": started}


def create_mcp_server() -> _FastMCPCls:
    mcp = _FastMCPCls("RealGravity")
    for fn in (
        realgravity_run_task,
        realgravity_run_swarm,
        realgravity_premortem,
        realgravity_plan_action,
        realgravity_steer,
        realgravity_permission_respond,
        realgravity_apply_changes,
        realgravity_rollback,
        realgravity_pr_gate,
        realgravity_verify_assurance,
        realgravity_gateway_status,
        realgravity_open_3d_view,
    ):
        mcp.tool()(fn)

    @mcp.resource("realgravity://3d-view/{run_id}")
    def resource_3d_view(run_id: str) -> str:
        return json.dumps({"url": f"http://localhost:5173/?run_id={run_id}", "run_id": run_id})

    return mcp


def create_mcp_http_app():
    """Return a mounted Starlette Streamable HTTP ASGI app serving all RealGravity MCP tools."""
    server = create_mcp_server()
    if hasattr(server, "streamable_http_app"):
        return server.streamable_http_app(streamable_http_path="/")
    if hasattr(server, "sse_app"):
        return server.sse_app()
    return None


def main(argv: Optional[List[str]] = None) -> None:
    import argparse

    parser = argparse.ArgumentParser(description="RealGravity Universal MCP Server")
    parser.add_argument(
        "--transport",
        choices=("stdio", "streamable-http", "sse"),
        default="stdio",
    )
    args = parser.parse_args(argv)
    server = create_mcp_server()
    server.run(transport=args.transport)


if __name__ == "__main__":
    main()
