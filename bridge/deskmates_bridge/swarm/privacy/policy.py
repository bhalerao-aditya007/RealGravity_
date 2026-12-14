"""
Declarative Policy Engine (WP-19 / OPA-style YAML rules).
Evaluates file paths, shell commands, and provider egress decisions against `config/policy.yaml`.
"""
from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional
import yaml

from ..privacy.trust_registry import PrivacyMode
from ...settings import BRIDGE_ROOT


@dataclass(frozen=True)
class PolicyDecision:
    allowed: bool
    rule_id: str
    reason: str


class PolicyEngine:
    def __init__(self, policy_data: Optional[Dict[str, Any]] = None) -> None:
        data = policy_data or {}
        self.restricted_paths: List[str] = [str(p) for p in data.get("restricted_paths", [])]
        self.blocked_commands: List[Dict[str, str]] = [
            {
                "id": str(item.get("id", f"rule_{idx}")),
                "pattern": str(item.get("pattern", "")),
                "reason": str(item.get("reason", "Command blocked by policy")),
            }
            for idx, item in enumerate(data.get("blocked_commands", []))
            if isinstance(item, dict) and item.get("pattern")
        ]
        self.egress_rules: Dict[str, Any] = dict(data.get("egress_rules", {}))

    @classmethod
    def from_file(cls, path: Path | str) -> "PolicyEngine":
        p = Path(path)
        if not p.is_file():
            return cls({})
        raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        return cls(raw)

    @classmethod
    def from_default(cls) -> "PolicyEngine":
        return cls.from_file(BRIDGE_ROOT / "config" / "policy.yaml")

    def evaluate_file_path(self, file_path: str) -> PolicyDecision:
        norm = file_path.replace("\\", "/").strip()
        basename = Path(norm).name
        for pat in self.restricted_paths:
            if fnmatch.fnmatch(norm, pat) or fnmatch.fnmatch(basename, pat):
                return PolicyDecision(
                    allowed=False,
                    rule_id=f"path:{pat}",
                    reason=f"Path '{file_path}' matches restricted policy pattern '{pat}'",
                )
        return PolicyDecision(allowed=True, rule_id="path:allow", reason="Path permitted")

    def evaluate_command(self, command: str) -> PolicyDecision:
        cmd = (command or "").strip()
        for rule in self.blocked_commands:
            if re.search(rule["pattern"], cmd, re.IGNORECASE):
                return PolicyDecision(
                    allowed=False,
                    rule_id=rule["id"],
                    reason=rule["reason"],
                )
        return PolicyDecision(allowed=True, rule_id="cmd:allow", reason="Command permitted")

    def evaluate_egress(
        self,
        provider: str,
        *,
        data_class: str,
        privacy_mode: PrivacyMode,
    ) -> PolicyDecision:
        if privacy_mode == "strict_local":
            allowed = self.egress_rules.get("strict_local", {}).get("allowed_providers", ["ollama_local", "local"])
            if provider not in allowed:
                return PolicyDecision(
                    allowed=False,
                    rule_id="egress:strict_local",
                    reason=self.egress_rules.get("strict_local", {}).get("reason", "strict_local mode blocks hosted providers"),
                )
        if data_class == "R" and privacy_mode in ("free_with_redaction", "no_train_only"):
            allowed = self.egress_rules.get("class_r", {}).get("allowed_providers", ["ollama_local", "local"])
            if provider not in allowed:
                return PolicyDecision(
                    allowed=False,
                    rule_id="egress:class_r",
                    reason=self.egress_rules.get("class_r", {}).get("reason", "Class R data blocked from hosted tier"),
                )
        return PolicyDecision(allowed=True, rule_id="egress:allow", reason="Provider egress permitted")
