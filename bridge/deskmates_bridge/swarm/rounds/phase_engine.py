"""
Phase Engine: State machine, real async LLM phase workers (WP-11), and barrier orchestrator
for Frame -> PreMortem -> Diverge -> Cluster -> Critique -> Vote -> Synthesize.
"""
from __future__ import annotations
import asyncio
import hashlib
import json
import re
from typing import Any, Callable, Dict, List, Optional, Tuple
from ..bus import MessageBus
from ..events import SwarmEventStream
from ..ledger import FailureLedger
from ..store.repo import SwarmRepository
from .assign import CritiqueAssignmentSolver
from .cluster_local import LocalClusterer, SwarmClusterGroup
from .personas import SwarmSeat, compute_distinctness
from .tally import SwarmBallot, VoteTallyEngine


async def _gather_with_quorum(
    coros: List[Any],
    *,
    phase: str,
    min_fraction: float = 0.5,
) -> None:
    """Run seat coroutines tolerating isolated rate-limit/upstream errors when quorum is met."""
    if not coros:
        return
    results = await asyncio.gather(*coros, return_exceptions=True)
    errors = [r for r in results if isinstance(r, BaseException)]
    if not errors:
        return
    for e in errors:
        if isinstance(e, (KeyboardInterrupt, SystemExit, asyncio.CancelledError)):
            raise e
    succeeded = len(results) - len(errors)
    needed = max(1, int(len(results) * min_fraction + 0.9999))
    if succeeded < needed:
        raise errors[0]


def _extract_json_obj(raw: str) -> Optional[Dict[str, Any]]:
    try:
        m = re.search(r"\{.*\}", raw, re.DOTALL)
        if m:
            obj = json.loads(m.group(0))
            if isinstance(obj, dict):
                return obj
    except Exception:
        pass
    # Salvage partial string fields when model output truncates mid-JSON
    salvaged: Dict[str, Any] = {}
    for key in ("title", "approach", "objection", "severity", "counterexample", "evidence", "fix", "summary", "rationale"):
        km = re.search(rf'"{key}"\s*:\s*"((?:[^"\\]|\\.)*)(?:"|$)', raw, re.DOTALL)
        if km and km.group(1).strip():
            salvaged[key] = km.group(1).replace('\\"', '"').replace("\\n", " ").strip()
    return salvaged or None


class PhaseEngine:
    def __init__(
        self,
        run_id: str,
        seats: List[SwarmSeat],
        bus: MessageBus,
        repo: SwarmRepository,
        events: SwarmEventStream,
        cluster_tau: float = 0.55,
        k_max: int = 8,
        ledger: Optional[FailureLedger] = None,
    ) -> None:
        self.run_id = run_id
        self.seats = seats
        self.bus = bus
        self.repo = repo
        self.events = events
        self.clusterer = LocalClusterer(tau=cluster_tau, k_max=k_max)
        self.ledger = ledger or FailureLedger(repo)

        self.current_phase: str = "pending"
        self.frame_data: Dict[str, Any] = {}
        self.proposals: List[Dict[str, Any]] = []
        self.clusters: List[SwarmClusterGroup] = []
        self.critiques: List[Dict[str, Any]] = []
        self.ballots: List[SwarmBallot] = []
        self.synthesis_result: Dict[str, Any] = {}
        self.premortem_clusters: List[SwarmClusterGroup] = []
        self.selected_premortem_failures: List[str] = []

    def _shared_prefix(self) -> str:
        """Byte-stable shared prompt prefix for provider prefix caching (§9.9)."""
        goal = self.frame_data.get("goal", "")
        constraints = self.frame_data.get("constraints", [])
        rubric = self.frame_data.get("rubric", [])
        return (
            f"SHARED_CONTEXT_V1\n"
            f"GOAL: {goal}\n"
            f"CONSTRAINTS: {json.dumps(constraints, sort_keys=True)}\n"
            f"RUBRIC: {json.dumps(rubric, sort_keys=True)}\n"
        )

    def transition_phase(self, phase_name: str, planned_calls: int, planned_tokens: int, quorum: float = 1.0) -> None:
        self.current_phase = phase_name
        self.bus.set_phase(phase_name)
        self.repo.set_phase(self.run_id, phase_name, "active", planned_calls, planned_tokens, quorum)
        self.events.emit(
            "swarm.phase",
            {
                "run_id": self.run_id,
                "phase": phase_name,
                "round": 1,
                "note": f"Phase {phase_name} active",
                "state": "active",
                "calls_planned": planned_calls,
                "calls_done": 0,
                "quorum": quorum,
            },
        )

    def close_phase(self, phase_name: str) -> None:
        self.repo.update_phase_progress(self.run_id, phase_name, state="done")
        if phase_name == "synthesize":
            self.events.emit(
                "swarm.phase",
                {
                    "run_id": self.run_id,
                    "phase": "done",
                    "round": 1,
                    "note": "Deliberation complete",
                    "state": "done",
                },
            )

    # ---- 1. Frame ----
    def process_frame(
        self,
        goal: str,
        constraints: List[str],
        rubric: List[str],
        task_kind: str = "deliberative",
    ) -> Dict[str, Any]:
        self.transition_phase("frame", planned_calls=2, planned_tokens=3000, quorum=1.0)
        frame_text = f"Goal: {goal}\nConstraints: {constraints}\nRubric: {rubric}\nTask: {task_kind}"
        frame_hash = hashlib.sha256(frame_text.encode("utf-8")).hexdigest()

        self.frame_data = {
            "goal": goal,
            "constraints": list(constraints),
            "rubric": list(rubric),
            "task_kind": task_kind,
            "frame_hash": frame_hash,
            "approved": True,
        }
        self.events.emit("swarm.frame", {"frame_id": frame_hash[:12], "summary": goal, "approved": True})
        self.close_phase("frame")
        return self.frame_data

    # ---- 1.5. Pre-Mortem ----
    async def run_premortem(
        self,
        goal: str,
        llm_caller: Callable[[dict], Any],
        capacity_map: Any,
        wait_for_user: bool = False,
        timeout_s: float = 300.0,
    ) -> None:
        from .premortem import PreMortemRound
        from .wave_dispatcher import WaveDispatcher

        self.transition_phase("premortem", planned_calls=len(self.seats), planned_tokens=len(self.seats) * 1000, quorum=1.0)

        wd = WaveDispatcher(capacity_map=capacity_map)
        pm_round = PreMortemRound(
            run_id=self.run_id,
            seats=self.seats,
            events=self.events,
            llm_caller=llm_caller,
            wave_dispatcher=wd,
            clusterer=self.clusterer,
            ledger=self.ledger,
        )

        self.premortem_clusters = await pm_round.execute(goal)

        self.premortem_selection_event = asyncio.Event()
        self.selected_premortem_failures = []

        if wait_for_user:
            try:
                await asyncio.wait_for(self.premortem_selection_event.wait(), timeout=timeout_s)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                pass

        if not self.selected_premortem_failures and self.premortem_clusters:
            self.selected_premortem_failures = [c.name for c in self.premortem_clusters[:3]]
            self.events.emit(
                "swarm.premortem_selected",
                {
                    "run_id": self.run_id,
                    "selected_ids": [i + 1 for i in range(len(self.selected_premortem_failures))],
                    "constraints": [f"Avoid failure: {f}" for f in self.selected_premortem_failures],
                },
            )

        if self.selected_premortem_failures:
            constraints_list = self.frame_data.setdefault("constraints", [])
            for failure in self.selected_premortem_failures:
                constraints_list.append(f"Avoid failure: {failure}")

        self.close_phase("premortem")

    # ---- 2. Diverge ----
    def start_diverge(self) -> None:
        self.transition_phase("diverge", planned_calls=len(self.seats), planned_tokens=len(self.seats) * 2000, quorum=0.85)

    def record_proposal(
        self,
        seat_id: str,
        title: str,
        approach: str,
        assumptions: List[str],
        risks: List[str],
        confidence: float,
    ) -> Dict[str, Any]:
        proposal_id = f"prop_{seat_id}_{len(self.proposals) + 1}"
        p = {
            "proposal_id": proposal_id,
            "run_id": self.run_id,
            "seat_id": seat_id,
            "title": title,
            "approach": approach,
            "assumptions": assumptions,
            "risks": risks,
            "confidence": confidence,
        }
        self.proposals.append(p)
        self.repo.record_proposal(proposal_id, self.run_id, seat_id, title, approach, assumptions, risks, confidence)
        self.events.emit(
            "swarm.proposal",
            {
                "agent_id": seat_id,
                "idea_id": proposal_id,
                "text": title if not approach else f"{title}: {approach}",
                "tags": [title[:24]],
                "proposal_id": proposal_id,
                "seat_id": seat_id,
                "title": title,
                "is_outlier": False,
            },
        )
        return p

    async def execute_diverge_llm(
        self,
        llm_caller: Callable[..., Any],
        pause_gate: Optional[asyncio.Event] = None,
    ) -> None:
        """Blind, independent proposal generation per seat via Gateway/LLM (H1 fix)."""
        if llm_caller is None:
            raise RuntimeError("execute_diverge_llm requires an active llm_caller (fail closed).")
        self.start_diverge()
        shared_prefix = self._shared_prefix()

        async def _run_seat(seat: SwarmSeat) -> None:
            if pause_gate is not None:
                await pause_gate.wait()
            req = {
                "alias": "lead",
                "model": seat.model,
                "agent_id": seat.seat_id,
                "role": seat.function_role,
                "messages": [
                    {
                        "role": "system",
                        "content": (
                            f"{shared_prefix}\n"
                            f"PERSONA: {seat.persona_name} | LENS: {seat.lens}\n"
                            'Propose an independent engineering/decision option. Respond ONLY as JSON: '
                            '{"title": "...", "approach": "...", "assumptions": ["..."], "risks": ["..."], "confidence": 0.0-1.0}'
                        ),
                    },
                    {"role": "user", "content": f"Generate your blind independent proposal for: {self.frame_data.get('goal', '')}"},
                ],
                "max_tokens": 700,
                "temperature": seat.temperature,
            }
            res = await llm_caller(req, agent_id=seat.seat_id, role=seat.function_role)
            if res is None:
                raise RuntimeError(f"llm_caller returned None during diverge for {seat.seat_id}")
            raw = res.content if hasattr(res, "content") else str(res.get("content", ""))
            parsed = _extract_json_obj(raw) or {}
            title = str(parsed.get("title") or f"{seat.persona_name} Proposal").strip()[:120]
            approach = str(parsed.get("approach") or raw.strip()[:600])
            assumptions = [str(a) for a in (parsed.get("assumptions") or [seat.lens])[:5]]
            risks = [str(r) for r in (parsed.get("risks") or [])[:5]]
            conf = max(0.05, min(1.0, float(parsed.get("confidence", 0.7))))
            self.record_proposal(seat.seat_id, title, approach, assumptions, risks, conf)

        await _gather_with_quorum([_run_seat(s) for s in self.seats], phase="diverge", min_fraction=0.5)
        self.finalize_diverge()

    def finalize_diverge(self) -> Tuple[bool, float]:
        """Checks quorum and distinctness."""
        quorum_met = (len(self.proposals) / max(len(self.seats), 1)) >= 0.85
        if not quorum_met:
            missing = len(self.seats) - len(self.proposals)
            self.events.emit("swarm.quorum_miss", {"phase": "diverge", "missing": missing})

        mean_sim, is_collapsed = compute_distinctness(self.proposals)
        if is_collapsed:
            self.events.emit("swarm.persona_collapse", {"index": mean_sim})

        self.close_phase("diverge")
        return quorum_met, mean_sim

    # ---- 3. Cluster ----
    def execute_clustering(self) -> List[SwarmClusterGroup]:
        steward_calls = max(1, len(self.seats) // 10)
        self.transition_phase("cluster", planned_calls=steward_calls, planned_tokens=steward_calls * 5500, quorum=1.0)

        seat_families = {s.seat_id: s.family for s in self.seats}
        self.clusters = self.clusterer.cluster_proposals(self.proposals, seat_families)

        for c in self.clusters:
            self.repo.record_cluster(
                c.id, self.run_id, c.name, c.summary, c.member_ids,
                c.family_coverage, c.seat_share, c.is_outlier_tray,
            )
            self.events.emit(
                "swarm.cluster",
                {
                    "cluster_id": c.id,
                    "label": c.name,
                    "idea_ids": c.member_ids,
                    "name": c.name,
                    "member_ids": c.member_ids,
                    "family_coverage": c.family_coverage,
                    "is_outlier": c.is_outlier_tray,
                },
            )

        self.close_phase("cluster")
        return self.clusters

    # ---- 4. Critique ----
    def start_critique(self) -> Dict[str, List[SwarmSeat]]:
        self.transition_phase("critique", planned_calls=len(self.seats), planned_tokens=len(self.seats) * 3000, quorum=0.80)
        seat_to_prop = {p["seat_id"]: p["proposal_id"] for p in self.proposals}
        prop_to_cluster = {}
        for c in self.clusters:
            for pid in c.member_ids:
                prop_to_cluster[pid] = c.id

        return CritiqueAssignmentSolver.solve(self.seats, self.clusters, prop_to_cluster, seat_to_prop)

    def record_critique(
        self,
        seat_id: str,
        cluster_id: str,
        objection: str,
        severity: str,
        counterexample: Optional[str] = None,
        evidence: Optional[str] = None,
        fix_suggestion: Optional[str] = None,
    ) -> Dict[str, Any]:
        weight = 1.0 if (counterexample or evidence) else 0.2
        critique_id = f"crit_{seat_id}_{len(self.critiques) + 1}"
        crit = {
            "critique_id": critique_id,
            "run_id": self.run_id,
            "seat_id": seat_id,
            "cluster_id": cluster_id,
            "objection": objection,
            "severity": severity,
            "counterexample": counterexample,
            "evidence": evidence,
            "fix": fix_suggestion,
            "weight": weight,
        }
        self.critiques.append(crit)
        self.repo.record_critique(
            critique_id, self.run_id, seat_id, cluster_id, objection, severity,
            counterexample, evidence, fix_suggestion, weight,
        )
        self.events.emit(
            "swarm.critique",
            {
                "agent_id": seat_id,
                "idea_id": cluster_id,
                "stance": "challenge" if severity in ("high", "blocker", "medium") else "support",
                "text": objection,
                "critique_id": critique_id,
                "cluster_id": cluster_id,
                "severity": severity,
                "seat_id": seat_id,
                "weight": weight,
            },
        )
        return crit

    async def execute_critique_llm(
        self,
        llm_caller: Callable[..., Any],
        pause_gate: Optional[asyncio.Event] = None,
    ) -> None:
        if llm_caller is None:
            raise RuntimeError("execute_critique_llm requires an active llm_caller (fail closed).")
        assignments = self.start_critique()
        shared_prefix = self._shared_prefix()
        cluster_by_id = {c.id: c for c in self.clusters}

        async def _run_critique(cluster_id: str, seat: SwarmSeat) -> None:
            if pause_gate is not None:
                await pause_gate.wait()
            c = cluster_by_id[cluster_id]
            req = {
                "alias": "lead",
                "model": seat.model,
                "agent_id": seat.seat_id,
                "role": "critic",
                "messages": [
                    {
                        "role": "system",
                        "content": (
                            f"{shared_prefix}\n"
                            f"PERSONA: {seat.persona_name} | LENS: {seat.lens}\n"
                            'Critique the candidate cluster adversarially with concrete evidence or counterexample. '
                            'Respond ONLY as JSON: {"objection": "...", "severity": "low|medium|high|blocker", '
                            '"counterexample": "...", "evidence": "...", "fix": "..."}'
                        ),
                    },
                    {
                        "role": "user",
                        "content": f"Cluster {c.id} ({c.name}): {c.summary[:1600]}",
                    },
                ],
                "max_tokens": 600,
                "temperature": seat.temperature,
            }
            res = await llm_caller(req, agent_id=seat.seat_id, role="critic")
            if res is None:
                raise RuntimeError(f"llm_caller returned None during critique for {seat.seat_id}")
            raw = res.content if hasattr(res, "content") else str(res.get("content", ""))
            parsed = _extract_json_obj(raw)
            if not parsed or not str(parsed.get("objection") or "").strip():
                # Do not stuff raw code/truncated fallback text into unresolved critiques.
                obj_text = raw.strip()
                if obj_text.startswith("```") or len(obj_text) < 12:
                    return
                sev = "low"
                obj_clean = obj_text[:300]
                parsed = {}
            else:
                sev = str(parsed.get("severity", "medium")).lower()
                if sev not in ("low", "medium", "high", "blocker"):
                    sev = "medium"
                obj_clean = str(parsed.get("objection")).strip()[:600]
                # Guard against a critic accidentally pasting a fenced code file as an objection.
                if obj_clean.startswith("```"):
                    sev = "low"
            self.record_critique(
                seat_id=seat.seat_id,
                cluster_id=cluster_id,
                objection=obj_clean,
                severity=sev,
                counterexample=parsed.get("counterexample"),
                evidence=parsed.get("evidence"),
                fix_suggestion=parsed.get("fix"),
            )

        coros = [
            _run_critique(c_id, s)
            for c_id, assigned_seats in assignments.items()
            for s in assigned_seats
        ]
        await _gather_with_quorum(coros, phase="critique", min_fraction=0.5)
        self.finalize_critique()

    def finalize_critique(self) -> None:
        self.close_phase("critique")

    # ---- 5. Vote ----
    def start_vote(self) -> VoteTallyEngine:
        self.transition_phase("vote", planned_calls=len(self.seats), planned_tokens=len(self.seats) * 2100, quorum=0.80)
        c_ids = [c.id for c in self.clusters]
        self.tally_engine = VoteTallyEngine(c_ids, len(self.seats))
        return self.tally_engine

    def record_ballot(
        self,
        seat_id: str,
        ranking: List[str],
        confidence: float,
        veto_cluster: Optional[str] = None,
        veto_objection: Optional[str] = None,
        reliability_weight: Optional[float] = None,
        model_family: Optional[str] = None,
    ) -> bool:
        seat_obj = next((s for s in self.seats if s.seat_id == seat_id), None)
        if reliability_weight is None:
            reliability_weight = (
                self.ledger.get_reliability_weight(seat_obj.persona_id, seat_obj.model)
                if seat_obj
                else 1.0
            )
        if model_family is None and seat_obj is not None:
            model_family = seat_obj.family

        ballot = SwarmBallot(
            seat_id=seat_id,
            ranking=ranking,
            confidence=confidence,
            veto_cluster=veto_cluster,
            veto_objection=veto_objection,
            reliability_weight=reliability_weight,
            model_family=model_family,
        )
        self.ballots.append(ballot)
        self.tally_engine.add_ballot(ballot)
        self.repo.record_vote(f"v_{seat_id}", self.run_id, seat_id, ranking, confidence, veto_cluster, veto_objection)
        top_idea = ranking[0] if ranking else "cluster_1"
        score = max(1, min(5, int(round(confidence * 5))))
        self.events.emit(
            "swarm.vote",
            {
                "agent_id": seat_id,
                "idea_id": top_idea,
                "score": score,
                "vote_id": f"v_{seat_id}",
                "seat_id": seat_id,
                "ranking": ranking,
                "veto": veto_cluster,
            },
        )
        can_decide_early, _, _ = self.tally_engine.can_decide_early()
        return can_decide_early

    async def execute_vote_llm(
        self,
        llm_caller: Callable[..., Any],
        pause_gate: Optional[asyncio.Event] = None,
    ) -> Any:
        if llm_caller is None:
            raise RuntimeError("execute_vote_llm requires an active llm_caller (fail closed).")
        self.start_vote()
        shared_prefix = self._shared_prefix()
        c_ids = [c.id for c in self.clusters]
        clusters_summary = [
            {"id": c.id, "name": c.name, "summary": c.summary[:200]} for c in self.clusters
        ]
        critiques_summary = [
            {"id": cr["critique_id"], "cluster": cr["cluster_id"], "severity": cr["severity"], "objection": cr["objection"][:150]}
            for cr in self.critiques
        ]

        async def _run_vote(seat: SwarmSeat) -> None:
            if pause_gate is not None:
                await pause_gate.wait()
            req = {
                "alias": "fast",
                "model": seat.model,
                "agent_id": seat.seat_id,
                "role": "judge",
                "messages": [
                    {
                        "role": "system",
                        "content": (
                            f"{shared_prefix}\n"
                            f"PERSONA: {seat.persona_name} | LENS: {seat.lens}\n"
                            'Rank top clusters by rubric & critiques. Respond ONLY as JSON: '
                            '{"ranking": ["cluster_..."], "confidence": 0.0-1.0, "veto_cluster": null|"cluster_...", "veto_objection": null|"crit_..."}'
                        ),
                    },
                    {
                        "role": "user",
                        "content": f"Clusters: {json.dumps(clusters_summary)}\nCritiques: {json.dumps(critiques_summary)}",
                    },
                ],
                "max_tokens": 600,
                "temperature": 0.2,
            }
            res = await llm_caller(req, agent_id=seat.seat_id, role="judge")
            if res is None:
                raise RuntimeError(f"llm_caller returned None during vote for {seat.seat_id}")
            raw = res.content if hasattr(res, "content") else str(res.get("content", ""))
            parsed = _extract_json_obj(raw) or {}
            ranking = [r for r in (parsed.get("ranking") or []) if r in c_ids]
            if not ranking:
                ranking = list(c_ids[: min(3, len(c_ids))])
            conf = max(0.05, min(1.0, float(parsed.get("confidence", 0.75))))
            veto_c = parsed.get("veto_cluster")
            veto_o = parsed.get("veto_objection")
            self.record_ballot(
                seat_id=seat.seat_id,
                ranking=ranking,
                confidence=conf,
                veto_cluster=veto_c if veto_c in c_ids else None,
                veto_objection=str(veto_o) if veto_o else None,
            )

        await _gather_with_quorum([_run_vote(s) for s in self.seats], phase="vote", min_fraction=0.5)
        return self.finalize_vote()

    def finalize_vote(self) -> Any:
        active_high = {c["critique_id"] for c in self.critiques if c.get("severity") in ("high", "blocker")}
        tally = self.tally_engine.finalize(active_high)
        scores_list = [
            {"idea_id": cid, "score": float(sc), "votes": len(self.ballots)}
            for cid, sc in tally.cluster_scores.items()
        ]
        total_pts = sum(tally.cluster_scores.values()) or 1.0
        top_pts = max(tally.cluster_scores.values()) if tally.cluster_scores else 0.0
        agreement_pct = round((top_pts / total_pts) * 100.0, 1)
        self.events.emit(
            "swarm.tally",
            {
                "scores": scores_list,
                "agreement": agreement_pct,
                "cluster_scores": tally.cluster_scores,
                "winning_cluster": tally.winning_cluster_id,
                "margin": tally.margin,
                "decided_early": tally.decided_early,
                "veto_audit": tally.veto_audit,
            },
        )
        self.close_phase("vote")
        return tally

    # ---- 6. Synthesize ----
    def synthesize(
        self,
        winning_cluster_id: str,
        resolved_objection_ids: Optional[set[str]] = None,
        llm_summary: Optional[str] = None,
    ) -> Dict[str, Any]:
        self.transition_phase("synthesize", planned_calls=4, planned_tokens=4 * 7200, quorum=1.0)
        winning_cluster = next(
            (c for c in self.clusters if c.id == winning_cluster_id),
            self.clusters[0] if self.clusters else None,
        )

        high_objections = [c for c in self.critiques if c.get("severity") in ("high", "blocker")]
        resolved_ids = resolved_objection_ids or set()
        coverage_table = {}
        unresolved_high = []
        for obj in high_objections:
            cid = obj["critique_id"]
            if cid in resolved_ids:
                coverage_table[cid] = {
                    "objection": obj["objection"],
                    "status": "addressed",
                    "resolution": obj.get("fix") or "Addressed in synthesis",
                }
            else:
                coverage_table[cid] = {
                    "objection": obj["objection"],
                    "status": "unresolved",
                    "resolution": obj.get("fix") or "Pending mitigation",
                }
                unresolved_high.append(obj["objection"])

        outlier_cluster = next((c for c in self.clusters if c.is_outlier_tray), None)
        dissent_record = {
            "top_outlier": outlier_cluster.name if outlier_cluster else None,
            # Keep medium critiques separate from blocking unresolved_high defects.
            "unresolved_objections": list(unresolved_high),
            "residual_advisories": [c["objection"] for c in self.critiques if c.get("severity") == "medium"][:3],
        }

        summary_text = llm_summary or (
            winning_cluster.summary if winning_cluster else "Synthesized approach consensus."
        )
        self.synthesis_result = {
            "winning_cluster_id": winning_cluster_id,
            "approach_title": winning_cluster.name if winning_cluster else "Final Synthesized Approach",
            "synthesis_summary": summary_text,
            "coverage_checklist": coverage_table,
            "dissent_record": dissent_record,
            "unresolved_high_count": len(unresolved_high),
            "supervisor_signoff": len(unresolved_high) == 0,
        }

        synth_text = f"## {self.synthesis_result['approach_title']}\n{summary_text}"
        source_ids = winning_cluster.member_ids if winning_cluster else [winning_cluster_id]
        self.events.emit(
            "swarm.synthesis",
            {
                "text": synth_text,
                "source_idea_ids": source_ids,
                "state": "signed_off" if len(unresolved_high) == 0 else "defeaters_open",
                "coverage": len(coverage_table),
            },
        )
        self.close_phase("synthesize")
        return self.synthesis_result
