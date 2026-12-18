"""External baseline adapter for mini-SWE-agent (X1). Records real --help/version; never mocks."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional


def probe_miniswe() -> Dict[str, Any]:
    exe = shutil.which("mini-extra") or shutil.which("mini")
    if not exe:
        return {"available": False, "reason": "mini-swe-agent CLI not installed in PATH or venv"}
    help_proc = subprocess.run([exe, "--help"], capture_output=True, text=True, timeout=15, check=False)
    ver_proc = subprocess.run([sys.executable, "-m", "pip", "show", "mini-swe-agent"], capture_output=True, text=True, timeout=15, check=False)
    return {
        "available": True,
        "executable": exe,
        "pip_show": ver_proc.stdout.strip(),
        "help_text": (help_proc.stdout + help_proc.stderr)[:4000],
    }


def run_miniswe_on_repo(repo_dir: Path, prompt: str, model: str, proxy_url: str, timeout_s: int = 300) -> Dict[str, Any]:
    info = probe_miniswe()
    if not info["available"]:
        return {"outcome": "SKIPPED_TOOL_MISSING", "error": info["reason"], "patch_diff": ""}
    cmd: List[str] = [
        info["executable"],
        "--task", prompt,
        "--model", model,
        "--exit-immediately",
    ]
    env_override = {"OPENAI_API_BASE": f"{proxy_url.rstrip('/')}/v1", "OPENAI_BASE_URL": f"{proxy_url.rstrip('/')}/v1"}
    import os
    env = {**os.environ, **env_override}
    proc = subprocess.run(cmd, cwd=repo_dir, capture_output=True, text=True, timeout=timeout_s, env=env, check=False)
    diff = subprocess.run(["git", "diff"], cwd=repo_dir, capture_output=True, text=True, timeout=15, check=False).stdout
    return {"outcome": "OK" if proc.returncode == 0 else "FAIL", "returncode": proc.returncode, "patch_diff": diff, "stderr": proc.stderr[-1000:]}


if __name__ == "__main__":
    print(json.dumps(probe_miniswe(), indent=2))
