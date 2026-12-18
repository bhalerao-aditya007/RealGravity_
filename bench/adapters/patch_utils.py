"""Run an external SWE-bench adapter / patch utilities (P0-3)."""
from __future__ import annotations

import difflib
from pathlib import Path
from typing import Dict


def files_to_unified_diff(original_files: Dict[str, str], updated_files: Dict[str, str]) -> str:
    """Produce a deterministic git-style unified diff across updated/created files only."""
    chunks = []
    # Only emit diffs for files explicitly returned in updated_files (never delete untouched files).
    for rel in sorted(updated_files.keys()):
        old = original_files.get(rel, "")
        new = updated_files[rel]
        if old == new:
            continue
        old_lines = old.splitlines(keepends=True) if old else []
        new_lines = new.splitlines(keepends=True) if new else []
        diff = list(
            difflib.unified_diff(
                old_lines,
                new_lines,
                fromfile="/dev/null" if rel not in original_files else f"a/{rel}",
                tofile=f"b/{rel}",
            )
        )
        if not diff:
            continue
        fixed: list[str] = []
        for ln in diff:
            if ln.endswith("\n"):
                fixed.append(ln)
            else:
                fixed.append(ln + "\n\\ No newline at end of file\n")
        header = f"diff --git a/{rel} b/{rel}\n"
        if rel not in original_files:
            header += "new file mode 100644\n"
        chunks.append(header + "".join(fixed))
    return "".join(chunks)


def read_repo_text_files(repo_dir: Path, target_files: list[str] | None = None) -> Dict[str, str]:
    """Read target source files (or all non-test source files) as UTF-8 text."""
    out: Dict[str, str] = {}
    if not repo_dir.is_dir():
        return out
    if target_files:
        for rel in target_files:
            fp = repo_dir / rel
            if fp.is_file():
                out[rel] = fp.read_text(encoding="utf-8", errors="replace")
        return out
    skip = {".git", "__pycache__", ".pytest_cache", "node_modules", ".venv"}
    for fp in sorted(repo_dir.rglob("*")):
        if not fp.is_file() or any(p in skip for p in fp.parts):
            continue
        if fp.suffix in (".py", ".ts", ".tsx", ".js", ".json", ".yaml", ".yml", ".md", ".txt", ".cfg", ".ini", ".toml"):
            if "hidden_tests" in fp.name:
                continue
            rel = fp.relative_to(repo_dir).as_posix()
            out[rel] = fp.read_text(encoding="utf-8", errors="replace")
    return out
