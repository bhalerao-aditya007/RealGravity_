"""
Pre-Mortem Failure Ledger & Brier-Score Reliability Calibration (WP-14 / §9.2, C15).
Tracks pre-mortem failure predictions against real outcomes and calibrates
per-persona / per-model reliability weights clamped to [0.5, 1.5].
"""
from __future__ import annotations
import uuid
from typing import Any, Dict, List, Optional
from .store.repo import SwarmRepository


class FailureLedger:
    def __init__(self, repo: SwarmRepository) -> None:
        self.repo = repo

    def record_prediction(
        self,
        run_id: str,
        persona: str,
        model: str,
        family: str,
        prediction: str,
        *,
        severity: str = "medium",
        likelihood: float = 0.5,
        detectability: float = 0.5,
        prediction_id: Optional[str] = None,
    ) -> str:
        pid = prediction_id or f"pred_{uuid.uuid4().hex[:10]}"
        self.repo.record_failure_prediction(
            prediction_id=pid,
            run_id=run_id,
            persona=persona,
            model=model,
            family=family,
            prediction=prediction,
            severity=severity,
            likelihood=max(0.0, min(1.0, float(likelihood))),
            detectability=max(0.0, min(1.0, float(detectability))),
        )
        return pid

    def resolve(self, prediction_id: str, outcome: str, evidence_link: Optional[str] = None) -> bool:
        if outcome not in ("materialized", "false_alarm"):
            raise ValueError("outcome must be 'materialized' or 'false_alarm'")
        return self.repo.resolve_failure_prediction(prediction_id, outcome, evidence_link)

    def brier_score(self, persona: Optional[str] = None, model: Optional[str] = None) -> Optional[float]:
        rows = self.repo.get_failure_predictions()
        resolved = [
            r for r in rows
            if r.get("outcome") in ("materialized", "false_alarm")
            and (persona is None or r.get("persona") == persona)
            and (model is None or r.get("model") == model)
        ]
        if not resolved:
            return None
        total = 0.0
        for r in resolved:
            p = float(r.get("likelihood", 0.5))
            y = 1.0 if r["outcome"] == "materialized" else 0.0
            total += (p - y) ** 2
        return total / len(resolved)

    def get_reliability_weight(self, persona: str, model: Optional[str] = None) -> float:
        """
        Convert Brier score (0=perfect, 1=worst) into reliability weight clamped to [0.5, 1.5].
        Neutral prior (1.0) when no resolved predictions exist yet.
        """
        brier = self.brier_score(persona=persona, model=model)
        if brier is None and model is not None:
            brier = self.brier_score(persona=persona, model=None)
        if brier is None:
            return 1.0
        # Map Brier in [0.0, 0.5] -> [1.5, 0.5]; Brier=0.25 -> 1.0
        weight = 1.5 - (brier / 0.5)
        return max(0.5, min(1.5, round(weight, 4)))

    def summary(self) -> Dict[str, Any]:
        rows = self.repo.get_failure_predictions()
        resolved = [r for r in rows if r.get("outcome") in ("materialized", "false_alarm")]
        materialized = sum(1 for r in resolved if r["outcome"] == "materialized")
        return {
            "total_predictions": len(rows),
            "resolved": len(resolved),
            "materialized": materialized,
            "false_alarms": len(resolved) - materialized,
            "overall_brier": self.brier_score(),
        }
