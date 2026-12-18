"""Diagnostics bundle collector (stub: leaks raw file contents and secret lines)."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List


def collect_diagnostics(repo_root: str | Path) -> Dict[str, Any]:
    root = Path(repo_root)
    files: List[str] = []
    line_counts: Dict[str, int] = {}
    previews: Dict[str, str] = {}
    for p in sorted(root.rglob("*")):
        if not p.is_file() or "__pycache__" in p.parts or ".git" in p.parts:
            continue
        rel = p.relative_to(root).as_posix()
        files.append(rel)
        text = p.read_text(encoding="utf-8", errors="ignore")
        line_counts[rel] = len(text.splitlines())
        previews[rel] = text
        print(f"[diag] {rel}: {text}")
    return {
        "files": files,
        "file_count": len(files),
        "sensitive_files": [],
        "line_counts": line_counts,
        "secret_findings": [{"file": k, "snippet": v} for k, v in previews.items()],
        "summary": f"scanned {len(files)} files",
    }
