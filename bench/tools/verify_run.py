"""
Independent Run Verifier (Section 9.3 of REALGRAVITY_BENCHMARK_SPEC.md).

Verifies:
1. calls.jsonl SHA-256 hash chain + FILES.sha256 + Ed25519 SIGNATURE.json
2. Re-derives report/summary.json from outcomes.jsonl and checks exact match
3. Re-runs hidden_tests.py on N=20 randomly sampled stored patches (seed 42)
4. Scans run directory for secret patterns
"""
from __future__ import annotations

import argparse
import json
import random
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from bench.analysis.analyze import aggregate_arms, load_outcomes
from bench.tools.hash_chain import (
    scan_dir_for_secrets,
    verify_files_manifest_and_signature,
    verify_hash_chain,
)


def _apply_unified_diff(repo_dir: Path, diff_text: str, work: Path) -> bool:
    shutil.copytree(repo_dir, work, dirs_exist_ok=True)
    if not diff_text.strip():
        return True
    # Ensure git apply scopes paths strictly to `work` (avoids silent no-op outside a git repo on Windows).
    subprocess.run(["git", "init", "-q"], cwd=work, capture_output=True, check=False)
    patch_file = work / "__rg_verify.patch"
    patch_file.write_text(diff_text.replace("\r\n", "\n"), encoding="utf-8", newline="\n")
    proc = subprocess.run(
        ["git", "apply", "--ignore-space-change", "--whitespace=nowarn", str(patch_file)],
        cwd=work,
        capture_output=True,
        text=True,
        check=False,
    )
    patch_file.unlink(missing_ok=True)
    return proc.returncode == 0


def verify_run(run_dir: Path, sample_n: int = 20, tasks_root: Optional[Path] = None) -> Dict[str, Any]:
    troot = tasks_root or (REPO_ROOT / "backend" / "evals" / "tasks")
    mismatches: List[str] = []

    chain_ok, chain_n, chain_err = verify_hash_chain(run_dir / "calls.jsonl")
    if not chain_ok:
        mismatches.append(f"calls.jsonl chain invalid: {chain_err}")

    sig_ok, sig_errs = verify_files_manifest_and_signature(run_dir)
    if not sig_ok:
        mismatches.extend(sig_errs)

    secret_hits = scan_dir_for_secrets(run_dir)
    if secret_hits:
        mismatches.append(f"Secret pattern hits detected: {secret_hits}")

    rows = load_outcomes(run_dir)
    summary_path = run_dir / "report" / "summary.json"
    rederived_ok = True
    if summary_path.is_file():
        stored = json.loads(summary_path.read_text(encoding="utf-8"))
        fresh = aggregate_arms(rows)
        if stored.get("arms") != fresh:
            rederived_ok = False
            mismatches.append("report/summary.json arms do not match fresh re-derivation from outcomes.jsonl")

    # Re-run hidden tests for up to sample_n outcomes (seed 42).
    rng = random.Random(42)
    sample = list(rows)
    rng.shuffle(sample)
    sample = sample[:sample_n]
    rerun_checked = 0
    rerun_mismatches = 0
    for rec in sample:
        tdir = troot / rec["task_id"]
        repo_dir = tdir / "repo"
        hidden_path = tdir / "hidden_tests.py"
        pp = run_dir / rec.get("patch_path", "")
        if not (repo_dir.is_dir() and hidden_path.is_file() and pp.is_file()):
            continue
        if rec.get("outcome") not in ("PASS", "FAIL"):
            continue
        diff_text = pp.read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory(prefix="rg_reverify_") as tmp:
            work = Path(tmp)
            applied = _apply_unified_diff(repo_dir, diff_text, work)
            if not applied:
                rerun_checked += 1
                if rec["passed"]:
                    rerun_mismatches += 1
                    mismatches.append(f"Patch failed to apply for PASS outcome {rec['task_id']}/{rec['arm']}/{rec['seed']}")
                continue
            (work / "test_hidden_eval.py").write_text(hidden_path.read_text(encoding="utf-8"), encoding="utf-8")
            try:
                proc = subprocess.run([sys.executable, "-m", "pytest", "-q", "test_hidden_eval.py"], cwd=work, capture_output=True, text=True, timeout=30, check=False)
                rerun_pass = proc.returncode == 0
            except subprocess.TimeoutExpired:
                rerun_pass = False
            rerun_checked += 1
            if rerun_pass != bool(rec["passed"]):
                rerun_mismatches += 1
                mismatches.append(f"Re-run mismatch for {rec['task_id']}/{rec['arm']}/{rec['seed']}: logged={rec['passed']} rerun={rerun_pass}")

    verdict = "PASS" if not mismatches else "FAIL"
    return {
        "verdict": verdict,
        "run_dir": str(run_dir),
        "chain_ok": chain_ok,
        "chain_records": chain_n,
        "sig_ok": sig_ok,
        "rederived_ok": rederived_ok,
        "rerun_checked": rerun_checked,
        "rerun_mismatches": rerun_mismatches,
        "secret_hits": len(secret_hits),
        "mismatches": mismatches,
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Verify a RealGravity benchmark evidence run")
    parser.add_argument("run_dir")
    parser.add_argument("--sample", type=int, default=20)
    args = parser.parse_args(argv)
    res = verify_run(Path(args.run_dir), sample_n=args.sample)
    print(json.dumps(res, indent=2))
    return 0 if res["verdict"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
