#!/usr/bin/env python3
"""
CI Claims & Honesty Gate (WP-02 / WP-03):
1. Ensures every `[CLAIM:CLM-XX]` tag in README.md exists in CLAIMS.md.
2. Blocks banned unverified superlatives and stale unverified claims across active docs.
3. Blocks canned simulation strings from appearing in LIVE frontend/backend execution paths.
"""
from __future__ import annotations
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

BANNED_DOC_PHRASES = [
    r"world['’]s first",
    r"60,000\s*[x×]",
    r"96\.5%\s*savings",
    r"4\.7\s*[x×]\s*disk",
    r"47\.6%\s*latency",
    r"24\s+frontier\s+models",
    r"Zero\s+data\s+retention",
    r"Personal\s+Antigravity",
    r"D:\\\\GravityDesk",
    r"D:\\GravityDesk",
]

ACTIVE_DOCS = [
    REPO_ROOT / "README.md",
    REPO_ROOT / "PROJECT_DETAILED_DESCRIPTION.md",
    REPO_ROOT / "backend" / "README.md",
    REPO_ROOT / "backend" / "ARCHITECTURE_AND_TECHNICAL_WHITEPAPER.md",
    REPO_ROOT / "backend" / "PERSONAL_ANTIGRAVITY_BUILD_SPEC.md",
]

LIVE_CODE_PATHS = [
    REPO_ROOT / "frontend" / "src" / "sim" / "managerAgent.ts",
    REPO_ROOT / "frontend" / "src" / "services" / "projectBundle.ts",
    REPO_ROOT / "frontend" / "src" / "ui" / "ReportView.tsx",
]

BANNED_LIVE_STRINGS = [
    "CRYPTracker",
    "CoinGecko",
    "Portfolio & PnL Tracker",
]


def main() -> int:
    errors: list[str] = []

    claims_file = REPO_ROOT / "CLAIMS.md"
    if not claims_file.is_file():
        errors.append("Missing CLAIMS.md at repository root.")
        claims_ids: set[str] = set()
    else:
        claims_text = claims_file.read_text(encoding="utf-8", errors="ignore")
        claims_ids = set(re.findall(r"\bCLM-\d+\b", claims_text))

    readme = REPO_ROOT / "README.md"
    if readme.is_file():
        readme_text = readme.read_text(encoding="utf-8", errors="ignore")
        for tag in re.findall(r"\[CLAIM:(CLM-\d+)\]", readme_text):
            if tag not in claims_ids:
                errors.append(f"README.md references {tag}, which is missing from CLAIMS.md.")

    for doc in ACTIVE_DOCS:
        if not doc.is_file():
            continue
        text = doc.read_text(encoding="utf-8", errors="ignore")
        for pat in BANNED_DOC_PHRASES:
            if re.search(pat, text, flags=re.IGNORECASE):
                errors.append(f"{doc.relative_to(REPO_ROOT)} contains banned unverified phrase matching /{pat}/")

    for src in LIVE_CODE_PATHS:
        if not src.is_file():
            continue
        text = src.read_text(encoding="utf-8", errors="ignore")
        for needle in BANNED_LIVE_STRINGS:
            if needle in text:
                errors.append(f"{src.relative_to(REPO_ROOT)} contains canned simulation string {needle!r}")

    if errors:
        print("CLAIMS / HONESTY CHECK FAILED:", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        return 1

    print("[OK] CLAIMS.md and honesty checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
