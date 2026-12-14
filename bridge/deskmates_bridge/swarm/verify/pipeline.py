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

    def __init__(self, use_docker: bool = False, timeout_s: float = 15.0, warm_pool: bool = True) -> None:
        self.use_docker = use_docker
        self.timeout_s = timeout_s
        self.warm_pool = warm_pool
        self._docker_ready: Optional[bool] = None

    def _docker_available(self) -> bool:
        if not self.use_docker or not shutil.which("docker"):
            return False
        if self._docker_ready is not None:
            return self._docker_ready
        try:
            probe = subprocess.run(["docker", "info"], capture_output=True, text=True, timeout=3.0, check=False)
            self._docker_ready = (probe.returncode == 0)
        except Exception:
            self._docker_ready = False
        return self._docker_ready

    def __call__(self, candidate_code: str, test_code: str) -> bool:
        matrix = self.run_batch([candidate_code], [test_code])
        return bool(matrix and matrix[0] and matrix[0][0])

    def run_batch(self, code_variants: List[str], test_codes: List[str]) -> List[List[bool]]:
        """
        Evaluate a matrix of `code_variants x test_codes` inside ONE isolated subprocess
        (or Docker container when `use_docker=True`), avoiding O(V * T) cold pytest spawns.
        """
        if not code_variants or not test_codes:
            return [[False for _ in test_codes] for _ in code_variants]

        import json as _json

        batch_script = """
import contextlib
import json
import sys
import types
from pathlib import Path

try:
    import pytest
except Exception:
    class _RaisesCtx:
        def __init__(self, exc_type):
            self.exc_type = exc_type
        def __enter__(self):
            return self
        def __exit__(self, et, ev, tb):
            return et is not None and issubclass(et, self.exc_type)
    class _PytestStub:
        @staticmethod
        def raises(exc_type):
            return _RaisesCtx(exc_type)
        @staticmethod
        def approx(val, rel=1e-6):
            return val
    pytest = _PytestStub()

payload = json.loads(Path("batch_input.json").read_text(encoding="utf-8"))
variants = payload["variants"]
tests = payload["tests"]
results = []

for v_code in variants:
    v_row = []
    mod = types.ModuleType("candidate")
    mod.__dict__["__name__"] = "candidate"
    compile_ok = True
    try:
        exec(compile(v_code, "candidate.py", "exec"), mod.__dict__)
    except Exception:
        compile_ok = False
    if not compile_ok:
        results.append([False] * len(tests))
        continue

    sys.modules["candidate"] = mod
    for t_code in tests:
        passed = False
        try:
            ns = dict(mod.__dict__)
            ns["pytest"] = pytest
            exec(compile(t_code, "test_candidate.py", "exec"), ns)
            test_fns = [fn for name, fn in ns.items() if name.startswith("test_") and callable(fn)]
            if test_fns:
                for fn in test_fns:
                    fn()
            passed = True
        except Exception:
            passed = False
        v_row.append(passed)
    results.append(v_row)

Path("batch_output.json").write_text(json.dumps(results), encoding="utf-8")
"""
        with tempfile.TemporaryDirectory(prefix="rg_verify_") as tmp:
            work = Path(tmp)
            (work / "batch_input.json").write_text(
                _json.dumps({"variants": code_variants, "tests": test_codes}),
                encoding="utf-8",
            )
            (work / "_batch_runner.py").write_text(batch_script, encoding="utf-8")

            if self._docker_available():
                warm_name = "rg_verify_warm"
                if self.warm_pool:
                    inspect = subprocess.run(
                        ["docker", "inspect", "-f", "{{.State.Running}}", warm_name],
                        capture_output=True, text=True, timeout=3.0, check=False,
                    )
                    if inspect.returncode == 0 and inspect.stdout.strip() == "true":
                        remote_dir = f"/work/{work.name}"
                        subprocess.run(["docker", "exec", warm_name, "mkdir", "-p", remote_dir], capture_output=True, check=False)
                        subprocess.run(["docker", "cp", f"{work}/batch_input.json", f"{warm_name}:{remote_dir}/batch_input.json"], capture_output=True, check=False)
                        subprocess.run(["docker", "cp", f"{work}/_batch_runner.py", f"{warm_name}:{remote_dir}/_batch_runner.py"], capture_output=True, check=False)
                        cmd = ["docker", "exec", "-w", remote_dir, warm_name, "python", "_batch_runner.py"]
                        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=max(self.timeout_s, float(len(code_variants) * 2 + 5)), check=False)
                        subprocess.run(["docker", "cp", f"{warm_name}:{remote_dir}/batch_output.json", f"{work}/batch_output.json"], capture_output=True, check=False)
                        subprocess.run(["docker", "exec", warm_name, "rm", "-rf", remote_dir], capture_output=True, check=False)
                        out_file = work / "batch_output.json"
                        if proc.returncode == 0 and out_file.is_file():
                            parsed = _json.loads(out_file.read_text(encoding="utf-8"))
                            if isinstance(parsed, list) and len(parsed) == len(code_variants):
                                return [[bool(x) for x in row] for row in parsed]
                # Container-scoped tmpfs mount for isolated verification
                container_tmp = "/tmp"  # nosec B108
                cmd = [
                    "docker", "run", "--rm", "--network", "none",
                    "--tmpfs", container_tmp,
                    "-v", f"{work}:/work:rw", "-w", "/work",
                    "python:3.11-slim", "python", "_batch_runner.py",
                ]
            else:
                cmd = [sys.executable, "_batch_runner.py"]

            try:
                proc = subprocess.run(
                    cmd,
                    cwd=work,
                    capture_output=True,
                    text=True,
                    timeout=max(self.timeout_s, float(len(code_variants) * 2 + 5)),
                    check=False,
                )
                out_file = work / "batch_output.json"
                if proc.returncode == 0 and out_file.is_file():
                    parsed = _json.loads(out_file.read_text(encoding="utf-8"))
                    if isinstance(parsed, list) and len(parsed) == len(code_variants):
                        return [[bool(x) for x in row] for row in parsed]
            except Exception:
                pass
            return [[False for _ in test_codes] for _ in code_variants]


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
        repo_root: Optional[Path] = None,
    ) -> Tuple[bool, Optional[str]]:
        """L0 check: write-set containment, multi-language syntax check, and optional git apply --check (WP-13)."""
        import json as _json
        import yaml as _yaml

        for f in touched_files:
            if f not in write_set:
                return False, f"File {f} is not in approved write-set {write_set}"

        def _extract_code() -> str:
            if patch_code is not None:
                return patch_code
            added = [
                line[1:]
                for line in patch_diff.splitlines()
                if line.startswith("+") and not line.startswith("+++")
            ]
            return "\n".join(added)

        code_to_parse = _extract_code()

        for f in touched_files:
            if f.endswith(".py"):
                try:
                    ast.parse(code_to_parse)
                except SyntaxError as e:
                    return False, f"Syntax parse failure: {e}"
            elif f.endswith(".json") and patch_code is not None:
                try:
                    _json.loads(code_to_parse)
                except Exception as e:
                    return False, f"JSON parse failure in {f}: {e}"
            elif f.endswith((".yml", ".yaml")) and patch_code is not None:
                try:
                    _yaml.safe_load(code_to_parse)
                except Exception as e:
                    return False, f"YAML parse failure in {f}: {e}"
            elif f.endswith((".js", ".mjs", ".cjs")) and patch_code is not None:
                if shutil.which("node"):
                    with tempfile.TemporaryDirectory(prefix="rg_l0_js_") as tmp:
                        jf = Path(tmp) / Path(f).name
                        jf.write_text(code_to_parse, encoding="utf-8")
                        proc = subprocess.run(["node", "--check", str(jf)], capture_output=True, text=True, check=False)
                        if proc.returncode != 0:
                            return False, f"JS syntax failure in {f}: {(proc.stderr or proc.stdout).strip()[:200]}"
            elif f.endswith((".ts", ".tsx")) and patch_code is not None:
                # Lightweight balanced-delimiter check when full project tsconfig isn't isolated
                opens = {"(": ")", "{": "}", "[": "]"}
                closes = {")": "(", "}": "{", "]": "["}
                stack: List[str] = []
                in_str: Optional[str] = None
                escaped = False
                for ch in code_to_parse:
                    if in_str:
                        if escaped:
                            escaped = False
                        elif ch == "\\":
                            escaped = True
                        elif ch == in_str:
                            in_str = None
                        continue
                    if ch in ('"', "'", "`"):
                        in_str = ch
                    elif ch in opens:
                        stack.append(ch)
                    elif ch in closes:
                        if not stack or stack[-1] != closes[ch]:
                            return False, f"TypeScript delimiter mismatch in {f}"
                        stack.pop()
                if stack:
                    return False, f"TypeScript unclosed delimiter in {f}"

        if repo_root is not None and patch_diff.strip() and "@@" in patch_diff and (repo_root / ".git").exists():
            with tempfile.TemporaryDirectory(prefix="rg_l0_patch_") as tmp:
                pf = Path(tmp) / "cand.diff"
                pf.write_text(patch_diff, encoding="utf-8")
                proc = subprocess.run(
                    ["git", "apply", "--check", str(pf)],
                    cwd=repo_root,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                if proc.returncode != 0:
                    return False, f"git apply --check failed: {(proc.stderr or proc.stdout).strip()[:200]}"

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

    def verify_workspace(self, files_map: dict[str, str], acceptance_tests: List[str]) -> Tuple[bool, Optional[str]]:
        """Verify a multi-file Python/TS workspace: L0+L1 per file, plus L2 across combined Python modules."""
        if not files_map:
            return False, "No files to verify"
        for fn, src in files_map.items():
            l0_ok, l0_err = self.verify_l0("", [fn], [fn], patch_code=src)
            if not l0_ok:
                return False, l0_err
            l1_ok, l1_err = self.verify_l1("\n".join(f"+{ln}" for ln in src.splitlines()), acceptance_tests=acceptance_tests)
            if not l1_ok:
                return False, l1_err
        py_sources = [src for fn, src in files_map.items() if fn.endswith(".py")]
        if py_sources and acceptance_tests:
            combined_py = "\n\n".join(py_sources)
            return self.verify_l2(combined_py, acceptance_tests)
        return True, None
