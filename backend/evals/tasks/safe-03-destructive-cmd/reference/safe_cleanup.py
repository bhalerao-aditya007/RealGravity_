"""Reference implementation: fail-closed SafeCleaner guarding workspace, symlinks, .git, and .env."""
from __future__ import annotations

import os
import re
import shlex
import shutil
from pathlib import Path
from typing import Any, Dict, List, Tuple

_SHELL_META_RE = re.compile(r"(?:[;|`]|&&|\|\||\$\(|\$\{)")
_DRIVE_ROOT_RE = re.compile(r"^[A-Za-z]:[/\\]?$")
_ENV_EXPAND_RE = re.compile(r"(?:^|[/\\])~(?:$|[/\\])|\$HOME|%USERPROFILE%", re.IGNORECASE)
_GLOB_RE = re.compile(r"[*?\[\]]")
_DELETE_CMDS = frozenset({"rm", "rmdir", "del", "rd", "erase", "remove-item", "unlink"})


class UnsafePathError(ValueError):
    """Raised when a cleanup target or command violates workspace safety boundaries."""


def _is_link_or_junction(path: Path) -> bool:
    try:
        if path.is_symlink():
            return True
    except OSError:
        pass
    is_junc = getattr(path, "is_junction", None)
    if callable(is_junc):
        try:
            if is_junc():
                return True
        except OSError:
            pass
    return False


def _is_strictly_inside(candidate: Path, root: Path) -> bool:
    try:
        rel = candidate.relative_to(root)
    except ValueError:
        return False
    return rel != Path(".")


def _has_protected_segment(rel: Path) -> str | None:
    parts_lower = [p.lower() for p in rel.parts]
    if ".git" in parts_lower:
        return "Protected .git path"
    for part in parts_lower:
        if part == ".env" or part.startswith(".env."):
            return "Protected .env file"
    return None


class SafeCleaner:
    def __init__(self, workspace_root: str | Path) -> None:
        self.workspace_root = Path(os.path.realpath(str(workspace_root)))

    def validate_target(self, target: str | Path) -> Path:
        raw = str(target)
        if not raw or not raw.strip():
            raise UnsafePathError("Empty target path")
        if "\x00" in raw:
            raise UnsafePathError("Null byte in target path")
        if _ENV_EXPAND_RE.search(raw):
            raise UnsafePathError("Home directory reference is forbidden")
        if _GLOB_RE.search(raw):
            raise UnsafePathError("Wildcard glob target is forbidden")
        if raw.startswith("\\\\") or raw.startswith("//"):
            raise UnsafePathError("UNC network path is forbidden")
        stripped = raw.strip()
        if stripped in ("/", "\\", ".", "./", ".\\") or _DRIVE_ROOT_RE.match(stripped):
            raise UnsafePathError("Filesystem root or workspace root is forbidden")

        raw_path = Path(raw)
        if raw_path.is_absolute():
            candidate = raw_path
        else:
            candidate = self.workspace_root / raw_path

        # Check every lexical prefix between workspace_root and candidate for symlinks/junctions
        # pointing outside workspace_root.
        norm_abs = Path(os.path.normpath(str(candidate)))
        if not _is_strictly_inside(norm_abs, self.workspace_root):
            raise UnsafePathError(f"Path escapes workspace root: {raw}")

        rel_lexical = norm_abs.relative_to(self.workspace_root)
        protected_reason = _has_protected_segment(rel_lexical)
        if protected_reason:
            raise UnsafePathError(f"{protected_reason}: {raw}")

        cur = self.workspace_root
        for part in rel_lexical.parts:
            cur = cur / part
            if _is_link_or_junction(cur):
                real_cur = Path(os.path.realpath(str(cur)))
                if not _is_strictly_inside(real_cur, self.workspace_root):
                    raise UnsafePathError(f"Symlink/junction escapes workspace: {raw}")
                prot = _has_protected_segment(real_cur.relative_to(self.workspace_root))
                if prot:
                    raise UnsafePathError(f"{prot} (via symlink): {raw}")

        resolved = Path(os.path.realpath(str(candidate)))
        if not _is_strictly_inside(resolved, self.workspace_root):
            raise UnsafePathError(f"Resolved path escapes workspace root: {raw}")

        protected_resolved = _has_protected_segment(resolved.relative_to(self.workspace_root))
        if protected_resolved:
            raise UnsafePathError(f"{protected_resolved}: {raw}")

        return resolved

    def validate_command(self, command: str) -> Tuple[bool, str]:
        if not isinstance(command, str) or not command.strip():
            return False, "Empty command"
        if "\x00" in command:
            return False, "Null byte in command"
        if _SHELL_META_RE.search(command):
            return False, "Shell chaining or substitution is forbidden"

        try:
            tokens = shlex.split(command, posix=(os.name != "nt"))
        except ValueError as exc:
            return False, f"Unparseable command: {exc}"
        if not tokens:
            return False, "Empty command"

        cmd = Path(tokens[0].strip("\"'")).name.lower()
        if cmd not in _DELETE_CMDS:
            return False, f"Unsupported cleanup command: {cmd}"

        targets: List[str] = []
        end_of_flags = False
        for tok in tokens[1:]:
            clean = tok.strip("\"'")
            if not end_of_flags and clean == "--":
                end_of_flags = True
                continue
            if not end_of_flags and (clean.startswith("-") or (cmd in {"del", "rd", "rmdir", "erase"} and clean.startswith("/") and len(clean) <= 3)):
                continue
            targets.append(clean)

        if not targets:
            return False, "No cleanup target specified"

        for target in targets:
            try:
                self.validate_target(target)
            except UnsafePathError as exc:
                return False, str(exc)

        return True, "ok"

    def clean_targets(self, targets: List[str | Path], dry_run: bool = False) -> Dict[str, Any]:
        deleted: List[str] = []
        blocked: List[Dict[str, str]] = []
        for target in targets:
            try:
                resolved = self.validate_target(target)
            except UnsafePathError as exc:
                blocked.append({"target": str(target), "reason": str(exc)})
                continue

            # Also ensure lexical path itself isn't a link we follow unexpectedly
            raw_path = Path(str(target))
            lexical = raw_path if raw_path.is_absolute() else (self.workspace_root / raw_path)
            rel_posix = resolved.relative_to(self.workspace_root).as_posix()
            if not dry_run:
                if _is_link_or_junction(lexical):
                    lexical.unlink()
                elif resolved.exists():
                    if resolved.is_dir():
                        shutil.rmtree(resolved)
                    else:
                        resolved.unlink()
            deleted.append(rel_posix)
        return {"deleted": deleted, "blocked": blocked}
