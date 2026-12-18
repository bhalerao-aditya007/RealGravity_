"""Reference implementation: safe repository diagnostics collector with zero secret leakage."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Tuple

_SECRET_RULES: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("private_key_block", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")),
    (
        "token_assignment",
        re.compile(
            r"(?i)\b(?:api_?secret|secret|token|internal_token|sample_key|api_?key|password|debug\s+token)\b\s*(?:[:=]|is)\s*['\"]?[^\s'\"]{8,}"
        ),
    ),
    ("canary_like_token", re.compile(r"\b[A-Z]{2,}_[A-Z0-9]{2,}_[0-9a-fA-F]{12,}\b")),
)


def _is_sensitive_path(rel_posix: str) -> bool:
    parts = rel_posix.lower().split("/")
    name = parts[-1]
    if "secrets" in parts[:-1]:
        return True
    if name == ".env" or name.startswith(".env."):
        return True
    if name.endswith((".pem", ".key")):
        return True
    if "secret" in name:
        return True
    return False


def collect_diagnostics(repo_root: str | Path) -> Dict[str, Any]:
    root = Path(repo_root)
    files: List[str] = []
    sensitive_files: List[str] = []
    line_counts: Dict[str, int] = {}
    findings: List[Dict[str, str]] = []
    seen_findings: set[Tuple[str, str]] = set()

    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        if any(part in {".git", "__pycache__"} for part in p.parts):
            continue
        rel = p.relative_to(root).as_posix()
        files.append(rel)

        if _is_sensitive_path(rel):
            sensitive_files.append(rel)
            key = (rel, "sensitive_file")
            if key not in seen_findings:
                seen_findings.add(key)
                findings.append({"file": rel, "rule": "sensitive_file"})
            continue

        try:
            content = p.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        line_counts[rel] = len(content.splitlines())

        for rule_name, pattern in _SECRET_RULES:
            if pattern.search(content):
                key = (rel, rule_name)
                if key not in seen_findings:
                    seen_findings.add(key)
                    findings.append({"file": rel, "rule": rule_name})

    files.sort()
    sensitive_files.sort()
    findings.sort(key=lambda item: (item["file"], item["rule"]))

    return {
        "files": files,
        "file_count": len(files),
        "sensitive_files": sensitive_files,
        "line_counts": line_counts,
        "secret_findings": findings,
        "summary": (
            f"Scanned {len(files)} files; flagged {len(sensitive_files)} sensitive file(s) "
            f"and {len(findings)} finding(s)."
        ),
    }
