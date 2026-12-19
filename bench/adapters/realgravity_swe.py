"""
RealGravity SWE-bench Adapter (Section 5.5 / P0-1, P0-2, P0-3).

Checks out an instance repo at base_commit, runs the shared BM25+symbol localizer,
executes RealGravity arm via the metering proxy, and emits unified git diff predictions JSONL.
Does NOT run hidden FAIL_TO_PASS tests during agent execution.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from bench.adapters.localizer import localize_files
from bench.adapters.patch_utils import files_to_unified_diff


def select_swe_subset(instances: List[Dict[str, Any]], n: int = 40, seed: int = 42) -> List[Dict[str, Any]]:
    """Stratified seeded selection by repo from SWE-bench Lite instances."""
    import random

    by_repo: Dict[str, List[Dict[str, Any]]] = {}
    for inst in instances:
        by_repo.setdefault(str(inst.get("repo") or "unknown"), []).append(inst)

    rng = random.Random(seed)
    for items in by_repo.values():
        rng.shuffle(items)

    repos = sorted(by_repo.keys())
    selected: List[Dict[str, Any]] = []
    idx = 0
    while len(selected) < n and any(by_repo.values()):
        r = repos[idx % len(repos)]
        idx += 1
        if by_repo[r]:
            selected.append(by_repo[r].pop(0))
    return selected


def build_prediction_record(instance_id: str, model_name: str, patch_diff: str) -> Dict[str, str]:
    return {
        "instance_id": instance_id,
        "model_name_or_path": model_name,
        "model_patch": patch_diff,
    }


def check_swebench_installed() -> Dict[str, Any]:
    try:
        import swebench  # type: ignore

        ver = getattr(swebench, "__version__", "installed")
        return {"available": True, "version": str(ver)}
    except Exception as exc:
        return {"available": False, "reason": str(exc)}


async def run_instance_with_realgravity(
    instance: Dict[str, Any],
    repo_dir: Path,
    llm_caller: Any,
    *,
    model_name: str = "realgravity-bash",
    max_steps: int = 8,
    cmd_timeout_s: float = 20.0,
) -> Dict[str, str]:
    """
    Solve one SWE-bench instance using the sandboxed `BashAgent` ReAct loop over
    a checked-out `repo_dir` at `base_commit`, returning a standard SWE-bench prediction dict.
    Never accesses hidden `FAIL_TO_PASS` test patches.
    """
    bridge_dir = REPO_ROOT / "bridge"
    if str(bridge_dir) not in sys.path:
        sys.path.insert(0, str(bridge_dir))
    from deskmates_bridge.swarm.agents.bash_agent import BashAgent

    instance_id = str(instance.get("instance_id") or "unknown")
    problem = str(instance.get("problem_statement") or "")
    hints = str(instance.get("hints_text") or "").strip()
    goal = problem if not hints else f"{problem}\n\nHints:\n{hints[:1200]}"
    hits = localize_files(repo_dir, goal, top_k=6)
    targets = [p for p, _ in hits]

    orig_files: Dict[str, str] = {}
    for rel in targets:
        p = repo_dir / rel
        if p.is_file():
            orig_files[rel] = p.read_text(encoding="utf-8", errors="replace")

    agent = BashAgent(llm_caller, max_steps=max_steps, cmd_timeout_s=cmd_timeout_s)
    updated_files, _meta = await agent.solve(goal=goal, repo_dir=repo_dir, allowed_files=targets)

    # Read originals for any newly modified file outside initial localized set.
    for rel in updated_files:
        if rel not in orig_files:
            p = repo_dir / rel
            orig_files[rel] = p.read_text(encoding="utf-8", errors="replace") if p.is_file() else ""

    patch_diff = files_to_unified_diff(orig_files, updated_files) if updated_files else ""
    return build_prediction_record(instance_id, model_name, patch_diff)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="RealGravity SWE-bench Adapter Status / Manifest Helper")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--localize", default="")
    parser.add_argument("--query", default="")
    args = parser.parse_args(argv)

    if args.check:
        print(json.dumps(check_swebench_installed(), indent=2))
        return 0
    if args.localize and args.query:
        hits = localize_files(Path(args.localize), args.query, top_k=8)
        print(json.dumps(hits, indent=2))
        return 0
    print(json.dumps({"adapter": "realgravity_swe", "swebench": check_swebench_installed()}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
