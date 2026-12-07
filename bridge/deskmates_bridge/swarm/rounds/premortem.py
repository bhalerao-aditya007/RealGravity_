"""
Pre-Mortem Round (WP-14 / §9.2):
Blind independent prospective-hindsight failure stories -> clustering ->
risk scoring (severity * likelihood * detectability) -> FailureLedger persistence.
"""
from __future__ import annotations
import asyncio
import json
import re
from typing import Any, Callable, Dict, List, Optional
from ..events import SwarmEventStream
from ..ledger import FailureLedger
from .cluster_local import LocalClusterer, SwarmClusterGroup
from .personas import SwarmSeat
from .wave_dispatcher import WaveDispatcher

SEVERITY_SCORE = {"low": 0.25, "medium": 0.5, "high": 0.85, "critical": 1.0}


class PreMortemRound:
    def __init__(
        self,
        run_id: str,
        seats: List[SwarmSeat],
        events: SwarmEventStream,
        llm_caller: Callable[[dict], Any],
        wave_dispatcher: WaveDispatcher,
        clusterer: LocalClusterer,
        ledger: Optional[FailureLedger] = None,
    ):
        self.run_id = run_id
        self.seats = seats
        self.events = events
        self.llm_caller = llm_caller
        self.wave_dispatcher = wave_dispatcher
        self.clusterer = clusterer
        self.ledger = ledger

    async def execute(self, goal: str) -> List[SwarmClusterGroup]:
        self.events.emit(
            "swarm.premortem_started",
            {"run_id": self.run_id, "goal": goal, "agent_count": len(self.seats)},
        )

        async def call_agent(seat: SwarmSeat) -> Optional[dict]:
            if self.llm_caller is None:
                raise RuntimeError("PreMortemRound requires an active llm_caller (fail closed).")

            prompt = (
                f"It is 6 months later and '{goal}' has FAILED in production. "
                f"From your perspective as {seat.persona_name} ({seat.lens}), write the single most likely concrete failure story. "
                'Respond ONLY as JSON: {"reason": "...", "category": "architecture|security|ops|data|ux", '
                '"severity": "low|medium|high|critical", "likelihood": 0.0-1.0, "detectability": 0.0-1.0}'
            )
            req = {
                "alias": "lead",
                "model": seat.model,
                "agent_id": seat.seat_id,
                "role": seat.function_role,
                "messages": [
                    {"role": "system", "content": f"GOAL: {goal}\nROLE: {seat.persona_name} ({seat.lens}). Output compact valid JSON."},
                    {"role": "user", "content": prompt},
                ],
                "max_tokens": 700,
                "temperature": seat.temperature,
            }
            res = await self.llm_caller(req)
            if res is None:
                raise RuntimeError(f"llm_caller returned None for seat {seat.seat_id}")
            raw = res.content if hasattr(res, "content") else str(res.get("content", ""))

            reason = raw.strip()[:500]
            category = "architecture"
            severity = "medium"
            likelihood = 0.5
            detectability = 0.5
            try:
                m = re.search(r"\{.*\}", raw, re.DOTALL)
                if m:
                    parsed = json.loads(m.group(0))
                    reason = str(parsed.get("reason") or reason)
                    category = str(parsed.get("category") or category)
                    sev = str(parsed.get("severity") or severity).lower()
                    if sev in SEVERITY_SCORE:
                        severity = sev
                    likelihood = max(0.0, min(1.0, float(parsed.get("likelihood", likelihood))))
                    detectability = max(0.0, min(1.0, float(parsed.get("detectability", detectability))))
            except Exception:
                pass

            if self.ledger is not None:
                self.ledger.record_prediction(
                    run_id=self.run_id,
                    persona=seat.persona_id,
                    model=seat.model,
                    family=seat.family,
                    prediction=reason,
                    severity=severity,
                    likelihood=likelihood,
                    detectability=detectability,
                )

            self.events.emit(
                "swarm.premortem_reason",
                {
                    "run_id": self.run_id,
                    "agent_id": seat.seat_id,
                    "seat_id": seat.seat_id,
                    "reason": reason,
                    "category": category,
                    "severity": severity,
                },
            )
            risk_score = SEVERITY_SCORE.get(severity, 0.5) * likelihood * max(0.1, detectability)
            return {
                "seat_id": seat.seat_id,
                "proposal_id": f"pm_{seat.seat_id}",
                "title": f"{seat.persona_name} Risk ({category})",
                "approach": reason,
                "assumptions": [severity],
                "risk_score": risk_score,
                "severity": severity,
            }

        tasks = [lambda s=s: call_agent(s) for s in self.seats]
        results = await self.wave_dispatcher.dispatch_waves(tasks)

        valid_results: List[dict] = []
        for r in results:
            if isinstance(r, Exception):
                raise r
            if isinstance(r, dict) and r.get("approach"):
                valid_results.append(r)

        seat_families = {s.seat_id: s.family for s in self.seats}
        clusters = self.clusterer.cluster_proposals(valid_results, seat_families)

        # Rank clusters by aggregate risk_score * size
        def _cluster_rank(c: SwarmClusterGroup) -> float:
            members = [r for r in valid_results if r["proposal_id"] in c.member_ids]
            avg_risk = sum(m.get("risk_score", 0.25) for m in members) / max(len(members), 1)
            return avg_risk * (1.0 + 0.25 * len(c.member_ids))

        clusters.sort(key=_cluster_rank, reverse=True)
        top_clusters = clusters[:5]

        prop_by_id = {r["proposal_id"]: r for r in valid_results}
        self.events.emit(
            "swarm.premortem_clustered",
            {
                "run_id": self.run_id,
                "clusters": [
                    {
                        "id": idx + 1,
                        "cluster_id": c.id,
                        "reason": c.summary or c.name,
                        "count": len(c.member_ids),
                        "agent_ids": [prop_by_id[m]["seat_id"] for m in c.member_ids if m in prop_by_id],
                        "severity": prop_by_id[c.member_ids[0]].get("severity", "medium")
                        if c.member_ids and c.member_ids[0] in prop_by_id
                        else "medium",
                    }
                    for idx, c in enumerate(top_clusters)
                ],
            },
        )
        return top_clusters
