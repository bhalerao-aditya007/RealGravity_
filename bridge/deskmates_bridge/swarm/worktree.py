"""
Git Worktree Orchestration & Audit Log Tailer (WP-18 / Approach B Layer 1).
Provides per-worker isolated worktrees under `<repo>/.deskmates/wt/<run_id>/<agent_id>`,
safety integration branch `agent/<run_id>`, clean merge/rollback, and `.agent/audit.jsonl` tailing.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
from ..security.sandbox import PathViolation, safe_write_text
from .planner import PathGuardViolation, assert_path_in_scope


class AuditLogTailer:
    """Incrementally tails `.agent/audit.jsonl` and emits structured file.edit records."""

    def __init__(self, audit_path: Path | str, agent_id: str, on_edit: Callable[[Dict[str, Any]], None]) -> None:
        self.audit_path = Path(audit_path)
        self.agent_id = agent_id
        self.on_edit = on_edit
        self._offset = 0

    def poll_once(self) -> List[Dict[str, Any]]:
        emitted: List[Dict[str, Any]] = []
        if not self.audit_path.is_file():
            return emitted
        size = self.audit_path.stat().st_size
        if size < self._offset:
            self._offset = 0  # file truncated/rotated
        with self.audit_path.open("r", encoding="utf-8", errors="replace") as fh:
            fh.seek(self._offset)
            for raw in fh:
                line = raw.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except Exception:
                    continue
                if isinstance(rec, dict) and rec.get("path"):
                    ev = {
                        "agent_id": self.agent_id,
                        "path": str(rec["path"]),
                        "line_ranges": rec.get("line_ranges") or [[1, 1]],
                    }
                    emitted.append(ev)
                    self.on_edit(ev)
            self._offset = fh.tell()
        return emitted


class GitWorktreeManager:
    """Manages isolated safety branches (`agent/<run_id>`) and per-worker git worktrees."""

    def __init__(self, repo_root: Path | str, run_id: str) -> None:
        self.repo_root = Path(repo_root).resolve()
        self.run_id = run_id
        self.branch_name = f"agent/{run_id}"
        self.start_branch: str = "main"
        self.start_commit: str = ""
        self.worker_worktrees: Dict[str, Path] = {}
        self.is_git_repo = self._check_git_repo()

    def _git(self, *args: str, cwd: Optional[Path] = None, check: bool = True) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", "-c", "gc.auto=0", *args],
            cwd=cwd or self.repo_root,
            capture_output=True,
            stdin=subprocess.DEVNULL,
            text=True,
            timeout=30,
            check=check,
        )

    def _check_git_repo(self) -> bool:
        try:
            res = self._git("rev-parse", "--is-inside-work-tree", check=False)
            return res.returncode == 0 and res.stdout.strip() == "true"
        except Exception:
            return False

    def _ensure_excludes(self) -> None:
        exclude_file = self.repo_root / ".git" / "info" / "exclude"
        if not exclude_file.parent.is_dir():
            return
        existing = exclude_file.read_text(encoding="utf-8", errors="ignore") if exclude_file.is_file() else ""
        lines = existing.splitlines()
        changed = False
        for entry in (".deskmates/", ".agent/"):
            if entry not in lines:
                lines.append(entry)
                changed = True
        if changed:
            exclude_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def setup_run_branch(self) -> Dict[str, str]:
        if not self.is_git_repo:
            return {"branch": self.branch_name, "start_commit": "", "start_branch": ""}
        self._ensure_excludes()
        br = self._git("rev-parse", "--abbrev-ref", "HEAD", check=False)
        self.start_branch = br.stdout.strip() if br.returncode == 0 and br.stdout.strip() else "HEAD"
        cm = self._git("rev-parse", "HEAD", check=False)
        self.start_commit = cm.stdout.strip() if cm.returncode == 0 else ""

        exists = self._git("show-ref", "--verify", f"refs/heads/{self.branch_name}", check=False)
        if exists.returncode != 0 and self.start_commit:
            self._git("branch", self.branch_name, self.start_commit, check=True)
        return {
            "branch": self.branch_name,
            "start_commit": self.start_commit,
            "start_branch": self.start_branch,
        }

    def create_worker_worktree(self, agent_id: str) -> Path:
        wt_path = (self.repo_root / ".deskmates" / "wt" / self.run_id / agent_id).resolve()
        if not self.is_git_repo:
            wt_path.mkdir(parents=True, exist_ok=True)
            self.worker_worktrees[agent_id] = wt_path
            return wt_path

        if not self.start_commit:
            self.setup_run_branch()

        wt_branch = f"agent-wt/{self.run_id}/{agent_id}"
        wt_path.parent.mkdir(parents=True, exist_ok=True)
        if wt_path.exists():
            self._git("worktree", "remove", "--force", str(wt_path), check=False)
            shutil.rmtree(wt_path, ignore_errors=True)
        self._git("branch", "-D", wt_branch, check=False)
        self._git("worktree", "add", str(wt_path), "-b", wt_branch, self.branch_name, check=True)
        self.worker_worktrees[agent_id] = wt_path
        return wt_path

    def commit_worker_changes(self, agent_id: str, message: str) -> bool:
        wt_path = self.worker_worktrees.get(agent_id)
        if not wt_path or not self.is_git_repo:
            return False
        status = self._git("status", "--porcelain", cwd=wt_path, check=False)
        if not status.stdout.strip():
            return False
        self._git("add", "-A", cwd=wt_path, check=True)
        res = self._git("commit", "--no-gpg-sign", "-m", message, cwd=wt_path, check=False)
        return res.returncode == 0

    def merge_worker_worktree(self, agent_id: str) -> bool:
        if not self.is_git_repo or agent_id not in self.worker_worktrees:
            return False
        wt_branch = f"agent-wt/{self.run_id}/{agent_id}"
        # Fast-forward or update integration branch ref via a temporary integration worktree
        integ_wt = (self.repo_root / ".deskmates" / "wt" / self.run_id / "_integ").resolve()
        try:
            if integ_wt.exists():
                self._git("worktree", "remove", "--force", str(integ_wt), check=False)
                shutil.rmtree(integ_wt, ignore_errors=True)
            self._git("worktree", "add", str(integ_wt), self.branch_name, check=True)
            res = self._git("merge", "--no-ff", "--no-edit", wt_branch, cwd=integ_wt, check=False)
            return res.returncode == 0
        finally:
            if integ_wt.exists():
                self._git("worktree", "remove", "--force", str(integ_wt), check=False)
                shutil.rmtree(integ_wt, ignore_errors=True)

    def apply_to_workspace(self) -> bool:
        """Merge `agent/<run_id>` changes into the active workspace branch so IDEs show live diffs."""
        if not self.is_git_repo:
            return True
        res = self._git("merge", "--no-ff", "--no-edit", self.branch_name, check=False)
        return res.returncode == 0

    def write_verified_files(self, files: Dict[str, str], target_dir: Optional[Path] = None) -> List[str]:
        base = (target_dir or self.repo_root).resolve()
        written: List[str] = []
        for rel_path, content in files.items():
            clean_rel = str(rel_path).lstrip("/\\")
            try:
                safe_write_text(base, clean_rel, content, context="worktree")
            except PathViolation as v:
                raise PathGuardViolation(str(v)) from v
            written.append(clean_rel)
        return written

    def rollback_run(self) -> bool:
        if self.is_git_repo and self.start_commit:
            if self.start_branch and self.start_branch != "HEAD":
                self._git("checkout", self.start_branch, check=False)
            self.cleanup()
            self._git("branch", "-D", self.branch_name, check=False)
            return True
        self.cleanup()
        return True

    def cleanup(self) -> None:
        run_wt_root = (self.repo_root / ".deskmates" / "wt" / self.run_id).resolve()
        if self.is_git_repo:
            for aid, wt_path in list(self.worker_worktrees.items()):
                self._git("worktree", "remove", "--force", str(wt_path), check=False)
                self._git("branch", "-D", f"agent-wt/{self.run_id}/{aid}", check=False)
            self._git("worktree", "prune", check=False)
        if run_wt_root.exists():
            shutil.rmtree(run_wt_root, ignore_errors=True)
        self.worker_worktrees.clear()
