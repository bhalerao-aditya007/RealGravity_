"""
L0..L3 Verification Pipeline for candidate patches (WP-13 / H3, H4).
- L0: Real AST syntax check, write-set scope check, diff sanity.
- L1: Secret scan + test-integrity guard (blocks trivial `assert True` & deleted assertions).
- L2: Sandboxed contract test execution (fail-closed if no runner configured!).
"""
from __future__ import annotations
import ast
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Optional, Tuple
from ..privacy.redact import redact_text


def fail_closed_test_runner(_code: str, _test: str) -> bool:
    """Default fail-closed runner: never silently passes without a configured test runner (H3)."""
    return False


def check_test_integrity(test_code: str, original_test_code: Optional[str] = None) -> Tuple[bool, Optional[str]]:
    """Reject trivial `assert True` tests, zero-assertion tests, or deleted assertions."""
    try:
        tree = ast.parse(test_code)
    except SyntaxError as exc:
        return False, f"Test syntax error: {exc}"

    assertions = [n for n in ast.walk(tree) if isinstance(n, ast.Assert)]
    raises_checks = [
        n for n in ast.walk(tree)
        if isinstance(n, ast.Attribute) and n.attr == "raises"
    ]
    if not assertions and not raises_checks:
        return False, "Test contains zero assert statements."

    for a in assertions:
        if isinstance(a.test, ast.Constant) and a.test.value is True:
            return False, "Trivial tautology `assert True` is prohibited."

    if original_test_code:
        try:
            orig_tree = ast.parse(original_test_code)
            orig_count = sum(1 for n in ast.walk(orig_tree) if isinstance(n, ast.Assert))
            if len(assertions) < orig_count:
                return False, f"Patch reduced assertion count ({len(assertions)} < {orig_count})."
        except SyntaxError:
            pass

    return True, None


class SandboxedTestRunner:
    """Executes Python code + test in an isolated temp dir (or Docker --network none when enabled)."""

    def __init__(self, use_docker: bool = False, timeout_s: float = 15.0) -> None:
        self.use_docker = use_docker
        self.timeout_s = timeout_s

    def __call__(self, candidate_code: str, test_code: str) -> bool:
        with tempfile.TemporaryDirectory(prefix="rg_verify_") as tmp:
            work = Path(tmp)
            (work / "candidate.py").write_text(candidate_code, encoding="utf-8")
            # Auto-import symbols from candidate into test module if not already imported
            harness_test = f"from candidate import *\n{test_code}\n"
            (work / "test_candidate.py").write_text(harness_test, encoding="utf-8")

            if self.use_docker and shutil.which("docker"):
                cmd = [
                    "docker", "run", "--rm", "--network", "none",
                    "--read-only", "--tmpfs", "/tmp",
                    "-v", f"{work}:/work:ro", "-w", "/work",
                    "python:3.11-slim", "python", "-m", "pytest", "-q", "test_candidate.py",
                ]
            else:
                cmd = [sys.executable, "-m", "pytest", "-q", "test_candidate.py"]

            try:
                proc = subprocess.run(
                    cmd,
                    cwd=work,
                    capture_output=True,
                    text=True,
                    timeout=self.timeout_s,
                    check=False,
                )
                return proc.returncode == 0
            except Exception:
                return False


@dataclass
class VerificationResult:
    cand_id: str
    l0_passed: bool
    l1_passed: bool
    l2_passed: bool
    cross_exam_pass_rate: float
    error_message: Optional[str] = None
    touches_out_of_bounds: bool = False
    secrets_found_in_diff: bool = False

    @property
    def passes_l2(self) -> bool:
        return self.l0_passed and self.l1_passed and self.l2_passed


class VerificationPipeline:
    def __init__(self, test_runner: Optional[Callable[[str, str], bool]] = None) -> None:
        self.test_runner = test_runner or fail_closed_test_runner

    def verify_l0(
        self,
        patch_diff: str,
        touched_files: List[str],
        write_set: List[str],
        patch_code: Optional[str] = None,
    ) -> Tuple[bool, Optional[str]]:
        """L0 check: write-set containment + real AST syntax parse (H4 fix)."""
        for f in touched_files:
            if f not in write_set:
                return False, f"File {f} is not in approved write-set {write_set}"

        if any(f.endswith(".py") for f in touched_files):
            code_to_parse = patch_code
            if code_to_parse is None:
                # Reconstruct added lines from unified diff for syntax validation
                added = [
                    line[1:]
                    for line in patch_diff.splitlines()
                    if line.startswith("+") and not line.startswith("+++")
                ]
                code_to_parse = "\n".join(added)
            try:
                ast.parse(code_to_parse)
            except SyntaxError as e:
                return False, f"Syntax parse failure: {e}"

        return True, None

    def verify_l1(self, patch_diff: str, acceptance_tests: Optional[List[str]] = None) -> Tuple[bool, Optional[str]]:
        """L1 check: secret scan on diff + test-integrity guard against `assert True` / assertion deletion."""
        _, redactions = redact_text(patch_diff)
        if any("KEY" in r or "PRIVATE" in r or "SECRET" in r for r in redactions):
            return False, f"Diff contains potential leaked secrets: {redactions}"

        # Reject patches that delete assertions in unified diff
        removed_asserts = sum(
            1 for ln in patch_diff.splitlines()
            if ln.startswith("-") and not ln.startswith("---") and "assert " in ln
        )
        added_asserts = sum(
            1 for ln in patch_diff.splitlines()
            if ln.startswith("+") and not ln.startswith("+++") and "assert " in ln
        )
        if removed_asserts > added_asserts:
            return False, f"Diff removes assertions ({removed_asserts} removed > {added_asserts} added)."

        if acceptance_tests:
            for t in acceptance_tests:
                if "def " in t or "assert " in t:
                    ok, err = check_test_integrity(t)
                    if not ok:
                        return False, err

        return True, None

    def verify_l2(self, patch_code: str, acceptance_tests: List[str]) -> Tuple[bool, Optional[str]]:
        """L2 check: fail-closed execution of approved contract tests."""
        if not acceptance_tests:
            return False, "No acceptance tests provided (fail closed)."
        for t in acceptance_tests:
            passed = self.test_runner(patch_code, t)
            if not passed:
                return False, f"Failed acceptance test: {t[:80]}"
        return True, None

    def verify_candidate(
        self,
        cand_id: str,
        patch_code: str,
        patch_diff: str,
        touched_files: List[str],
        write_set: List[str],
        acceptance_tests: List[str],
    ) -> VerificationResult:
        l0, l0_err = self.verify_l0(patch_diff, touched_files, write_set, patch_code=patch_code)
        if not l0:
            return VerificationResult(
                cand_id=cand_id,
                l0_passed=False,
                l1_passed=False,
                l2_passed=False,
                cross_exam_pass_rate=0.0,
                error_message=l0_err,
                touches_out_of_bounds=True,
            )

        l1, l1_err = self.verify_l1(patch_diff, acceptance_tests=acceptance_tests)
        if not l1:
            return VerificationResult(
                cand_id=cand_id,
                l0_passed=True,
                l1_passed=False,
                l2_passed=False,
                cross_exam_pass_rate=0.0,
                error_message=l1_err,
                secrets_found_in_diff=("secrets" in (l1_err or "").lower()),
            )

        l2, l2_err = self.verify_l2(patch_code, acceptance_tests)
        return VerificationResult(
            cand_id=cand_id,
            l0_passed=True,
            l1_passed=True,
            l2_passed=l2,
            cross_exam_pass_rate=0.0,
            error_message=l2_err,
        )
