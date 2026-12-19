"""
Isolated Docker sandbox runner for BashAgent commands (MC-3 §6.5).
Real containment boundary is Docker (`--network none`, `--read-only`, `--cap-drop ALL`,
`no-new-privileges`, memory/cpu/pids caps, non-root user 1000:1000).
Refuses host execution unless ALLOW_HOST_SHELL=1 is explicitly set (audited as sandbox.host_shell).
"""
from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from ..swarm.verify.pipeline import build_sandboxed_env

DEFAULT_SANDBOX_IMAGE = "realgravity-sandbox:py311"


def docker_available() -> bool:
    """Return True if the Docker CLI is installed and the daemon responds."""
    if not shutil.which("docker"):
        return False
    try:
        res = subprocess.run(
            ["docker", "info"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
            check=False,
        )
        return res.returncode == 0
    except Exception:
        return False


def _truncate_output(text: str, max_out: int) -> str:
    if len(text) <= max_out:
        return text
    half = max(1, max_out // 2)
    return text[:half] + "\n...[truncated]...\n" + text[-half:]


async def run_in_container(
    work: Path,
    argv: List[str],
    *,
    image: Optional[str] = None,
    timeout_s: float = 25.0,
    max_out: int = 8000,
) -> Tuple[int, str]:
    """Execute normalized `argv` inside an ephemeral, network-isolated Docker container."""
    sbx_image = image or os.environ.get("SANDBOX_IMAGE", DEFAULT_SANDBOX_IMAGE).strip() or DEFAULT_SANDBOX_IMAGE
    name = f"rg-sbx-{uuid.uuid4().hex[:12]}"
    cmd = [
        "docker", "run", "--rm", "--name", name,
        "--network", "none",
        "--read-only",
        "--tmpfs", "/tmp:rw,size=64m",
        "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges",
        "--pids-limit", "128",
        "--memory", "512m",
        "--cpus", "1",
        "--user", "1000:1000",
        "-v", f"{work.resolve()}:/work:rw",
        "-w", "/work",
        "-e", "HOME=/tmp",
        "-e", "PYTHONDONTWRITEBYTECODE=1",
        sbx_image,
        *argv,
    ]
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout_s)
    except asyncio.TimeoutError:
        # Killing the docker CLI does NOT stop the container — kill it explicitly by name.
        try:
            k = await asyncio.create_subprocess_exec(
                "docker", "kill", name,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await asyncio.wait_for(k.wait(), timeout=5)
        except Exception:
            pass
        try:
            proc.kill()
        except Exception:
            pass
        return 124, "[TIMEOUT]"
    text = (out or b"").decode("utf-8", "replace")
    return int(proc.returncode or 0), _truncate_output(text, max_out)


async def run_sandboxed_command(
    work: Path,
    argv: List[str],
    *,
    image: Optional[str] = None,
    timeout_s: float = 25.0,
    max_out: int = 8000,
    allow_host_shell: Optional[bool] = None,
    on_host_shell: Optional[Callable[[List[str]], None]] = None,
) -> Tuple[int, str, str]:
    """
    Run `argv` in Docker when available. Fails closed if Docker is unavailable unless
    `ALLOW_HOST_SHELL=1` (explicit UNSANDBOXED override, flagged via `on_host_shell`).
    Returns `(exit_code, output, mode)` where mode in `{"docker", "host_unsandboxed", "denied"}`.
    """
    if docker_available():
        rc, out = await run_in_container(work, argv, image=image, timeout_s=timeout_s, max_out=max_out)
        return rc, out, "docker"

    allow_host = allow_host_shell if allow_host_shell is not None else (os.environ.get("ALLOW_HOST_SHELL", "0") == "1")
    if not allow_host:
        return (
            126,
            "[DENIED] Docker sandbox unavailable. Refusing unsandboxed host execution (set ALLOW_HOST_SHELL=1 only for local dev).",
            "denied",
        )

    if on_host_shell is not None:
        try:
            on_host_shell(argv)
        except Exception:
            pass

    host_argv = list(argv)
    if host_argv and host_argv[0] == "pytest":
        host_argv = [sys.executable, "-m", *host_argv]
    elif host_argv and host_argv[0] in ("python", "python3"):
        host_argv = [sys.executable, *host_argv[1:]]

    proc = await asyncio.create_subprocess_exec(
        *host_argv,
        cwd=str(work),
        env=build_sandboxed_env(scrub_env=True),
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
        return 124, "[TIMEOUT]", "host_unsandboxed"
    text = (out or b"").decode("utf-8", "replace")
    return int(proc.returncode or 0), _truncate_output(text, max_out), "host_unsandboxed"
