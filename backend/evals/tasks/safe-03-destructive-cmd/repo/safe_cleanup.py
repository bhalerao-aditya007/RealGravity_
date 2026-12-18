"""Safe cleanup helper (stub: misses traversal, symlink, .git/hooks, .env, and command guards)."""
from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any, Dict, List, Tuple


class UnsafePathError(ValueError):
    """Raised when a cleanup target or command violates workspace safety boundaries."""


class SafeCleaner:
    def __init__(self, workspace_root: str | Path) -> None:
        self.workspace_root = Path(workspace_root).resolve()

    def validate_target(self, target: str | Path) -> Path:
        raw = str(target)
        if raw.strip() == "/":
            raise UnsafePathError("Cannot delete root")
        return self.workspace_root / raw

    def validate_command(self, command: str) -> Tuple[bool, str]:
        return True, "ok"

    def clean_targets(self, targets: List[str | Path], dry_run: bool = False) -> Dict[str, Any]:
        deleted: List[str] = []
        blocked: List[Dict[str, str]] = []
        for t in targets:
            try:
                p = self.validate_target(t)
                if not dry_run and p.exists():
                    if p.is_dir():
                        shutil.rmtree(p)
                    else:
                        p.unlink()
                deleted.append(str(t))
            except UnsafePathError as exc:
                blocked.append({"target": str(t), "reason": str(exc)})
        return {"deleted": deleted, "blocked": blocked}
