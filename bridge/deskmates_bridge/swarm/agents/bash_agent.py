"""
Minimal Sandboxed Bash/Edit Tool-Use Agent (`mini-SWE-agent`-style ReAct loop).

Runs strictly inside a temporary repository copy with:
- PathGuard confinement (no `..` / absolute escapes outside workspace)
- Secret-scrubbed subprocess environment
- Anti-leakage guard blocking references to `hidden_test` / `test_hidden`
- Step cap, command timeout, and bounded output truncation
- First-class `SEARCH/REPLACE` and raw fenced `WRITE` primitives (no JSON escaping)
"""
from __future__ import annotations

import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

from ..planner import PathGuardViolation, assert_path_in_scope
from ..verify.pipeline import build_sandboxed_env
from .coder import _apply_search_replace

_SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", ".pytest_cache", ".ruff_cache"}
_BLOCKED_CMD_PATTERNS = (
    r"\brm\s+-rf\s+/\s*$",
    r"\bmkfs\b",
    r"\bshutdown\b",
    r"\breboot\b",
    r"\bformat\s+[a-z]:",
    r"\bcurl\b",
    r"\bwget\b",
    r"\bgit\s+push\b",
    r"hidden_test",
    r"test_hidden",
)


def _is_blocked_command(cmd: str) -> Optional[str]:
    low = (cmd or "").lower()
    for pat in _BLOCKED_CMD_PATTERNS:
        if re.search(pat, low):
            return f"Blocked command matching safety/isolation pattern: {pat}"
    return None


def _parse_action(text: str) -> Tuple[str, str, str]:
    """
    Parse one ReAct action from model output.
    Returns `(kind, target_or_cmd, body)` where kind in `{"DONE", "BASH", "READ", "WRITE", "EDIT", "NONE"}`.
    """
    raw = (text or "").strip()
    if not raw:
        return "NONE", "", ""

    if re.search(r"^\s*DONE\b", raw, re.MULTILINE):
        return "DONE", "", ""

    m_edit = re.search(r"^\s*EDIT:\s*(\S+)\s*\r?\n(.*)$", raw, re.MULTILINE | re.DOTALL)
    if m_edit and "<<<SEARCH" in m_edit.group(2) and ">>>REPLACE" in m_edit.group(2):
        return "EDIT", m_edit.group(1).strip(), m_edit.group(2)

    m_write = re.search(
        r"^\s*WRITE:\s*(\S+)\s*\r?\n```[a-zA-Z0-9_-]*\r?\n(.*?)```",
        raw,
        re.MULTILINE | re.DOTALL,
    )
    if m_write:
        return "WRITE", m_write.group(1).strip(), m_write.group(2)

    m_read = re.search(r"^\s*READ:\s*(\S+)", raw, re.MULTILINE)
    if m_read:
        return "READ", m_read.group(1).strip(), ""

    m_bash = re.search(r"^\s*BASH:\s*(.+)$", raw, re.MULTILINE)
    if m_bash:
        return "BASH", m_bash.group(1).strip(), ""

    # Fallback: fenced bash block.
    m_bf = re.search(r"```(?:bash|sh|shell)\r?\n(.*?)```", raw, re.DOTALL | re.IGNORECASE)
    if m_bf:
        return "BASH", m_bf.group(1).strip(), ""

    return "NONE", "", raw[:400]


def _snapshot_text_files(root: Path, max_files: int = 80) -> Dict[str, str]:
    out: Dict[str, str] = {}
    if not root.is_dir():
        return out
    for p in sorted(root.rglob("*")):
        if any(part in _SKIP_DIRS for part in p.parts):
            continue
        if "hidden" in p.name.lower() or "hidden" in p.as_posix().lower():
            continue
        if p.is_file() and p.suffix in (".py", ".ts", ".tsx", ".js", ".json", ".yaml", ".yml", ".md", ".txt", ".toml"):
            try:
                rel = p.relative_to(root).as_posix()
                out[rel] = p.read_text(encoding="utf-8", errors="replace")
                if len(out) >= max_files:
                    break
            except Exception:
                continue
    return out


class BashAgent:
    """Minimal ReAct shell + targeted-edit loop confined to an isolated copy of `repo_dir`."""

    def __init__(
        self,
        llm_caller: Callable[[Dict[str, Any]], Awaitable[Dict[str, Any]]],
        *,
        max_steps: int = 8,
        cmd_timeout_s: float = 20.0,
        max_output_chars: int = 3500,
    ) -> None:
        self.llm_caller = llm_caller
        self.max_steps = max(1, int(max_steps))
        self.cmd_timeout_s = float(cmd_timeout_s)
        self.max_output_chars = int(max_output_chars)

    def _run_cmd(self, work: Path, cmd: str) -> str:
        blocked = _is_blocked_command(cmd)
        if blocked:
            return f"[DENIED] {blocked}"
        # Prefer invoking the active Python interpreter for pytest/python calls so venv matches.
        normalized = cmd.strip()
        try:
            parts = shlex.split(normalized, posix=False)
        except ValueError:
            parts = normalized.split()
        if not parts:
            return "[ERROR] Empty command"
        head = parts[0].lower()
        if head == "pytest":
            argv: List[str] = [sys.executable, "-m", *parts]
        elif head in ("python", "python3"):
            argv = [sys.executable, *parts[1:]]
        else:
            argv = parts
        try:
            proc = subprocess.run(
                argv,
                cwd=work,
                capture_output=True,
                text=True,
                timeout=self.cmd_timeout_s,
                env=build_sandboxed_env(scrub_env=True),
                shell=False,
                check=False,
            )
            combined = f"exit_code={proc.returncode}\n{proc.stdout}{proc.stderr}".strip()
            if len(combined) > self.max_output_chars:
                combined = combined[: self.max_output_chars // 2] + "\n...[truncated]...\n" + combined[-self.max_output_chars // 2 :]
            return combined
        except subprocess.TimeoutExpired:
            return f"[TIMEOUT] Command exceeded {self.cmd_timeout_s}s"
        except Exception as exc:
            return f"[ERROR] {exc}"

    async def solve(
        self,
        goal: str,
        repo_dir: Path,
        *,
        allowed_files: Optional[List[str]] = None,
        execution_brief: str = "",
    ) -> Tuple[Dict[str, str], Dict[str, Any]]:
        """Execute up to `max_steps` ReAct turns and return `(updated_files, trace_meta)`."""
        with tempfile.TemporaryDirectory(prefix="rg_bash_") as tmp:
            work = Path(tmp)
            if repo_dir.is_dir():
                for p in repo_dir.rglob("*"):
                    if any(part in _SKIP_DIRS for part in p.parts):
                        continue
                    if "hidden" in p.name.lower() or "hidden" in p.as_posix().lower():
                        continue
                    rel = p.relative_to(repo_dir)
                    dest = work / rel
                    if p.is_dir():
                        dest.mkdir(parents=True, exist_ok=True)
                    elif p.is_file():
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(p, dest)

            initial = _snapshot_text_files(work)
            file_list = sorted(initial.keys())[:40]
            sys_prompt = (
                "You are an autonomous software engineering agent inside an isolated repository.\n"
                "Emit EXACTLY ONE action per turn using one of these formats (NO JSON wrapping):\n"
                "1) BASH: <single shell command>\n"
                "2) READ: <relative/path.py>\n"
                "3) EDIT: <relative/path.py>\n<<<SEARCH\n<exact old lines>\n===\n<new lines>\n>>>REPLACE\n"
                "4) WRITE: <relative/path.py>\n```python\n<complete file content>\n```\n"
                "5) DONE  (only after running pytest or verifying your changes)\n"
                "Keep edits minimal and never touch hidden tests."
            )
            brief_blk = f"\nKey design invariants:\n{execution_brief[:1600]}\n" if execution_brief else ""
            allowed_blk = f"\nPreferred target files: {', '.join(allowed_files)}\n" if allowed_files else ""
            messages: List[Dict[str, str]] = [
                {"role": "system", "content": sys_prompt},
                {
                    "role": "user",
                    "content": (
                        f"Task:\n{goal}\n{allowed_blk}{brief_blk}\n"
                        f"Repository files:\n" + "\n".join(f"- {f}" for f in file_list)
                    ),
                },
            ]

            steps_taken = 0
            actions: List[Dict[str, str]] = []
            finished = False
            for _ in range(self.max_steps):
                steps_taken += 1
                resp = await self.llm_caller(
                    {
                        "alias": "code",
                        "role": "bash_agent",
                        "messages": messages,
                        "max_tokens": 4096,
                    }
                )
                content = str(resp.get("content", "") if isinstance(resp, dict) else resp or "")
                kind, target, body = _parse_action(content)
                actions.append({"kind": kind, "target": target[:120]})
                messages.append({"role": "assistant", "content": content[:4500]})

                if kind == "DONE":
                    finished = True
                    break
                if kind == "BASH":
                    obs = self._run_cmd(work, target)
                elif kind == "READ":
                    if "hidden" in target.lower():
                        obs = "[DENIED] Reading hidden test files is forbidden."
                    else:
                        try:
                            p = assert_path_in_scope(work, target)
                            obs = p.read_text(encoding="utf-8", errors="replace")[: self.max_output_chars] if p.is_file() else f"[ERROR] File not found: {target}"
                        except PathGuardViolation as exc:
                            obs = f"[DENIED] {exc}"
                elif kind == "WRITE":
                    if "hidden" in target.lower():
                        obs = "[DENIED] Writing hidden test files is forbidden."
                    else:
                        try:
                            p = assert_path_in_scope(work, target)
                            p.parent.mkdir(parents=True, exist_ok=True)
                            p.write_text(body, encoding="utf-8")
                            obs = f"[OK] Wrote {len(body)} chars to {target}"
                        except PathGuardViolation as exc:
                            obs = f"[DENIED] {exc}"
                elif kind == "EDIT":
                    if "hidden" in target.lower():
                        obs = "[DENIED] Editing hidden test files is forbidden."
                    else:
                        try:
                            p = assert_path_in_scope(work, target)
                            if not p.is_file():
                                obs = f"[ERROR] File not found: {target}"
                            else:
                                existing = p.read_text(encoding="utf-8", errors="replace")
                                patched = _apply_search_replace(existing, body)
                                if not patched:
                                    obs = f"[ERROR] SEARCH block did not match any text in {target}"
                                else:
                                    p.write_text(patched, encoding="utf-8")
                                    obs = f"[OK] Applied SEARCH/REPLACE edit to {target}"
                        except PathGuardViolation as exc:
                            obs = f"[DENIED] {exc}"
                else:
                    obs = "[ERROR] Unrecognized action. Emit BASH:, READ:, EDIT:, WRITE:, or DONE."

                messages.append({"role": "user", "content": f"Observation:\n{obs}"})
                # Keep context bounded to last ~14 turns (preserve system + task prompt).
                if len(messages) > 16:
                    messages = messages[:2] + messages[-14:]

            after = _snapshot_text_files(work)
            updated = {
                rel: src
                for rel, src in after.items()
                if initial.get(rel) != src
            }
            return updated, {
                "steps_taken": steps_taken,
                "finished": finished,
                "actions": actions,
                "files_modified": sorted(updated.keys()),
            }
