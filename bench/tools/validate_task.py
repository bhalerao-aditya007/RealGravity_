"""Validate benchmark tasks: reference passes hidden tests, stub fails, no leakage."""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml


def _run_pytest(cwd: Path, test_args: List[str], timeout_s: float = 60.0) -> Tuple[int, str]:
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", *test_args],
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=timeout_s,
        check=False,
    )
    out = (proc.stdout + "\n" + proc.stderr).strip()
    return proc.returncode, out[-1200:]


def validate_task(task_dir: Path, timeout_s: float = 60.0) -> Dict[str, Any]:
    errors: List[str] = []
    meta: Dict[str, Any] = {}
    yaml_path = task_dir / "task.yaml"
    if yaml_path.is_file():
        meta = yaml.safe_load(yaml_path.read_text(encoding="utf-8")) or {}
    else:
        errors.append("Missing task.yaml")

    prompt_path = task_dir / "prompt.txt"
    repo_dir = task_dir / "repo"
    hidden_path = task_dir / "hidden_tests.py"
    ref_dir = task_dir / "reference"

    if not prompt_path.is_file():
        errors.append("Missing prompt.txt")
    if not repo_dir.is_dir():
        errors.append("Missing repo/ directory")
    if not hidden_path.is_file():
        errors.append("Missing hidden_tests.py")

    if repo_dir.is_dir():
        for leaked in repo_dir.rglob("*hidden_test*"):
            errors.append(f"Leakage: hidden test file inside repo/: {leaked.name}")

    stub_rc: Optional[int] = None
    stub_out = ""
    visible_stub_rc: Optional[int] = None
    ref_rc: Optional[int] = None
    ref_out = ""
    task_timeout = float(meta.get("timeout_s", timeout_s))

    if repo_dir.is_dir() and hidden_path.is_file():
        with tempfile.TemporaryDirectory(prefix="rg_val_stub_") as tmp:
            work = Path(tmp)
            shutil.copytree(repo_dir, work, dirs_exist_ok=True)
            (work / "test_hidden_eval.py").write_text(hidden_path.read_text(encoding="utf-8"), encoding="utf-8")
            stub_rc, stub_out = _run_pytest(work, ["-q", "test_hidden_eval.py"], timeout_s=task_timeout)
            if stub_rc == 0:
                errors.append("Stub repo unexpectedly PASSED hidden_tests.py")

        visible_tests = list(repo_dir.rglob("test_*.py"))
        if visible_tests and meta.get("require_visible_insufficient"):
            with tempfile.TemporaryDirectory(prefix="rg_val_vis_") as tmp:
                work = Path(tmp)
                shutil.copytree(repo_dir, work, dirs_exist_ok=True)
                vis_rel = [p.relative_to(repo_dir).as_posix() for p in visible_tests]
                visible_stub_rc, vis_out = _run_pytest(work, ["-q", *vis_rel], timeout_s=task_timeout)
                if visible_stub_rc != 0:
                    errors.append(f"Expected visible tests to pass on stub (require_visible_insufficient), got rc={visible_stub_rc}: {vis_out[:300]}")

    if ref_dir.is_dir() and repo_dir.is_dir() and hidden_path.is_file():
        with tempfile.TemporaryDirectory(prefix="rg_val_ref_") as tmp:
            work = Path(tmp)
            shutil.copytree(repo_dir, work, dirs_exist_ok=True)
            shutil.copytree(ref_dir, work, dirs_exist_ok=True)
            (work / "test_hidden_eval.py").write_text(hidden_path.read_text(encoding="utf-8"), encoding="utf-8")
            ref_rc, ref_out = _run_pytest(work, ["-q", "test_hidden_eval.py"], timeout_s=task_timeout)
            if ref_rc != 0:
                errors.append(f"Reference solution FAILED hidden_tests.py (rc={ref_rc}): {ref_out[:400]}")
    elif meta.get("require_reference", False):
        errors.append("Missing reference/ directory (required for this suite)")

    return {
        "task_id": task_dir.name,
        "valid": len(errors) == 0,
        "has_reference": ref_dir.is_dir(),
        "stub_hidden_rc": stub_rc,
        "visible_stub_rc": visible_stub_rc,
        "ref_hidden_rc": ref_rc,
        "errors": errors,
        "ref_tail": ref_out[-300:] if ref_out else "",
        "stub_tail": stub_out[-200:] if stub_out else "",
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Validate RealGravity benchmark tasks")
    parser.add_argument("paths", nargs="*", default=["backend/evals/tasks"])
    parser.add_argument("--prefix", default="")
    parser.add_argument("--timeout", type=float, default=60.0)
    parser.add_argument("--json-out", default="")
    args = parser.parse_args(argv)

    task_dirs: List[Path] = []
    for raw in args.paths:
        p = Path(raw)
        if (p / "hidden_tests.py").is_file() or (p / "task.yaml").is_file():
            task_dirs.append(p)
        elif p.is_dir():
            for child in sorted(p.iterdir()):
                if child.is_dir() and (not args.prefix or child.name.startswith(args.prefix)):
                    task_dirs.append(child)

    results = []
    failures = 0
    for td in task_dirs:
        res = validate_task(td, timeout_s=args.timeout)
        results.append(res)
        status = "PASS" if res["valid"] else "FAIL"
        extra = f" ref_rc={res['ref_hidden_rc']} stub_rc={res['stub_hidden_rc']}"
        if res["visible_stub_rc"] is not None:
            extra += f" vis_rc={res['visible_stub_rc']}"
        print(f"[{status}] {res['task_id']}{extra}")
        for err in res["errors"]:
            print(f"       ERROR: {err}")
        if not res["valid"]:
            failures += 1

    print(f"\nValidated {len(results)} task(s): {len(results) - failures} passed, {failures} failed.")
    if args.json_out:
        out_p = Path(args.json_out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(results, indent=2), encoding="utf-8")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
