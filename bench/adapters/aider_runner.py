"""External baseline adapter for Aider headless (X2). Records real --help/version; never mocks."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, Optional


def probe_aider() -> Dict[str, Any]:
    exe = shutil.which("aider")
    if not exe:
        return {"available": False, "reason": "aider CLI not installed in PATH or venv"}
    help_proc = subprocess.run([exe, "--help"], capture_output=True, text=True, timeout=15, check=False)
    ver_proc = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=15, check=False)
    return {
        "available": True,
        "executable": exe,
        "version": (ver_proc.stdout + ver_proc.stderr).strip(),
        "help_text": (help_proc.stdout + help_proc.stderr)[:4000],
    }


def run_aider_on_repo(
    repo_dir: Path,
    prompt: str,
    model: str,
    proxy_url: str,
    timeout_s: int = 300,
    extra_args: Optional[list[str]] = None,
) -> Dict[str, Any]:
    info = probe_aider()
    if not info["available"]:
        return {"outcome": "SKIPPED_TOOL_MISSING", "error": info["reason"], "patch_diff": ""}
    cmd = [
        info["executable"],
        "--message", prompt,
        "--yes-always",
        "--no-auto-commits",
        "--model", model,
        "--openai-api-base", f"{proxy_url.rstrip('/')}/v1",
        *(extra_args or []),
    ]
    env = {**os.environ, "OPENAI_API_KEY": "proxied-by-meter-proxy"}
    proc = subprocess.run(cmd, cwd=repo_dir, capture_output=True, text=True, timeout=timeout_s, env=env, check=False)
    diff = subprocess.run(["git", "diff"], cwd=repo_dir, capture_output=True, text=True, timeout=15, check=False).stdout
    return {"outcome": "OK" if proc.returncode == 0 else "FAIL", "returncode": proc.returncode, "patch_diff": diff, "stderr": proc.stderr[-1000:]}


if __name__ == "__main__":
    print(json.dumps(probe_aider(), indent=2))
