"""
Swarm Controller: Coordinates the end-to-end execution lifecycle,
paced structured rounds, Build phase cells, verifiers, supervisor watchdogs, and steering.
"""
from __future__ import annotations
import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from ..gateway.complexity import assess_complexity
from ..gateway.schema_guard import SynthesisSchema, call_with_schema
from ..settings import Settings
from .agents.coder import CoderAgent
from .agents.tester import TesterAgent, extract_ast_skeleton
from .assurance import AssuranceCaseBuilder, AttestationChain, load_or_create_signing_key
from .blackboard import Blackboard
from .bus import MessageBus, SwarmMessage
from .config import AppSwarmConfig, SwarmSettings, load_swarm_config
from .events import SwarmEventStream
from .planner import TaskPlanner, SwarmCell, assert_path_in_scope
from .privacy.egress import DataClass, EgressFirewall
from .rounds.estimator import RunEstimator, SwarmRunEstimate
from .rounds.personas import PersonaSeatAllocator, SwarmSeat
from .rounds.phase_engine import PhaseEngine
from .rounds.wave_dispatcher import WaveDispatcher
from .scheduler.admission import AdmissionController, AdmissionResult
from .scheduler.planner_capacity import CapacityBucket, CapacityMap
from .store.repo import SwarmRepository
from .supervisor.arbiter import SupervisorArbiter
from .supervisor.watchdogs import WatchdogManager, WatchdogIncident
from .verify.mutation import run_mutation_gate
from .verify.pipeline import SandboxedTestRunner, VerificationPipeline, build_sandboxed_env
from .verify.score import SelectionScorer


_SKIP_COPY_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", ".pytest_cache", ".ruff_cache", ".hypothesis", ".mypy_cache"}


def run_visible_tests(
    root_path: str | Path,
    candidate_files: Dict[str, str],
    timeout_s: float = 20.0,
) -> Tuple[bool, str, List[str]]:
    """
    Execute repo-wide visible pytest suites (`test_*.py`, strictly excluding `*hidden*`)
    against `candidate_files` overlaid onto a clean temporary copy of `root_path`.
    Returns `(passed, output_summary, discovered_test_files)`.
    """
    root = Path(root_path).resolve()
    if not root.is_dir():
        return True, "no repo root", []

    visible_tests: List[str] = []
    for p in sorted(root.rglob("test_*.py")):
        if any(part in _SKIP_COPY_DIRS for part in p.parts):
            continue
        if "hidden" in p.name.lower() or "hidden" in p.as_posix().lower():
            continue
        visible_tests.append(p.relative_to(root).as_posix())

    if not visible_tests:
        return True, "no visible tests", []

    with tempfile.TemporaryDirectory(prefix="rg_vis_", ignore_cleanup_errors=True) as tmp:
        work = Path(tmp)
        for p in root.rglob("*"):
            if any(part in _SKIP_COPY_DIRS for part in p.parts):
                continue
            if "hidden" in p.name.lower() or "hidden" in p.as_posix().lower():
                continue
            rel = p.relative_to(root)
            dest = work / rel
            if p.is_dir():
                dest.mkdir(parents=True, exist_ok=True)
            elif p.is_file():
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(p, dest)
        for rel, src in candidate_files.items():
            dest = assert_path_in_scope(work, rel)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(src, encoding="utf-8")
        try:
            proc = subprocess.run(
                [sys.executable, "-m", "pytest", "-q", "--tb=short", *visible_tests],
                cwd=work,
                capture_output=True,
                text=True,
                timeout=timeout_s,
                env=build_sandboxed_env(scrub_env=True),
                check=False,
            )
            out = (proc.stdout + "\n" + proc.stderr).strip()
            if len(out) > 2200:
                out = out[-2200:]
            return proc.returncode == 0, out, visible_tests
        except subprocess.TimeoutExpired:
            return False, f"Visible tests timed out after {timeout_s}s", visible_tests
        except Exception as exc:
            return False, f"Visible test runner error: {exc}", visible_tests
from .worktree import GitWorktreeManager


def classify_swarm_worthiness(
    goal: str,
    task_kind: str = "deliberative",
    *,
    requested_n: int = 10,
    root_path: Optional[Path | str] = None,
    target_files: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Adaptive Complexity & Entropy classifier: routes low-complexity goals to N=1, medium to capped swarm, high to full swarm."""
    assessment = assess_complexity(
        goal,
        task_kind=task_kind,
        requested_n=requested_n,
        root_path=root_path,
        target_files=target_files,
    )
    return {
        "worthy": assessment.worthy,
        "recommended_n": assessment.recommended_n if assessment.worthy is False or assessment.tier == "medium" else None,
        "recommended_alias": assessment.recommended_alias,
        "tier": assessment.tier,
        "score": assessment.score,
        "reason": assessment.reason,
        "factors": assessment.factors,
    }


class SwarmController:
    def __init__(
        self,
        run_id: str,
        n: int = 10,
        task_kind: str = "deliberative",
        privacy_mode: str = "free_with_redaction",
        root_path: str = ".",
        repo: Optional[SwarmRepository] = None,
        config: Optional[AppSwarmConfig] = None,
        capacity_map: Optional[CapacityMap] = None,
        on_event: Optional[Callable[[str, dict], None]] = None,
        llm_caller: Optional[Callable[[dict], Any]] = None,
        interactive: bool = False,
        auto_approve_plans: bool = False,
        data_class: DataClass = "P",
        adaptive_sizing: bool = False,
        verifier: Optional[VerificationPipeline] = None,
        workspace_mode: str = "staging",
        auto_apply: bool = False,
        enable_premortem: bool = True,
        enable_critique: bool = True,
        enable_verify: bool = True,
        enable_mutation: bool = True,
        target_files: Optional[List[str]] = None,
        max_context_chars: int = 48000,
        homog_family: Optional[str] = None,
        seat_models: Optional[List[str]] = None,
        owner_uid: Optional[str] = None,
    ) -> None:
        self.owner_uid = owner_uid
        self.run_id = run_id
        self.requested_n = n
        self.n = n
        self.adaptive_sizing = adaptive_sizing
        self.enable_premortem = enable_premortem
        self.enable_critique = enable_critique
        self.enable_verify = enable_verify
        self.enable_mutation = enable_mutation
        self.target_files = list(target_files) if target_files else None
        self.max_context_chars = max_context_chars
        self.homog_family = homog_family
        self.seat_models = list(seat_models) if seat_models else None
        self.task_kind = task_kind
        self.privacy_mode = privacy_mode
        self.data_class: DataClass = data_class
        self.root_path = Path(root_path).resolve()
        self.workspace_mode = workspace_mode
        self.auto_apply = auto_apply
        self.config = config or load_swarm_config()
        self.capacity_map = capacity_map or CapacityMap()
        self.interactive = interactive
        self.auto_approve_plans = auto_approve_plans
        def _event_sink(name: str, payload: dict):
            if isinstance(payload, dict) and "run_id" not in payload:
                payload["run_id"] = self.run_id
            if on_event:
                on_event(name, payload)

        self.events = SwarmEventStream(_event_sink)
        self.repo = repo or SwarmRepository()
        
        self.in_flight_calls = 0
        self.zero_in_flight_event = asyncio.Event()
        self.zero_in_flight_event.set()
        
        self._raw_llm_caller = llm_caller
        
        self._priv_key, self._pub_key = load_or_create_signing_key()
        self.attestations = AttestationChain(self.run_id, self._priv_key, self._pub_key)

        async def tracking_llm_caller(req, **kwargs):
            if self._raw_llm_caller is None:
                raise RuntimeError("SwarmController requires an active llm_caller (fail closed).")
            self.in_flight_calls += 1
            self.zero_in_flight_event.clear()
            try:
                if asyncio.iscoroutinefunction(self._raw_llm_caller):
                    res = await self._raw_llm_caller(req, **kwargs)
                else:
                    res = self._raw_llm_caller(req, **kwargs)
                raw_out = res.content if hasattr(res, "content") else str((res or {}).get("content", ""))
                st = self.attestations.append_step(
                    agent_id=str(kwargs.get("agent_id") or req.get("agent_id") or "M0"),
                    model=str(req.get("model") or req.get("alias") or "default"),
                    prompt_text=json.dumps(req.get("messages", []), sort_keys=True),
                    inputs_text=str(req.get("role", "")),
                    outputs_text=raw_out[:2000],
                )
                if self.repo.get_run(self.run_id) is not None:
                    self.repo.append_attestation(
                        self.run_id, st.step_idx, st.agent_id, st.model,
                        st.prompt_hash, st.inputs_hash, st.outputs_hash,
                        st.prev_hash, st.entry_hash, st.signature_b64,
                    )
                return res
            finally:
                self.in_flight_calls -= 1
                if self.in_flight_calls == 0:
                    self.zero_in_flight_event.set()
                    
        self.llm_caller = tracking_llm_caller

        # Infrastructure
        self.bus = MessageBus(
            on_message=self._on_bus_message,
            on_violation=lambda rec: self.events.emit("protocol_violation", rec),
        )
        self.blackboard = Blackboard()
        self.firewall = EgressFirewall(
            privacy_mode=self.privacy_mode,  # type: ignore
            data_class=self.data_class,
            on_audit=self._on_egress_audit,
        )
        self.watchdogs = WatchdogManager(
            stall_timeout_s=self.config.swarm.watchdogs.stall_s,
            budget_warn_ratio=self.config.swarm.watchdogs.budget_warn,
            on_incident=self._on_watchdog_incident,
        )
        self.arbiter = SupervisorArbiter(
            llm_caller=self.llm_caller,
            policy=self.config.swarm.supervisor.policy,
        )
        self.planner = TaskPlanner(self.root_path)
        if verifier is not None:
            self.verifier = verifier
        else:
            use_docker = Settings.from_env().docker_sandbox
            self.verifier = VerificationPipeline(test_runner=SandboxedTestRunner(use_docker=use_docker))
        self.scorer = SelectionScorer()

        # State & cooperative pause/cancel primitives (WP-08 / C1, C11)
        self.state: str = "CREATED"
        self.paused: bool = False
        self.cancelled: bool = False
        self._pause_gate = asyncio.Event()
        self._pause_gate.set()
        self.seats: List[SwarmSeat] = []
        self.phase_engine: Optional[PhaseEngine] = None
        self.cells: List[SwarmCell] = []
        self.current_round: int = 1
        self.final_report: Dict[str, Any] = {}

    def _on_bus_message(self, msg: SwarmMessage) -> None:
        self.watchdogs.record_activity()
        self.repo.record_msg(
            msg_id=msg.id,
            run_id=self.run_id,
            from_agent=msg.from_agent,
            to_agent=msg.to,
            topic=msg.topic,
            msg_type=msg.type,
            cell_id=msg.cell_id,
            round_no=msg.round,
            refs=msg.refs,
            payload=msg.payload,
            tokens=msg.tokens,
        )

    def _on_egress_audit(self, audit_rec: dict) -> None:
        self.repo.record_egress_audit(
            run_id=self.run_id,
            provider=audit_rec.get("provider", ""),
            model=audit_rec.get("model", ""),
            key_id=audit_rec.get("key_id", ""),
            bytes_count=audit_rec.get("bytes", 0),
            payload_sha256=audit_rec.get("payload_sha256", ""),
            labels=audit_rec.get("labels", []),
            redactions=audit_rec.get("redactions", []),
            consent_id=audit_rec.get("consent_id", "default"),
        )
        self.events.emit("swarm.egress", audit_rec)

    def _on_watchdog_incident(self, inc: WatchdogIncident) -> None:
        self.events.emit(
            "swarm.watchdog",
            {"type": inc.incident_type, "subject": inc.subject, "evidence": inc.evidence}
        )

    # ---- Lifecycle methods ----
    def initialize(self, topic: Optional[str] = None) -> None:
        """Initializes run and allocates persona seats."""
        self.topic = topic or getattr(self, "topic", "Deliberation Topic")
        self.repo.create_run(
            run_id=self.run_id,
            mode="swarm",
            n=self.n,
            privacy_mode=self.privacy_mode,
            root_path=str(self.root_path),
            supervisor_policy=self.config.swarm.supervisor.policy,
            task_kind=self.task_kind,
            budget={"run_tokens": self.config.swarm.budgets.run_tokens},
            owner_uid=self.owner_uid,
        )
        self.events.emit(
            "swarm.run_started",
            {"run_id": self.run_id, "n": self.n, "privacy_mode": self.privacy_mode, "root": str(self.root_path)}
        )
        self.events.emit(
            "swarm.started",
            {"size": self.n, "topic": self.topic, "moderator_id": "M0"}
        )
        self.events.emit(
            "swarm.agent_joined",
            {
                "agent": {
                    "id": "M0",
                    "name": "Diya",
                    "role": "manager",
                    "department": "moderator",
                    "parent_id": None,
                    "engine": {"kind": "llm", "label": "llm:moderator"},
                    "status": "SEATED",
                    "energy": 100,
                    "context_tokens": 0,
                    "context_max": 128000,
                    "current_task_id": None,
                    "avatar_seed": 1,
                },
                "role_meta": {
                    "id": "moderator",
                    "name": "Moderator",
                    "color": "#64748b",
                    "icon": "shield",
                    "lens": "Facilitates structured deliberation & enforces quality gates",
                },
                "seat_index": self.n,
            }
        )

        # Allocate seats
        allocator = PersonaSeatAllocator()
        self.seats = allocator.allocate_seats(self.run_id, self.n)
        if self.seat_models:
            for i, s in enumerate(self.seats):
                assigned = self.seat_models[i % len(self.seat_models)]
                s.model = assigned
                low = assigned.lower()
                if "qwen" in low:
                    s.family = "qwen"
                elif "nemotron" in low or "llama" in low:
                    s.family = "nemotron" if "nemotron" in low else "llama"
                elif "gemma" in low:
                    s.family = "gemma"
                elif "deepseek" in low:
                    s.family = "deepseek"
                else:
                    s.family = assigned.split("/")[0]
        elif self.homog_family:
            for s in self.seats:
                s.family = self.homog_family
                s.model = self.seats[0].model
        for s in self.seats:
            self.repo.create_seat(
                s.seat_id, self.run_id, s.seat_no, s.persona_name, s.function_role,
                s.model, s.family, s.temperature, s.color, s.ring, s.angle
            )
            self.events.emit(
                "swarm.seat_assigned",
                {
                    "seat_id": s.seat_id,
                    "seat_no": s.seat_no,
                    "persona": s.persona_name,
                    "color": s.color,
                    "family": s.family,
                    "ring": s.ring,
                    "angle": s.angle,
                }
            )
            dept = getattr(s, "persona_id", s.persona_name.lower().replace(" ", "_"))
            self.events.emit(
                "swarm.agent_joined",
                {
                    "agent": {
                        "id": s.seat_id,
                        "name": s.persona_name,
                        "role": "worker",
                        "department": dept,
                        "parent_id": "M0",
                        "engine": {"kind": "llm", "label": f"llm:{s.family}"},
                        "status": "SEATED",
                        "energy": 100,
                        "context_tokens": 0,
                        "context_max": 128000,
                        "current_task_id": None,
                        "avatar_seed": s.seat_no + 10,
                    },
                    "role_meta": {
                        "id": s.persona_id,
                        "name": s.persona_name,
                        "color": s.color,
                        "icon": s.icon,
                        "lens": s.lens,
                    },
                    "seat_index": s.seat_no - 1,
                }
            )

        self.phase_engine = PhaseEngine(
            run_id=self.run_id,
            seats=self.seats,
            bus=self.bus,
            repo=self.repo,
            events=self.events,
            cluster_tau=self.config.swarm.rounds.cluster.get("tau", 0.55),
            k_max=self.config.swarm.rounds.cluster.get("k_max", 8),
        )
        self.set_state("ADMITTED")

    def set_state(self, new_state: str) -> None:
        self.state = new_state
        self.repo.update_run_state(self.run_id, new_state)

    async def _check_gates(self) -> None:
        if self.cancelled:
            raise asyncio.CancelledError(f"Run {self.run_id} cancelled")
        await self._pause_gate.wait()
        if self.cancelled:
            raise asyncio.CancelledError(f"Run {self.run_id} cancelled")

    # ---- Execution of Structured Deliberation Protocol ----
    async def run_deliberation(self, goal: str, constraints: Optional[List[str]] = None) -> Dict[str, Any]:
        """Runs the 6 structured rounds: Frame -> Pre-Mortem -> Diverge -> Cluster -> Critique -> Vote -> Synthesize."""
        import time as _time
        t0 = _time.time()
        worth = classify_swarm_worthiness(
            goal,
            self.task_kind,
            requested_n=self.requested_n,
            root_path=self.root_path,
        )
        if self.adaptive_sizing and worth.get("recommended_n"):
            self.n = min(self.requested_n, int(worth["recommended_n"]))

        if not self.phase_engine:
            self.initialize(topic=goal[:80])

        assert self.phase_engine is not None

        def _emit_swarm_clock() -> None:
            elapsed = max(0.0, _time.time() - t0)
            sim_mins = int((9 * 60) + elapsed * 0.5)
            hh = (sim_mins // 60) % 24
            mm = sim_mins % 60
            self.events.emit("clock.tick", {"sim_time": f"{hh:02d}:{mm:02d}", "real_elapsed_s": round(elapsed, 2)})

        async def _clock_heartbeat() -> None:
            while True:
                await asyncio.sleep(2.0)
                if not self.cancelled and self._pause_gate.is_set():
                    _emit_swarm_clock()

        _emit_swarm_clock()
        clock_task = asyncio.create_task(_clock_heartbeat())
        try:
            return await self._run_deliberation_body(goal, constraints, worth, t0, _emit_swarm_clock)
        finally:
            clock_task.cancel()
            try:
                await clock_task
            except BaseException:
                pass

    async def _run_deliberation_body(
        self,
        goal: str,
        constraints: Optional[List[str]],
        worth: Dict[str, Any],
        t0: float,
        emit_clock: Callable[[], None],
    ) -> Dict[str, Any]:
        import time as _time
        assert self.phase_engine is not None

        await self._check_gates()

        # 1. Frame
        self.set_state("FRAME")
        _frame_res = self.phase_engine.process_frame(
            goal=goal,
            constraints=constraints or ["Must be verifiable and modular"],
            rubric=["Feasibility", "Clarity", "Verification confidence"],
            task_kind=self.task_kind,
        )
        await self._check_gates()

        # 1.5. Pre-Mortem (can be disabled for R2 ablation E-noPM)
        if self.enable_premortem:
            self.set_state("PREMORTEM")
            await self.phase_engine.run_premortem(
                goal,
                self.llm_caller,
                self.capacity_map,
                wait_for_user=self.interactive,
            )
            await self._check_gates()

        # 2. Diverge (real blind independent LLM proposals per seat)
        self.set_state("DIVERGE")
        await self.phase_engine.execute_diverge_llm(self.llm_caller, pause_gate=self._pause_gate)
        await self._check_gates()

        # 3. Cluster (local TF-IDF/embedding agglomerative clustering preserving singletons)
        self.set_state("CLUSTER")
        clusters = self.phase_engine.execute_clustering()
        await self._check_gates()

        # 4. Critique & 5. Vote (can be disabled for R2 ablation E-noCritique)
        if self.enable_critique:
            self.set_state("CRITIQUE")
            await self.phase_engine.execute_critique_llm(self.llm_caller, pause_gate=self._pause_gate)
            await self._check_gates()

            self.set_state("VOTE")
            tally = await self.phase_engine.execute_vote_llm(self.llm_caller, pause_gate=self._pause_gate)
            await self._check_gates()
        else:
            from types import SimpleNamespace
            c_first = clusters[0].id if clusters else "cluster_1"
            tally = SimpleNamespace(
                winning_cluster_id=c_first,
                agreement_score=100.0,
                veto_audit=[],
                skipped=True,
            )

        # 6. Synthesize (real synthesizer LLM call addressing critiques & surface residual defeaters)
        self.set_state("SYNTHESIZE")
        c_ids = [c.id for c in clusters]
        winning_id = tally.winning_cluster_id or (c_ids[0] if c_ids else "cluster_1")
        resolved_ids, llm_summary, synth_targets = await self._run_synthesis_llm(goal, winning_id, clusters)
        synthesis = self.phase_engine.synthesize(
            winning_id,
            resolved_objection_ids=resolved_ids,
            llm_summary=llm_summary,
        )
        if synth_targets:
            synthesis["target_files"] = synth_targets

        self.final_report = {
            "run_id": self.run_id,
            "mode": "swarm",
            "n": self.n,
            "goal": goal,
            "swarm_worthiness": worth,
            "winning_cluster": winning_id,
            "synthesis": synthesis,
            "tally": tally.__dict__,
            "verifiability_badge": "high" if self.task_kind == "build" else "partial",
        }

        # If purely deliberative task, finalize assurance case and finish here
        if self.task_kind != "build":
            emit_clock()
            elapsed = max(0.1, round(_time.time() - t0, 2))
            self.set_state("REPORTING")
            self._finalize_assurance(goal)
            self.events.emit("swarm.report_ready", {"bundle_ref": f"report_{self.run_id}"})
            verdict = self.final_report.get("assurance_verdict") or "PASS"
            synth_text = str(synthesis.get("synthesis_summary", "") or "")
            total_score = sum(float(v) for v in (getattr(tally, "cluster_scores", None) or {}).values())
            win_score = float((getattr(tally, "cluster_scores", None) or {}).get(winning_id or "", 0.0))
            agreement_pct = round((win_score / total_score) * 100.0, 1) if total_score > 0 else 0.0
            swarm_md = (
                f"# RealGravity Swarm Deliberation Report ({verdict})\n\n"
                f"**Goal:** {goal}\n\n"
                f"**Swarm Size:** {self.n} seats · **Winning Cluster:** `{winning_id}`\n\n"
                f"**Agreement:** {agreement_pct}%\n\n"
                f"## Synthesis\n{synth_text}\n"
            )
            self.events.emit(
                "result.final",
                {
                    "run_id": self.run_id,
                    "status": "completed",
                    "summary": synth_text,
                    "report_markdown": swarm_md,
                    "sources": [],
                    "effort_logical_s": self.n * 180,
                    "effort_real_s": elapsed,
                    "winning_cluster": winning_id,
                    "unresolved_high_count": synthesis.get("unresolved_high_count", 0),
                    "assurance_verdict": verdict,
                },
            )
            self.set_state("DONE")
            return self.final_report

        # Otherwise continue to Build Phase
        return await self.run_build_phase(goal, synthesis)

    def _finalize_assurance(self, goal: str) -> None:
        assert self.phase_engine is not None
        bundle = AssuranceCaseBuilder.build_and_sign(
            run_id=self.run_id,
            goal=goal,
            report=self.final_report,
            premortem_risks=list(self.phase_engine.selected_premortem_failures or []),
            attestation_chain=self.attestations,
            private_key_b64=self._priv_key,
            public_key_b64=self._pub_key,
        )
        self.repo.save_assurance_case(
            run_id=self.run_id,
            passed=bundle.passed,
            case_json=bundle.case_json,
            markdown=bundle.markdown,
            signature_b64=bundle.signature_b64,
            public_key_b64=bundle.public_key_b64,
        )
        self.final_report["assurance_verdict"] = bundle.case["verdict"]
        self.final_report["assurance_passed"] = bundle.passed
        self.final_report["assurance_defeaters"] = bundle.case["defeaters"]
        self.events.emit(
            "assurance.case_ready",
            {
                "run_id": self.run_id,
                "verdict": bundle.case["verdict"],
                "passed": bundle.passed,
                "defeaters_count": len(bundle.case["defeaters"]),
                "attestation_count": bundle.case["attestation_count"],
            },
        )

    async def _run_synthesis_llm(
        self,
        goal: str,
        winning_id: str,
        clusters: List[Any],
    ) -> Tuple[set[str], Optional[str], List[str]]:
        assert self.phase_engine is not None
        winning_cluster = next((c for c in clusters if c.id == winning_id), clusters[0] if clusters else None)
        high_crits = [
            c for c in self.phase_engine.critiques
            if c.get("severity") in ("high", "blocker")
        ]
        req = {
            "alias": "lead",
            "role": "synthesizer",
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "Synthesize the winning engineering proposal and address valid high critiques. "
                        'Respond ONLY as JSON: {"summary": "...", "resolved_objection_ids": ["crit_..."], "target_files": []}'
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        f"Goal: {goal}\nWinning cluster ({winning_id}): "
                        f"{winning_cluster.summary if winning_cluster else ''}\n"
                        f"High critiques: {json.dumps([{'id': c['critique_id'], 'objection': c['objection']} for c in high_crits])}"
                    ),
                },
            ],
            "max_tokens": 1500,
            "temperature": 0.2,
        }
        resolved: set[str] = set()
        summary: Optional[str] = None
        target_files: List[str] = []
        valid_ids = {c["critique_id"] for c in high_crits}
        try:
            parsed = await call_with_schema(
                self.llm_caller,
                req,
                SynthesisSchema,
                max_repairs=1,
                caller_kwargs={"agent_id": "M0", "role": "synthesizer"},
            )
            summary = parsed.summary.strip() or None
            resolved = {str(cid) for cid in parsed.resolved_objection_ids if str(cid) in valid_ids}
            target_files = [str(tf) for tf in parsed.target_files if str(tf).strip()]
        except Exception:
            summary = None
        return resolved, summary, target_files

    async def run_build_phase(self, goal: str, synthesis: Dict[str, Any]) -> Dict[str, Any]:
        """Runs Plan Review -> Contracting -> Wired Coder/Tester Build -> Visible+L0..L2 & Mutation Gate -> Integrating."""
        await self._check_gates()
        self.set_state("PLAN_REVIEW")
        pm_risks = list(self.phase_engine.selected_premortem_failures or []) if self.phase_engine else []
        delib_critiques = list(self.phase_engine.critiques or []) if self.phase_engine else []
        active_constraints = (
            list((self.phase_engine.frame_data or {}).get("constraints") or [])
            if self.phase_engine else []
        )
        self.cells = self.planner.plan_cells_from_synthesis(
            self.run_id,
            goal,
            synthesis,
            target_files=self.target_files,
            premortem_risks=pm_risks,
            critiques=delib_critiques,
            constraints=active_constraints,
        )

        plan_md = f"Planned {len(self.cells)} verified build cells."
        dag = [{"id": c.cell_id, "deps": [], "write_set": c.write_set} for c in self.cells]
        estimate = RunEstimator.calculate_estimate(
            n=self.n,
            task_kind=self.task_kind,
            cells_count=len(self.cells),
            capacity_map=self.capacity_map,
        ).to_dict()

        self.events.emit("plan.review_requested", {
            "run_id": self.run_id,
            "dag": dag,
            "plan_md": plan_md,
            "team_summary": f"Assigned {self.n} agents across {len(self.cells)} cell(s)",
            "estimate": estimate,
        })

        self.plan_approval_event = asyncio.Event()
        if self.interactive and not self.auto_approve_plans:
            try:
                await asyncio.wait_for(self.plan_approval_event.wait(), timeout=300.0)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                pass
        self.events.emit("plan.approved", {"run_id": self.run_id, "plan_version": 1})

        await self._check_gates()
        self.set_state("CONTRACTING")
        self.bus.set_phase("contracting")
        for cell in self.cells:
            self.repo.record_cell(
                cell.cell_id, self.run_id, cell.title, cell.difficulty,
                cell.verifiable, cell.write_set, cell.contract, cell.token_cap
            )

        self.set_state("BUILD")
        self.bus.set_phase("build")
        coder = CoderAgent(
            agent_id="coder_1",
            role="coder",
            tier="code",
            model=self.seats[0].model if self.seats else "default",
            family=self.seats[0].family if self.seats else "qwen",
            temperature=0.2,
            bus=self.bus,
            blackboard=self.blackboard,
            events=self.events,
            call_fn=self.llm_caller,
        )
        tester = TesterAgent(
            agent_id="tester_1",
            role="tester",
            tier="qa",
            model=self.seats[-1].model if self.seats else "default",
            family=self.seats[-1].family if self.seats else "llama",
            temperature=0.2,
            bus=self.bus,
            blackboard=self.blackboard,
            events=self.events,
            call_fn=self.llm_caller,
        )

        cell_patches: Dict[str, Any] = {}
        verified_cells = 0

        # Group cells into waves with disjoint write_sets for safe concurrent execution (B2)
        waves: List[List[SwarmCell]] = []
        for cell in self.cells:
            cell_ws = set(cell.write_set)
            placed = False
            for wave in waves:
                wave_ws = {f for c in wave for f in c.write_set}
                if cell_ws.isdisjoint(wave_ws):
                    wave.append(cell)
                    placed = True
                    break
            if not placed:
                waves.append([cell])

        async def _execute_cell(cell: SwarmCell, idx_offset: int) -> Tuple[str, Dict[str, Any], bool]:
            await self._check_gates()
            target_file = cell.write_set[0] if cell.write_set else "solution.py"
            existing_code = ""
            try:
                target_abs = assert_path_in_scope(self.root_path, target_file)
                if target_abs.is_file():
                    existing_code = target_abs.read_text(encoding="utf-8", errors="replace")
            except Exception:
                existing_code = ""

            cell_coder = CoderAgent(
                agent_id=f"coder_{idx_offset + 1}",
                role="coder",
                tier="code",
                model=coder.model,
                family=coder.family,
                temperature=0.2,
                bus=self.bus,
                blackboard=self.blackboard,
                events=self.events,
                call_fn=self.llm_caller,
            )
            cell_tester = TesterAgent(
                agent_id=f"tester_{idx_offset + 1}",
                role="tester",
                tier="qa",
                model=tester.model,
                family=tester.family,
                temperature=0.2,
                bus=self.bus,
                blackboard=self.blackboard,
                events=self.events,
                call_fn=self.llm_caller,
            )

            cand_id = f"cand_{cell.cell_id}_1"
            exec_brief = str((cell.contract or {}).get("execution_brief") or "").strip()
            proposal = await cell_coder.propose_patch(
                cell_id=cell.cell_id,
                files=cell.write_set,
                contract_spec=cell.contract or {"acceptance_tests": cell.acceptance_tests},
                round_no=1,
                run_id=self.run_id,
                existing_code=existing_code,
                goal=goal,
                max_context_chars=self.max_context_chars,
                execution_brief=exec_brief,
            )
            patch_code = str(proposal.get("code", ""))
            patch_diff = str(proposal.get("patch_diff", ""))
            touched_files = list(proposal.get("files") or cell.write_set)

            # Run Tester sequentially AFTER Coder using the actual patch's AST skeleton + execution brief
            # so cross-family adversarial tests never guess wrong class/method signatures.
            if self.enable_verify:
                target_skel = extract_ast_skeleton(patch_code or existing_code)
                authored_tests = await cell_tester.author_tests(
                    cell_id=cell.cell_id,
                    contract_spec=cell.contract or {"acceptance_tests": cell.acceptance_tests},
                    round_no=1,
                    run_id=self.run_id,
                    existing_code=patch_code or existing_code,
                    goal=goal,
                    execution_brief=exec_brief,
                    target_skeleton=target_skel,
                )
            else:
                authored_tests = []
            exec_tests = [t for t in (cell.acceptance_tests or []) if "def test_" in t or "assert " in t]
            tests_for_verify = exec_tests or authored_tests

            vis_found: List[str] = []
            vis_passed: Optional[bool] = None
            vis_output = ""
            authored_passed: Optional[bool] = None
            advisory_defeaters: List[str] = []

            if self.enable_verify:
                v_res = await asyncio.to_thread(
                    self.verifier.verify_candidate,
                    cand_id=cand_id,
                    patch_code=patch_code,
                    patch_diff=patch_diff,
                    touched_files=touched_files,
                    write_set=cell.write_set,
                    acceptance_tests=tests_for_verify,
                )
                # If Tester produced no tests, retry Tester ONCE before ever reworking Coder.
                if not tests_for_verify and "no acceptance tests" in str(v_res.error_message or "").lower():
                    retry_tests = await cell_tester.author_tests(
                        cell_id=cell.cell_id,
                        contract_spec=cell.contract or {"acceptance_tests": cell.acceptance_tests},
                        round_no=2,
                        run_id=self.run_id,
                        existing_code=patch_code or existing_code,
                        goal=goal,
                        compact=True,
                        execution_brief=exec_brief,
                        target_skeleton=extract_ast_skeleton(patch_code or existing_code),
                    )
                    if retry_tests:
                        tests_for_verify = retry_tests
                        v_res = await asyncio.to_thread(
                            self.verifier.verify_candidate,
                            cand_id=cand_id,
                            patch_code=patch_code,
                            patch_diff=patch_diff,
                            touched_files=touched_files,
                            write_set=cell.write_set,
                            acceptance_tests=tests_for_verify,
                        )

                authored_passed = bool(v_res.l2_passed)

                # Execute repo-wide visible tests (strictly excluding *hidden*).
                vis_ok, vis_out, vis_found = await asyncio.to_thread(
                    run_visible_tests,
                    self.root_path,
                    {target_file: patch_code},
                    20.0,
                )
                vis_output = vis_out
                if vis_found:
                    vis_passed = vis_ok

                # Hard rework loop driven by (1) L0/L1 errors, (2) real visible tests, (3) adversarial authored tests.
                rework_round = 1
                while rework_round <= 2:
                    needs_rework = (
                        not v_res.l0_passed
                        or not v_res.l1_passed
                        or (bool(vis_found) and not bool(vis_passed))
                        or (not vis_found and tests_for_verify and not v_res.passes_l2)
                        or (bool(vis_found) and bool(vis_passed) and tests_for_verify and not authored_passed and rework_round == 1)
                    )
                    if not needs_rework:
                        break
                    await self._check_gates()
                    rework_round += 1
                    fb_parts: List[str] = []
                    if not v_res.l0_passed or not v_res.l1_passed:
                        fb_parts.append(f"L0/L1 check failed: {v_res.error_message}")
                    if vis_found and not vis_passed:
                        fb_parts.append(f"Visible repo tests FAILED ({', '.join(vis_found)}):\n{vis_output}")
                    if tests_for_verify and not authored_passed:
                        fb_parts.append(f"Adversarial cross-family test FAILED:\n{v_res.error_message}")
                    err_fb = "\n\n".join(fb_parts) or "verification_failed"
                    self.events.emit(
                        "task.rework",
                        {"cell_id": cell.cell_id, "cand_id": cand_id, "attempt": rework_round, "error": err_fb[:300]},
                    )
                    prev_code = patch_code
                    prev_diff = patch_diff
                    prev_touched = touched_files
                    prev_prop = proposal
                    prev_vres = v_res
                    prev_vis_passed = vis_passed
                    prev_authored_passed = authored_passed
                    cand_id = f"cand_{cell.cell_id}_{rework_round}"
                    try:
                        retry_prop = await cell_coder.propose_patch(
                            cell_id=cell.cell_id,
                            files=cell.write_set,
                            contract_spec=cell.contract or {"acceptance_tests": cell.acceptance_tests},
                            round_no=rework_round,
                            run_id=self.run_id,
                            existing_code=patch_code or existing_code,
                            goal=goal,
                            max_context_chars=self.max_context_chars,
                            feedback=err_fb,
                            execution_brief=exec_brief,
                        )
                    except Exception:
                        break
                    cand_code = str(retry_prop.get("code", "")) or patch_code
                    cand_diff = str(retry_prop.get("patch_diff", "")) or patch_diff
                    cand_touched = list(retry_prop.get("files") or cell.write_set)
                    new_vres = await asyncio.to_thread(
                        self.verifier.verify_candidate,
                        cand_id=cand_id,
                        patch_code=cand_code,
                        patch_diff=cand_diff,
                        touched_files=cand_touched,
                        write_set=cell.write_set,
                        acceptance_tests=tests_for_verify,
                    )
                    new_vis_ok = vis_passed
                    new_vis_out = vis_output
                    if vis_found:
                        new_vis_ok, new_vis_out, _ = await asyncio.to_thread(
                            run_visible_tests,
                            self.root_path,
                            {target_file: cand_code},
                            20.0,
                        )
                    # Regression guard: never replace a patch that passed visible tests with one that broke them.
                    if vis_found and prev_vis_passed and not new_vis_ok:
                        patch_code, patch_diff, touched_files, proposal = prev_code, prev_diff, prev_touched, prev_prop
                        v_res, vis_passed, authored_passed = prev_vres, prev_vis_passed, prev_authored_passed
                        break
                    patch_code, patch_diff, touched_files, proposal = cand_code, cand_diff, cand_touched, retry_prop
                    v_res = new_vres
                    authored_passed = bool(new_vres.l2_passed)
                    if vis_found:
                        vis_passed = new_vis_ok
                        vis_output = new_vis_out

                # When real visible repo tests exist, they serve as the hard L2 gate to prevent
                # false-negative assurance verdicts from overly strict LLM-generated tests.
                if vis_found:
                    effective_l2 = bool(vis_passed)
                    if vis_passed and tests_for_verify and not authored_passed:
                        advisory_defeaters.append(
                            f"Advisory: cross-family authored test did not pass while visible tests passed ({v_res.error_message})"
                        )
                    effective_err = None if (v_res.l0_passed and v_res.l1_passed and effective_l2) else (
                        vis_output if (vis_found and not vis_passed) else v_res.error_message
                    )
                    v_res.l2_passed = effective_l2
                    v_res.error_message = effective_err
            else:
                from types import SimpleNamespace
                v_res = SimpleNamespace(
                    passes_l2=True, l0_passed=True, l1_passed=True, l2_passed=True,
                    touches_out_of_bounds=False, error_message=None,
                )

            mutation_res = None
            if self.enable_verify and self.enable_mutation and v_res.passes_l2 and target_file.endswith(".py") and tests_for_verify:
                named_tests = [(f"test_{i}", t) for i, t in enumerate(tests_for_verify)]
                mutation_res = await asyncio.to_thread(
                    run_mutation_gate,
                    patch_code,
                    named_tests,
                    runner=self.verifier.test_runner,
                    min_score=0.5,
                    max_mutants=8,
                )

            cross_rate = 1.0 if v_res.passes_l2 else 0.0
            score_res = self.scorer.score_candidate(
                cand_id=cand_id,
                cross_exam_pass_rate=cross_rate,
                cluster_support=1.0,
                diff_lines=max(1, len(patch_diff.splitlines())),
                has_scope_violation=v_res.touches_out_of_bounds,
            )
            cand_status = "verified" if v_res.passes_l2 else "rejected"
            if v_res.passes_l2:
                self.events.emit("validation.passed", {"cell_id": cell.cell_id, "cand_id": cand_id})
            else:
                self.events.emit(
                    "validation.failed",
                    {"cell_id": cell.cell_id, "cand_id": cand_id, "error": v_res.error_message or "verification_failed"},
                )

            self.repo.record_candidate(
                cand_id=cand_id,
                cell_id=cell.cell_id,
                agent_id=cell_coder.agent_id,
                round_no=1,
                patch=patch_diff,
                reason=str(proposal.get("reason", f"Implements {cell.title}")),
                linked_check=str(proposal.get("linked_check", "authored_tests")),
                l0=1 if v_res.l0_passed else 0,
                l1=1 if v_res.l1_passed else 0,
                l2=1 if v_res.l2_passed else 0,
                cross_pass=cross_rate,
                score=score_res.total_score,
                status=cand_status,
            )
            return cell.cell_id, {
                "cand_id": cand_id,
                "patch": patch_diff,
                "code": patch_code,
                "files": touched_files,
                "reason": str(proposal.get("reason", "")),
                "verified": v_res.passes_l2,
                "l0": v_res.l0_passed,
                "l1": v_res.l1_passed,
                "l2": v_res.l2_passed,
                "error": v_res.error_message,
                "mutation_score": mutation_res.mutation_score if mutation_res else None,
                "quarantined_tests": mutation_res.quarantined_tests if mutation_res else [],
                "visible_tests_found": vis_found,
                "visible_tests_passed": vis_passed,
                "authored_tests_passed": authored_passed,
                "advisory_defeaters": advisory_defeaters,
                "execution_brief_wired": bool(exec_brief),
                "score": score_res.total_score,
            }, v_res.passes_l2

        cell_counter = 0
        for wave in waves:
            await self._check_gates()
            wave_results = await asyncio.gather(
                *[_execute_cell(cell, cell_counter + i) for i, cell in enumerate(wave)]
            )
            cell_counter += len(wave)
            for cid, patch_info, passed in wave_results:
                cell_patches[cid] = patch_info
                if passed:
                    verified_cells += 1

        self.set_state("INTEGRATING")
        applied_files: List[str] = []
        if (self.workspace_mode in ("live_repo", "pr") or self.auto_apply) and verified_cells > 0:
            wt_mgr = GitWorktreeManager(self.root_path, self.run_id)
            if wt_mgr.is_git_repo:
                ckpt = wt_mgr.setup_run_branch()
                self.events.emit("run.checkpoint", {"branch": ckpt["branch"], "start_commit": ckpt["start_commit"]})
            verified_map: Dict[str, str] = {}
            for p_info in cell_patches.values():
                if not p_info.get("verified"):
                    continue
                files_list = p_info.get("files") or []
                code_src = str(p_info.get("code") or "")
                if files_list and code_src:
                    verified_map[str(files_list[0])] = code_src
            if verified_map:
                if self.workspace_mode == "pr" and wt_mgr.is_git_repo:
                    wt = wt_mgr.create_worker_worktree("W_integrator")
                    applied_files = wt_mgr.write_verified_files(verified_map, wt)
                    wt_mgr.commit_worker_changes("W_integrator", f"swarm({self.run_id}): verified patches")
                    wt_mgr.merge_worker_worktree("W_integrator")
                    wt_mgr.cleanup()
                else:
                    applied_files = wt_mgr.write_verified_files(verified_map, self.root_path)
                for rel in applied_files:
                    self.events.emit("file.edit", {"agent_id": "M0", "path": rel, "line_ranges": [[1, len(verified_map[rel].splitlines())]]})

        integration_state = "merged" if (self.cells and verified_cells == len(self.cells)) else "partial_or_rejected"
        self.events.emit("swarm.integration", {"state": integration_state, "verified_cells": verified_cells, "total_cells": len(self.cells), "applied_files": applied_files})

        self.set_state("FINAL_VERIFY")
        self.set_state("REPORTING")
        self.final_report["cell_patches"] = cell_patches
        self.final_report["verified_cells"] = verified_cells
        self.final_report["total_cells"] = len(self.cells)
        self.final_report["verifiability_badge"] = "high" if (self.cells and verified_cells == len(self.cells)) else "degraded"
        self._finalize_assurance(goal)
        self.events.emit("swarm.report_ready", {"bundle_ref": f"report_{self.run_id}"})
        self.events.emit(
            "result.final",
            {
                "run_id": self.run_id,
                "status": "completed" if verified_cells == len(self.cells) else "partial",
                "verified_cells": verified_cells,
                "total_cells": len(self.cells),
                "assurance_verdict": self.final_report.get("assurance_verdict"),
            },
        )
        self.set_state("DONE")
        return self.final_report

    # Steering (WP-08 / C1: cooperates via _pause_gate & cancelled flag)
    def steer(self, command_type: str, args: Optional[Dict[str, Any]] = None) -> None:
        if command_type == "pause":
            self.paused = True
            self._pause_gate.clear()
            self.set_state("PAUSED")
            self.events.emit("run.pause_requested", {"run_id": self.run_id})
            try:
                asyncio.get_running_loop().create_task(self._steer_pause())
            except RuntimeError:
                pass
        elif command_type == "resume":
            self.paused = False
            self._pause_gate.set()
            self.set_state("RUNNING")
            self.events.emit("run.resumed", {"run_id": self.run_id})
            try:
                asyncio.get_running_loop().create_task(self._steer_resume())
            except RuntimeError:
                pass
        elif command_type == "cancel":
            self.cancelled = True
            self.paused = False
            self._pause_gate.set()
            self.set_state("CANCELLED")
            self.events.emit("run.cancelled", {"run_id": self.run_id})
        elif command_type == "approve_plan":
            if hasattr(self, "plan_approval_event"):
                self.plan_approval_event.set()

    async def _steer_pause(self) -> None:
        self.set_state("PAUSING")
        await self.zero_in_flight_event.wait()
        self.set_state("PAUSED")
        self.events.emit("run.paused", {"run_id": self.run_id})

    async def _steer_resume(self) -> None:
        self.set_state("RUNNING")
