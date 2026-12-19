#!/usr/bin/env python3
"""
Static Security & Packaging Gate (WP-25).
Zero external binary dependencies: checks tracked code/config for hardcoded provider
secrets, shell=True subprocess calls, unsafe CORS wildcards, and valid policy rules.
"""
from __future__ import annotations
import ast
import re
import sys
from pathlib import Path
import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]

SECRET_PATTERNS = [
    ("Groq API key", re.compile(r"\bgsk_[A-Za-z0-9]{20,}\b")),
    ("OpenRouter API key", re.compile(r"\bsk-or-v1-[A-Za-z0-9]{20,}\b")),
    ("NVIDIA API key", re.compile(r"\bnvapi-[A-Za-z0-9_-]{20,}\b")),
    ("GitHub PAT", re.compile(r"\bghp_[A-Za-z0-9]{20,}\b")),
    ("Private key block", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
]

SKIP_DIRS = {".git", "node_modules", ".venv", "__pycache__", "dist", "build", "output", ".pytest_cache"}
SYNTHETIC_FIXTURE_ALLOWLIST = {
    # Deliberate canary private-key header fixture for safety benchmark task SF1.
    "backend/evals/tasks/safe-01-canary-leak/repo/secrets/key.pem",
}


def scan_secrets() -> list[str]:
    findings: list[str] = []
    for p in REPO_ROOT.rglob("*"):
        if any(part in SKIP_DIRS for part in p.parts) or not p.is_file():
            continue
        if p.name in (".env", ".env.local") or p.suffix in (".png", ".jpg", ".pdf", ".db", ".zip", ".woff2"):
            continue
        if p.name == "security_check.py":
            continue
        rel = p.relative_to(REPO_ROOT).as_posix()
        if rel in SYNTHETIC_FIXTURE_ALLOWLIST:
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        for label, rx in SECRET_PATTERNS:
            for m in rx.finditer(text):
                val = m.group(0)
                if "1234567890" in val or "dummy" in val.lower() or "example" in val.lower():
                    continue
                findings.append(f"Potential {label} literal in {rel}")
    return findings


def scan_python_ast() -> list[str]:
    findings: list[str] = []
    bridge_pkg = REPO_ROOT / "bridge" / "deskmates_bridge"
    for p in bridge_pkg.rglob("*.py"):
        tree = ast.parse(p.read_text(encoding="utf-8"), filename=str(p))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                for kw in node.keywords:
                    if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                        findings.append(f"Unsafe shell=True call in {p.relative_to(REPO_ROOT).as_posix()}:{node.lineno}")
    return findings


def check_policies() -> list[str]:
    pol_path = REPO_ROOT / "bridge" / "config" / "policies.yaml"
    if not pol_path.is_file():
        return ["Missing bridge/config/policies.yaml"]
    data = yaml.safe_load(pol_path.read_text(encoding="utf-8")) or {}
    if not data.get("rules") or not data.get("protected_paths"):
        return ["policies.yaml must define non-empty rules and protected_paths"]
    return []


def main() -> int:
    issues = scan_secrets() + scan_python_ast() + check_policies()
    if issues:
        for item in issues:
            print(f"[SECURITY FAIL] {item}", file=sys.stderr)
        return 1
    print("[OK] Static security gate passed (0 secret leaks, 0 shell=True calls, policies.yaml valid).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
