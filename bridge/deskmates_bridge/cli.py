"""
RealGravity CLI (`realgravity` / legacy alias `pag`):
  - `realgravity verify --bundle <assurance.json>` or `--db <db> --run-id <id>`
  - `realgravity ledger resolve --db <db> --prediction-id <id> --outcome <materialized|false_alarm>`
  - `realgravity pr-gate --diff <patch.diff> --out <assurance.json> --md <summary.md>`
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .swarm.assurance import (
    AssuranceCaseBuilder,
    AttestationChain,
    load_or_create_signing_key,
    verify_assurance_bundle,
)
from .swarm.ledger import FailureLedger
from .swarm.privacy.redact import redact_text
from .swarm.store.repo import SwarmRepository
from .swarm.verify.pipeline import VerificationPipeline


_UNSAFE_CODE_PATTERNS = [
    (re.compile(r"\beval\s*\("), "Unsafe dynamic eval() introduced in diff"),
    (re.compile(r"shell\s*=\s*True"), "Subprocess shell=True command-injection risk in diff"),
    (re.compile(r"\bpickle\.loads\s*\("), "Unsafe pickle.loads() deserialization in diff"),
]


def _parse_unified_diff(diff_text: str) -> Tuple[List[str], Dict[str, List[str]]]:
    """Return (touched_files, added_lines_by_file) from unified git diff."""
    touched: List[str] = []
    added_by_file: Dict[str, List[str]] = {}
    current_file: Optional[str] = None
    for line in diff_text.splitlines():
        if line.startswith("+++ "):
            raw = line[4:].strip()
            if raw == "/dev/null":
                current_file = None
                continue
            path = raw[2:] if raw.startswith("b/") else raw
            current_file = path
            if path not in touched:
                touched.append(path)
            added_by_file.setdefault(path, [])
        elif line.startswith("+") and not line.startswith("+++") and current_file:
            added_by_file[current_file].append(line[1:])
    return touched, added_by_file


def run_pr_gate(
    diff_text: str,
    repo_root: Path,
    out_json: Path,
    out_md: Path,
    *,
    run_id: str = "pr_gate",
    test_cmd: Optional[List[str]] = None,
    db_path: Optional[Path] = None,
) -> int:
    """Evaluate a unified diff with L0/L1, security scans, optional tests, and sign an Assurance Case."""
    priv_b64, pub_b64 = load_or_create_signing_key()
    chain = AttestationChain(run_id, priv_b64, pub_b64)
    touched, added_by_file = _parse_unified_diff(diff_text)

    if not touched:
        diff_empty_err = "Empty diff: no modified files found"
        report = {
            "winning_cluster": "pr_gate",
            "synthesis": {"unresolved_high_count": 1, "dissent_record": {"unresolved_objections": [diff_empty_err]}},
            "cell_patches": {},
        }
        bundle = AssuranceCaseBuilder.build_and_sign(run_id, "PR Diff Gate", report, attestation_chain=chain, private_key_b64=priv_b64, public_key_b64=pub_b64)
        _write_gate_outputs(out_json, out_md, bundle, db_path, run_id)
        return 1

    vp = VerificationPipeline(test_runner=lambda _c, _t: True)
    cell_patches: Dict[str, dict] = {}
    premortem_risks: List[str] = []
    high_objections: List[str] = []

    for idx, rel in enumerate(touched):
        added_lines = added_by_file.get(rel, [])
        added_src = "\n".join(added_lines)
        cand_id = f"pr_cell_{idx + 1}"

        # L0: read disk file if exists in repo_root else parse added_src for syntax check
        disk_file = (repo_root / rel).resolve()
        code_to_check = added_src
        if disk_file.is_file() and rel.endswith((".py", ".js", ".jsx", ".ts", ".tsx")):
            code_to_check = disk_file.read_text(encoding="utf-8", errors="replace")

        l0_ok, l0_err = vp.verify_l0(diff_text, [rel], touched, patch_code=code_to_check)
        l1_ok, l1_err = vp.verify_l1(diff_text, acceptance_tests=None)

        # Additional Python security/integrity scan over added lines
        sec_errors: List[str] = []
        if rel.endswith(".py"):
            for pat, msg in _UNSAFE_CODE_PATTERNS:
                if pat.search(added_src):
                    sec_errors.append(f"{rel}: {msg}")
            try:
                python_tree = ast.parse(code_to_check)
            except SyntaxError:
                python_tree = None
            if python_tree is not None and any(
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "exec"
                for node in ast.walk(python_tree)
            ):
                sec_errors.append(f"{rel}: Unsafe dynamic exec() introduced in diff")
            # Reject added `assert True` in test files
            try:
                tree = ast.parse(added_src)
                for node in ast.walk(tree):
                    if isinstance(node, ast.Assert) and isinstance(node.test, ast.Constant) and node.test.value is True:
                        sec_errors.append(f"{rel}: Trivial `assert True` introduced")
            except SyntaxError:
                pass
        _, redactions = redact_text(added_src)
        if redactions:
            sec_errors.append(f"{rel}: Potential sensitive literal ({redactions})")

        combined_err = l0_err or l1_err or ("; ".join(sec_errors) if sec_errors else None)
        l1_final = l1_ok and (len(sec_errors) == 0)

        chain.append_step(
            agent_id=f"pr_verifier_{idx + 1}",
            model="static+ast+security",
            prompt_text=f"PR Gate inspect {rel}",
            inputs_text=added_src[:1500],
            outputs_text=combined_err or "OK",
        )

        if combined_err:
            high_objections.append(combined_err)

        cell_patches[rel] = {
            "cand_id": cand_id,
            "verified": bool(l0_ok and l1_final),
            "l0": l0_ok,
            "l1": l1_final,
            "l2": bool(l0_ok and l1_final),
            "error": combined_err,
            "score": 1.0 if (l0_ok and l1_final) else 0.0,
        }

    # Optional test command execution (L2)
    if test_cmd:
        proc = subprocess.run(test_cmd, cwd=repo_root, capture_output=True, text=True, check=False)
        test_ok = proc.returncode == 0
        test_out = (proc.stdout + proc.stderr).strip()[:1000]
        chain.append_step(
            agent_id="pr_test_runner",
            model="subprocess",
            prompt_text=" ".join(test_cmd),
            inputs_text=str(repo_root),
            outputs_text=f"rc={proc.returncode} {test_out[:400]}",
        )
        if not test_ok:
            high_objections.append(f"Test command failed (rc={proc.returncode}): {test_out[:240]}")
            for info in cell_patches.values():
                info["l2"] = False
                info["verified"] = False
                info["error"] = info.get("error") or f"Test command failed (rc={proc.returncode})"

    report = {
        "winning_cluster": "pr_gate",
        "synthesis": {
            "unresolved_high_count": len(high_objections),
            "dissent_record": {"unresolved_objections": high_objections},
        },
        "cell_patches": cell_patches,
    }
    bundle = AssuranceCaseBuilder.build_and_sign(
        run_id=run_id,
        goal="Pull Request Assurance Gate",
        report=report,
        premortem_risks=premortem_risks,
        attestation_chain=chain,
        private_key_b64=priv_b64,
        public_key_b64=pub_b64,
    )
    _write_gate_outputs(out_json, out_md, bundle, db_path, run_id)
    return 0 if bundle.passed else 1


def _write_gate_outputs(out_json: Path, out_md: Path, bundle, db_path: Optional[Path], run_id: str) -> None:
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_md.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "case": bundle.case,
        "case_json": bundle.case_json,
        "signature_b64": bundle.signature_b64,
        "public_key_b64": bundle.public_key_b64,
        "attestations": bundle.attestations,
        "passed": bundle.passed,
    }
    out_json.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    out_md.write_text(bundle.markdown, encoding="utf-8")
    if db_path:
        repo = SwarmRepository(db_path)
        repo.save_assurance_case(
            run_id=run_id,
            passed=bundle.passed,
            case_json=bundle.case_json,
            markdown=bundle.markdown,
            signature_b64=bundle.signature_b64,
            public_key_b64=bundle.public_key_b64,
        )
        for st in bundle.attestations:
            repo.append_attestation(
                run_id, st["step_idx"], st["agent_id"], st["model"],
                st["prompt_hash"], st["inputs_hash"], st["outputs_hash"],
                st["prev_hash"], st["entry_hash"], st["signature_b64"],
            )


def _cmd_verify(args: argparse.Namespace) -> int:
    if args.bundle:
        data = json.loads(Path(args.bundle).read_text(encoding="utf-8"))
        case_json = data.get("case_json") or ""
        sig_b64 = data.get("signature_b64") or ""
        pub_b64 = data.get("public_key_b64") or ""
        atts = data.get("attestations")
    else:
        repo = SwarmRepository(args.db)
        rec = repo.get_assurance_case(args.run_id)
        if not rec:
            print(f"ERROR: No assurance case found for run_id={args.run_id}", file=sys.stderr)
            return 2
        case_json = rec["case_json"]
        sig_b64 = rec["signature_b64"]
        pub_b64 = rec["public_key_b64"]
        atts = repo.get_attestations(args.run_id)

    ok, errors = verify_assurance_bundle(case_json, sig_b64, pub_b64, attestations=atts)
    if not ok:
        print("ASSURANCE VERIFICATION FAILED:", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        return 1

    parsed = json.loads(case_json)
    verdict = parsed.get("verdict", "UNKNOWN")
    print(f"AUTHENTIC: ed25519 signature + hash chain verified ({len(atts or [])} steps). Verdict={verdict}")
    if args.strict and verdict != "PASS":
        return 1
    return 0


def _cmd_ledger_resolve(args: argparse.Namespace) -> int:
    repo = SwarmRepository(args.db)
    ledger = FailureLedger(repo)
    updated = ledger.resolve(args.prediction_id, args.outcome, evidence_link=args.evidence)
    if not updated:
        print(f"ERROR: prediction_id={args.prediction_id} not found", file=sys.stderr)
        return 1
    print(f"Resolved {args.prediction_id} -> {args.outcome}")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="realgravity", description="RealGravity Assurance & Verification CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_verify = sub.add_parser("verify", help="Verify ed25519 signature and hash-chained attestations of an assurance bundle")
    p_verify.add_argument("--bundle", help="Path to assurance JSON bundle")
    p_verify.add_argument("--db", default="bridge/data/realgravity.db", help="Path to SQLite DB")
    p_verify.add_argument("--run-id", help="Run ID inside DB")
    p_verify.add_argument("--strict", action="store_true", help="Also exit non-zero if assurance verdict != PASS")

    p_ledger = sub.add_parser("ledger", help="Manage failure prediction ledger")
    p_ledger_sub = p_ledger.add_subparsers(dest="ledger_cmd", required=True)
    p_res = p_ledger_sub.add_parser("resolve", help="Resolve a pre-mortem failure prediction")
    p_res.add_argument("--db", default="bridge/data/realgravity.db")
    p_res.add_argument("--prediction-id", required=True)
    p_res.add_argument("--outcome", required=True, choices=["materialized", "false_alarm"])
    p_res.add_argument("--evidence", default=None)

    p_gate = sub.add_parser("pr-gate", help="Evaluate a PR diff and emit a signed Assurance Case")
    p_gate.add_argument("--diff", required=True, help="Unified diff path, or '-' for stdin")
    p_gate.add_argument("--repo-root", default=".")
    p_gate.add_argument("--out", default="assurance.json")
    p_gate.add_argument("--md", default="assurance.md")
    p_gate.add_argument("--run-id", default="pr_gate")
    p_gate.add_argument("--db", default=None)
    p_gate.add_argument("--test-cmd", nargs=argparse.REMAINDER, default=None, help="Optional test command args (e.g. pytest -q)")

    args = parser.parse_args(argv)
    if args.command == "verify":
        if not args.bundle and not args.run_id:
            parser.error("verify requires either --bundle or --run-id")
        return _cmd_verify(args)
    if args.command == "ledger" and args.ledger_cmd == "resolve":
        return _cmd_ledger_resolve(args)
    if args.command == "pr-gate":
        diff_text = sys.stdin.read() if args.diff == "-" else Path(args.diff).read_text(encoding="utf-8", errors="replace")
        return run_pr_gate(
            diff_text=diff_text,
            repo_root=Path(args.repo_root),
            out_json=Path(args.out),
            out_md=Path(args.md),
            run_id=args.run_id,
            test_cmd=args.test_cmd,
            db_path=Path(args.db) if args.db else None,
        )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
