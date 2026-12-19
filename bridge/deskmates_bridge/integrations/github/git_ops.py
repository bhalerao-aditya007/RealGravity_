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
