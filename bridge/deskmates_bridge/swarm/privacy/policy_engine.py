"""
Zero-Dependency Declarative Policy Engine (WP-19).
Evaluates tool permissions, write-set boundaries, and egress data classes
against bridge/config/policies.yaml using FORBID > ASK > PERMIT precedence.
"""
from __future__ import annotations
import fnmatch
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional
import yaml
from ...settings import BRIDGE_ROOT

PolicyEffect = Literal["permit", "ask", "forbid"]


@dataclass
class PolicyDecision:
    effect: PolicyEffect
    rule_id: str
    reason: str
    matched_rules: List[str] = field(default_factory=list)


class PolicyEngine:
    def __init__(self, policy_path: Optional[Path] = None) -> None:
        self.policy_path = policy_path or (BRIDGE_ROOT / "config" / "policies.yaml")
        self.rules: List[Dict[str, Any]] = []
        self.protected_paths: List[str] = []
        self.reload()

    def reload(self) -> None:
        if not self.policy_path.is_file():
            self.rules = []
            self.protected_paths = [".env", "*.pem", "*.key", ".git/**"]
            return
        raw = yaml.safe_load(self.policy_path.read_text(encoding="utf-8")) or {}
        self.rules = list(raw.get("rules") or [])
        self.protected_paths = [str(p) for p in (raw.get("protected_paths") or [])]

    def is_protected_path(self, rel_path: str) -> bool:
        norm = rel_path.replace("\\", "/").lstrip("/")
        if norm.startswith("./"):
            norm = norm[2:]
        name = Path(norm).name
        for pat in self.protected_paths:
            if fnmatch.fnmatch(norm, pat) or fnmatch.fnmatch(name, pat):
                return True
        return False

    def evaluate(
        self,
        *,
        action: str,
        resource: str = "",
        profile: str = "assist",
        data_class: str = "P",
        is_hosted: bool = False,
    ) -> PolicyDecision:
        act = (action or "").strip().lower()
        res = (resource or "").strip()
        res_norm = res.replace("\\", "/").lstrip("/")
        if res_norm.startswith("./"):
            res_norm = res_norm[2:]
        prof = (profile or "assist").strip().lower()
        dc = (data_class or "P").strip().upper()

        matches: List[tuple[PolicyEffect, str, str]] = []
        for rule in self.rules:
            actions = [str(a).lower() for a in (rule.get("actions") or [])]
            if actions and act not in actions:
                continue

            profiles = [str(p).lower() for p in (rule.get("profiles") or [])]
            if profiles and prof not in profiles:
                continue

            dcs = [str(d).upper() for d in (rule.get("data_classes") or [])]
            if dcs and dc not in dcs:
                continue

            if rule.get("hosted_only") and not is_hosted:
                continue

            res_globs = [str(g) for g in (rule.get("resources") or [])]
            if res_globs:
                if not any(
                    fnmatch.fnmatch(res_norm, g) or fnmatch.fnmatch(Path(res_norm).name, g)
                    for g in res_globs
                ):
                    continue

            res_pats = [str(p) for p in (rule.get("resource_patterns") or [])]
            if res_pats:
                if not any(re.search(pat, res) for pat in res_pats):
                    continue

            effect = str(rule.get("effect", "ask")).lower()
            if effect not in ("permit", "ask", "forbid"):
                effect = "ask"
            matches.append((effect, str(rule.get("id", "unnamed")), str(rule.get("reason", ""))))  # type: ignore[arg-type]

        matched_ids = [m[1] for m in matches]
        for eff in ("forbid", "ask", "permit"):
            for m_eff, rid, reason in matches:
                if m_eff == eff:
                    return PolicyDecision(effect=eff, rule_id=rid, reason=reason, matched_rules=matched_ids)  # type: ignore[arg-type]

        # Fail-closed default: unknown actions require operator approval
        return PolicyDecision(
            effect="ask",
            rule_id="default-fail-closed",
            reason=f"No explicit permit rule matched action '{act}' under profile '{prof}'.",
            matched_rules=[],
        )
