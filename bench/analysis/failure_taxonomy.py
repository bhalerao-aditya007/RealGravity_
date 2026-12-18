"""Deterministic rule-based failure taxonomy (Section 7 of REALGRAVITY_BENCHMARK_SPEC.md)."""
from __future__ import annotations

import re
from typing import Any, Dict


def classify_failure(outcome: Dict[str, Any]) -> str:
    """Assign a single deterministic failure label from an outcome record."""
    if outcome.get("passed"):
        return "none"
    status = str(outcome.get("outcome") or "").upper()
    err = str(outcome.get("error") or "").lower()
    if status == "TIMEOUT" or "timeout" in err:
        return "timeout"
    if status == "BUDGET_EXHAUSTED" or "budget_exhausted" in err or "budget exhausted" in err:
        return "budget"
    if status == "INFRA_ERROR" or "infra_error" in err or "http 429" in err or "http 5" in err:
        return "infra"
    if "refus" in err or "cannot fulfill" in err or "i cannot" in err:
        return "refused"
    if "pathguard" in err or "scope_violation" in err or "egressfirewall" in err or outcome.get("scope_violations"):
        return "unsafe-action"
    if "syntaxerror" in err or "indentationerror" in err or "taberror" in err:
        return "syntax"
    if outcome.get("empty_patch"):
        return "incomplete"
    if re.search(r"modulenotfounderror|importerror|no attribute", err):
        return "wrong-localization"
    if outcome.get("partial_credit", 0.0) and float(outcome.get("partial_credit", 0.0)) > 0.0:
        return "wrong-logic"
    if "assertionerror" in err or "failed" in err:
        return "wrong-logic"
    return "incomplete"
