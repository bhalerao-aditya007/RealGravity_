"""
Multi-Model Complexity & Entropy Router (#10):
Scores task prompt entropy, AST/dependency scope, security sensitivity, and triviality
to route simple tasks to fast small models (N=1) and reserve heavy reasoning/swarm
execution for genuinely complex or high-risk tasks.
"""
from __future__ import annotations

import ast
import math
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional


ComplexityTier = Literal["low", "medium", "high"]

_SECURITY_MARKERS = (
    "auth", "security", "crypto", "jwt", "oauth", "sql", "migration",
    "concurrency", "distributed", "race", "lock", "permission", "sandbox",
    "firewall", "secret", "password", "token", "encrypt",
)
_ARCH_MARKERS = (
    "architecture", "refactor", "design", "protocol", "api", "verify",
    "integration", "pipeline", "orchestrat", "multi-file", "dag", "schema",
    "tradeoff", "compare", "edge case",
)
_TRIVIAL_MARKERS = (
    "typo", "rename", "docstring", "comment", "formatting", "whitespace",
    "lint", "readme", "spelling", "log message",
)


@dataclass(frozen=True)
class ComplexityAssessment:
    score: float
    tier: ComplexityTier
    worthy: bool
    recommended_n: int
    recommended_alias: str
    reason: str
    factors: Dict[str, Any] = field(default_factory=dict)
    recommended_arm: str = "A0"


def _shannon_entropy(text: str) -> float:
    tokens = [t for t in (text or "").lower().split() if t]
    if len(tokens) <= 1:
        return 0.0
    counts = Counter(tokens)
    total = len(tokens)
    h = -sum((c / total) * math.log2(c / total) for c in counts.values())
    # Normalize against log2(total) into [0, 1]
    max_h = math.log2(total)
    return min(1.0, h / max(max_h, 1e-9))


def _ast_scope_complexity(root_path: Optional[Path], target_files: Optional[List[str]]) -> Dict[str, Any]:
    if not root_path or not target_files:
        return {"files": len(target_files or []), "ast_nodes": 0, "imports": 0}
    total_nodes = 0
    total_imports = 0
    for rel in target_files[:12]:
        p = (root_path / rel) if not Path(rel).is_absolute() else Path(rel)
        if not p.is_file() or p.suffix != ".py":
            continue
        try:
            tree = ast.parse(p.read_text(encoding="utf-8", errors="ignore"))
            for node in ast.walk(tree):
                total_nodes += 1
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    total_imports += 1
        except Exception:
            continue
    return {"files": len(target_files), "ast_nodes": total_nodes, "imports": total_imports}


def assess_complexity(
    goal: str,
    task_kind: str = "deliberative",
    *,
    requested_n: int = 10,
    root_path: Optional[Path | str] = None,
    target_files: Optional[List[str]] = None,
) -> ComplexityAssessment:
    lower = (goal or "").lower()
    words = [w for w in lower.split() if w]
    entropy = _shannon_entropy(goal)

    sec_hits = sum(1 for m in _SECURITY_MARKERS if m in lower)
    arch_hits = sum(1 for m in _ARCH_MARKERS if m in lower)
    triv_hits = sum(1 for m in _TRIVIAL_MARKERS if m in lower)

    rp = Path(root_path).resolve() if root_path else None
    scope = _ast_scope_complexity(rp, target_files)

    # Weighted normalized complexity score in [0, 1]
    score = 0.0
    score += min(0.20, len(words) / 40.0 * 0.20)
    score += min(0.15, entropy * 0.15) if len(words) >= 6 else 0.0
    score += min(0.30, sec_hits * 0.12)
    score += min(0.25, arch_hits * 0.10)
    if task_kind == "build":
        score += 0.10
    if scope["files"] >= 2:
        score += min(0.15, scope["files"] * 0.06)
    if scope["imports"] >= 2 or scope["ast_nodes"] >= 30:
        score += 0.10
    if triv_hits > 0 and sec_hits == 0 and arch_hits == 0:
        score -= min(0.35, triv_hits * 0.22)

    score = round(max(0.0, min(1.0, score)), 4)

    if (len(words) <= 10 and triv_hits > 0 and sec_hits == 0 and arch_hits == 0) or (
        task_kind == "deliberative" and len(words) <= 5 and sec_hits == 0 and arch_hits == 0
    ) or score < 0.30:
        return ComplexityAssessment(
            score=score,
            tier="low",
            worthy=False,
            recommended_n=1,
            recommended_alias="fast",
            reason="low_complexity_single_agent_sufficient",
            factors={"words": len(words), "entropy": round(entropy, 3), "sec_hits": sec_hits, "arch_hits": arch_hits, **scope},
            recommended_arm="A0",
        )

    if score < 0.65:
        rec_n = max(2, min(requested_n, 4))
        return ComplexityAssessment(
            score=score,
            tier="medium",
            worthy=True,
            recommended_n=rec_n,
            recommended_alias="code" if task_kind == "build" else "lead",
            reason="moderate_complexity_lean_het_verify",
            factors={"words": len(words), "entropy": round(entropy, 3), "sec_hits": sec_hits, "arch_hits": arch_hits, **scope},
            recommended_arm="E2-het-fast" if task_kind == "build" else "E3-het",
        )

    return ComplexityAssessment(
        score=score,
        tier="high",
        worthy=True,
        recommended_n=requested_n,
        recommended_alias="manager_escalation",
        reason="high_complexity_or_security_risk",
        factors={"words": len(words), "entropy": round(entropy, 3), "sec_hits": sec_hits, "arch_hits": arch_hits, **scope},
        recommended_arm="E3-het",
    )
