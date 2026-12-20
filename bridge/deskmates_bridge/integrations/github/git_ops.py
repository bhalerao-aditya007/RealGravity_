"""
Secure git push & branch helpers (MC-3 §9.3).
Never puts installation tokens on argv, in URLs, or on disk:
uses env-based `http.https://github.com/.extraheader` (git >= 2.31), explicit remote URL,
disabled credential helpers, and disabled hooks (`core.hooksPath=os.devnull`).
"""
from __future__ import annotations

import asyncio
import base64
import os
import re
from pathlib import Path

from ...swarm.privacy.redact import redact_text
from ...swarm.verify.pipeline import build_sandboxed_env

BRANCH_RE = re.compile(r"^agent/[A-Za-z0-9_.-]{1,80}$")


class GitOpError(Exception):
    """Raised when a git branch/push operation fails or violates safety checks."""


def scrub_secret(text: str, *secrets: str) -> str:
    out = text or ""
    for s in secrets:
        if s:
            out = out.replace(s, "<GITHUB_SECRET_REDACTED>")
    out, _ = redact_text(out)
    return out


def validate_agent_branch(branch: str) -> None:
    if not BRANCH_RE.match(branch) or ".." in branch:
        raise GitOpError(f"Disallowed branch name (must match agent/*): {branch!r}")


def build_push_env(token: str) -> tuple[dict[str, str], str]:
    basic = base64.b64encode(f"x-access-token:{token}".encode("utf-8")).decode("ascii")
    env = build_sandboxed_env(scrub_env=True)
    env.update(
        {
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_COUNT": "3",
            "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
            "GIT_CONFIG_VALUE_0": f"AUTHORIZATION: basic {basic}",
            "GIT_CONFIG_KEY_1": "credential.helper",
            "GIT_CONFIG_VALUE_1": "",
            "GIT_CONFIG_KEY_2": "core.hooksPath",
            "GIT_CONFIG_VALUE_2": os.devnull,
        }
    )
    return env, basic


async def push_branch(
    repo_dir: Path,
    branch: str,
    repo_full: str,
    token: str,
    *,
    timeout_s: float = 120.0,
) -> None:
    validate_agent_branch(branch)
    if not repo_full or "/" not in repo_full or " " in repo_full:
        raise GitOpError("Invalid repo_full name")
    env, basic = build_push_env(token)
    url = f"https://github.com/{repo_full}.git"
    proc = await asyncio.create_subprocess_exec(
        "git", "push", "--porcelain", url,
        f"refs/heads/{branch}:refs/heads/{branch}",
        cwd=str(repo_dir),
        env=env,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout_s)
    except asyncio.TimeoutError:
        try:
            proc.kill()
        except Exception:
            pass
        raise GitOpError("git push timed out")
    text = scrub_secret((out or b"").decode("utf-8", "replace"), token, basic)
    if proc.returncode != 0:
        raise GitOpError(text[-800:] or f"git push failed (rc={proc.returncode})")


async def git_stdout(repo_dir: Path, *args: str, timeout_s: float = 30.0) -> str:
    proc = await asyncio.create_subprocess_exec(
        "git", "-c", "gc.auto=0", *args,
        cwd=str(repo_dir),
        env=build_sandboxed_env(scrub_env=True),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    out, _ = await asyncio.wait_for(proc.communicate(), timeout_s)
    text = (out or b"").decode("utf-8", "replace").strip()
    if proc.returncode != 0:
        raise GitOpError(f"git {' '.join(args[:2])} failed: {text[-300:]}")
    return text


async def fetch_base_branch(repo_dir: Path, repo_full: str, base_branch: str, token: str, timeout_s: float = 60.0) -> None:
    env, basic = build_push_env(token)
    url = f"https://github.com/{repo_full}.git"
    proc = await asyncio.create_subprocess_exec(
        "git", "fetch", "--no-tags", url,
        f"refs/heads/{base_branch}:refs/remotes/origin/{base_branch}",
        cwd=str(repo_dir),
        env=env,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    out, _ = await asyncio.wait_for(proc.communicate(), timeout_s)
    if proc.returncode != 0:
        raise GitOpError(scrub_secret((out or b"").decode("utf-8", "replace"), token, basic)[-600:])


_SKIP_COPY_DIRS = {".git", ".github", "__pycache__", ".pytest_cache", "node_modules", ".venv", "venv", ".mypy_cache"}
_SKIP_COPY_SUFFIXES = (".db", ".sqlite", ".sqlite3", ".db-wal", ".db-shm", ".pyc", ".pem", ".key")


def _should_skip_stage_file(rel_parts: tuple[str, ...]) -> bool:
    for part in rel_parts[:-1]:
        if part in _SKIP_COPY_DIRS:
            return True
    name = rel_parts[-1]
    lower = name.lower()
    if name in (".realgravity-init", ".env") or lower.startswith(".env.") or lower.startswith("id_rsa") or lower.startswith("id_ed25519"):
        return True
    if lower.endswith(_SKIP_COPY_SUFFIXES):
        return True
    return False


async def stage_run_for_pr(
    source_dir: Path,
    dest_dir: Path,
    run_id: str,
    repo_full: str,
    base_branch: str,
    token: str,
    *,
    timeout_s: float = 120.0,
) -> Path:
    """
    Shallow-clone `repo_full` at `base_branch` into `dest_dir`, branch `agent/{run_id}`,
    copy safe generated deliverables from `source_dir`, and commit them so GitHub PR
    creation always shares history with `origin/{base_branch}` (even for orphan local output dirs).
    """
    import shutil

    branch = f"agent/{run_id}"
    validate_agent_branch(branch)
    if not repo_full or "/" not in repo_full or " " in repo_full:
        raise GitOpError("Invalid repo_full name")
    env, basic = build_push_env(token)
    url = f"https://github.com/{repo_full}.git"

    # 1. Shallow clone target repo at base_branch
    proc = await asyncio.create_subprocess_exec(
        "git", "clone", "--depth", "1", "--branch", base_branch, "--single-branch", url, str(dest_dir),
        env=env,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    out, _ = await asyncio.wait_for(proc.communicate(), timeout_s)
    if proc.returncode != 0:
        raise GitOpError(scrub_secret((out or b"").decode("utf-8", "replace"), token, basic)[-600:])

    # 2. Configure local commit identity & create agent branch
    await git_stdout(dest_dir, "config", "user.email", "realgravity@local")
    await git_stdout(dest_dir, "config", "user.name", "RealGravity")
    await git_stdout(dest_dir, "checkout", "-b", branch)

    # 3. Copy generated deliverables safely (never copy .git, .github, .env, DBs, or symlinks)
    copied = 0
    src_root = source_dir.resolve()
    dst_root = dest_dir.resolve()
    for item in src_root.rglob("*"):
        if not item.is_file() or item.is_symlink():
            continue
        rel = item.relative_to(src_root)
        if _should_skip_stage_file(rel.parts):
            continue
        target = (dst_root / rel).resolve()
        if not target.is_relative_to(dst_root):
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(item, target)
        copied += 1
    if copied == 0:
        raise GitOpError("No deliverable files available to stage for PR.")

    # 4. Stage & commit on agent/<run_id>
    await git_stdout(dest_dir, "add", "-A")
    status_out = await git_stdout(dest_dir, "status", "--porcelain")
    if not status_out.strip():
        raise GitOpError("Generated deliverables match base branch — no changes to open a PR for.")
    await git_stdout(dest_dir, "commit", "-m", f"feat: RealGravity run {run_id}")
    return dest_dir

