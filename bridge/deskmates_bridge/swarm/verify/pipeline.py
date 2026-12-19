"""
L0..L3 Verification Pipeline for candidate patches (WP-13 / H3, H4).
- L0: Real AST syntax check, write-set scope check, diff sanity.
- L1: Secret scan + test-integrity guard (blocks trivial `assert True` & deleted assertions).
- L2: Sandboxed contract test execution (fail-closed if no runner configured!).
"""
from __future__ import annotations

import ast
import json
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from ..privacy.policy_engine import PolicyEngine
from ..privacy.redact import redact_text


def _check_balanced_braces(src: str) -> bool:
    """Lightweight brace/bracket/paren balance check for JS/TS snippets."""
    pairs = {"(": ")", "[": "]", "{": "}"}
    closing = {")": "(", "]": "[", "}": "{"}
    stack: List[str] = []
    i = 0
    n = len(src)
    in_str: Optional[str] = None
    in_line_comment = False
    in_block_comment = False
    while i < n:
        ch = src[i]
        nxt = src[i + 1] if i + 1 < n else ""
        if in_line_comment:
            if ch == "\n":
                in_line_comment = False
        elif in_block_comment:
            if ch == "*" and nxt == "/":
                in_block_comment = False
                i += 1
        elif in_str:
            if ch == "\\":
                i += 1
            elif ch == in_str:
                in_str = None
        else:
            if ch == "/" and nxt == "/":
                in_line_comment = True
                i += 1
            elif ch == "/" and nxt == "*":
                in_block_comment = True
                i += 1
            elif ch in ("'", '"', "`"):
                in_str = ch
            elif ch in pairs:
                stack.append(ch)
            elif ch in closing:
                if not stack or stack[-1] != closing[ch]:
                    return False
                stack.pop()
        i += 1
    return len(stack) == 0 and in_str is None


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


_SCRUB_ENV_KEYS = (
    "GROQ_API_KEY", "OPENROUTER_API_KEY", "NVIDIA_API_KEY",
    "GEMINI_API_KEY", "GOOGLE_AI_STUDIO_API_KEY", "GO_API_KEY",
    "MISTRAL_API_KEY", "CEREBRAS_API_KEY", "DEEPSEEK_API_KEY",
    "BRIDGE_TOKEN", "DESKMATES_BRIDGE_TOKEN", "GITHUB_TOKEN", "GH_TOKEN", "AWS_SECRET_ACCESS_KEY",
)


@dataclass
class SandboxLimits:
    timeout_s: float = 15.0
    max_memory_mb: int = 512
    scrub_env: bool = True


def build_sandboxed_env(extra_pythonpath: Optional[Path] = None, *, scrub_env: bool = True) -> Dict[str, str]:
    """Build an isolated child environment stripping provider API keys and bridge secrets (WP-17)."""
    env = dict(os.environ)
    if scrub_env:
        for k in list(env.keys()):
            if (
                k in _SCRUB_ENV_KEYS
                or k.endswith("_API_KEY")
                or k.endswith("_SECRET")
                or k.endswith("_TOKEN")
                or k.endswith("_PRIVATE_KEY")
                or k.endswith("_PRIVATE_KEY_PATH")
                or k.startswith("FIREBASE_")
                or k.startswith("GITHUB_")
            ):
                env.pop(k, None)
    if extra_pythonpath is not None:
        existing = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = f"{extra_pythonpath}{os.pathsep}{existing}" if existing else str(extra_pythonpath)
    return env


def _posix_rlimit_preexec(max_memory_mb: int, timeout_s: float):
    """Apply RLIMIT_AS and RLIMIT_CPU on POSIX hosts when resource module is available."""
    try:
        import resource  # type: ignore
    except ImportError:
        return None

    def _apply() -> None:
        mem_bytes = max(64, int(max_memory_mb)) * 1024 * 1024
        try:
            resource.setrlimit(resource.RLIMIT_AS, (mem_bytes, mem_bytes))
        except Exception:
            pass
        try:
            cpu_s = max(5, int(timeout_s) + 2)
            resource.setrlimit(resource.RLIMIT_CPU, (cpu_s, cpu_s))
        except Exception:
            pass

    return _apply


class SandboxedTestRunner:
    """Executes Python/JS/TS code + tests in an isolated temp dir with scrubbed env & resource caps (WP-17)."""

    def __init__(
        self,
        use_docker: bool = False,
        timeout_s: float = 15.0,
        limits: Optional[SandboxLimits] = None,
        warm_pool: bool = True,
    ) -> None:
        self.use_docker = use_docker
        self.limits = limits or SandboxLimits(timeout_s=timeout_s)
        self.timeout_s = self.limits.timeout_s
        self.warm_pool = warm_pool
        self._docker_ready: Optional[bool] = None

    def _docker_available(self) -> bool:
        if not self.use_docker or not shutil.which("docker"):
            return False
        if self._docker_ready is not None:
            return self._docker_ready
        try:
            probe = subprocess.run(
                ["docker", "info"],
                capture_output=True,
                text=True,
                timeout=3.0,
                check=False,
            )
            self._docker_ready = probe.returncode == 0
        except Exception:
            self._docker_ready = False
        return self._docker_ready

    def __call__(self, candidate_code: str, test_code: str) -> bool:
        matrix = self.run_batch([candidate_code], [test_code])
        return bool(matrix and matrix[0] and matrix[0][0])

    def run_batch(self, code_variants: List[str], test_codes: List[str]) -> List[List[bool]]:
        """Evaluate a candidate/test matrix in one isolated process."""
        if not code_variants or not test_codes:
            return [[False for _ in test_codes] for _ in code_variants]

        import json as _json

        batch_script = """
import json
import os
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
        def approx(value, rel=1e-6):
            return value
    pytest = _PytestStub()

input_dir = Path(os.environ.get("RG_BATCH_INPUT", "."))
output_dir = Path(os.environ.get("RG_BATCH_OUTPUT", "."))
payload = json.loads((input_dir / "batch_input.json").read_text(encoding="utf-8"))
results = []
for variant in payload["variants"]:
    module = types.ModuleType("candidate")
    try:
        exec(compile(variant, "candidate.py", "exec"), module.__dict__)
    except Exception:
        results.append([False] * len(payload["tests"]))
        continue
    sys.modules["candidate"] = module
    row = []
    for source in payload["tests"]:
        namespace = dict(module.__dict__)
        namespace["pytest"] = pytest
        try:
            exec(compile(source, "test_candidate.py", "exec"), namespace)
            tests = [fn for name, fn in namespace.items() if name.startswith("test_") and callable(fn)]
            if not tests:
                row.append(False)
                continue
            for test in tests:
                test()
            row.append(True)
        except Exception:
            row.append(False)
    results.append(row)
(output_dir / "batch_output.json").write_text(json.dumps(results), encoding="utf-8")
"""
        with tempfile.TemporaryDirectory(prefix="rg_verify_") as tmp:
            work = Path(tmp)
            output_dir = work / "output"
            output_dir.mkdir()
            (work / "batch_input.json").write_text(
                _json.dumps({"variants": code_variants, "tests": test_codes}),
                encoding="utf-8",
            )
            (work / "_batch_runner.py").write_text(batch_script, encoding="utf-8")
            use_docker = self._docker_available()
            if use_docker:
                container_tmp = "/tmp"  # nosec B108
                cmd = [
                    "docker", "run", "--rm", "--network", "none", "--read-only",
                    "--tmpfs", container_tmp, "--memory", f"{self.limits.max_memory_mb}m",
                    "--pids-limit", "64",
                    "-v", f"{work}:/input:ro", "-v", f"{output_dir}:/output:rw",
                    "-w", "/output", "python:3.11-slim", "python", "/input/_batch_runner.py",
                ]
                env = None
                preexec_fn = None
            else:
                cmd = [sys.executable, "_batch_runner.py"]
                env = build_sandboxed_env(work, scrub_env=self.limits.scrub_env)
                env["RG_BATCH_INPUT"] = str(work)
                env["RG_BATCH_OUTPUT"] = str(output_dir)
                preexec_fn = _posix_rlimit_preexec(self.limits.max_memory_mb, self.timeout_s)

            try:
                proc = subprocess.run(
                    cmd,
                    cwd=work,
                    env=env,
                    preexec_fn=preexec_fn,
                    capture_output=True,
                    text=True,
                    timeout=max(self.timeout_s, float(len(code_variants) * 2 + 5)),
                    check=False,
                )
                out_file = output_dir / "batch_output.json"
                if proc.returncode == 0 and out_file.is_file():
                    parsed = _json.loads(out_file.read_text(encoding="utf-8"))
                    if isinstance(parsed, list) and len(parsed) == len(code_variants):
                        return [[bool(value) for value in row] for row in parsed]
            except Exception:
                pass
        return [[False for _ in test_codes] for _ in code_variants]

    def verify_git_diff_in_worktree(self, repo_root: Path, patch_diff: str) -> Tuple[bool, str]:
        """Validate a multi-file unified diff using `git apply --check` inside a scratch git worktree."""
        if not patch_diff.strip():
            return False, "Empty patch diff"
        if not (repo_root / ".git").exists() or not shutil.which("git"):
            return True, "Skipped git worktree check (not a git repo or git unavailable)"
        tmp_dir = Path(tempfile.mkdtemp(prefix="rg_wt_"))
        try:
            add_proc = subprocess.run(
                ["git", "worktree", "add", "--detach", str(tmp_dir), "HEAD"],
                cwd=repo_root,
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            if add_proc.returncode != 0:
                return False, f"git worktree add failed: {add_proc.stderr.strip()}"
            chk = subprocess.run(
                ["git", "apply", "--check", "-"],
                cwd=tmp_dir,
                input=patch_diff,
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            if chk.returncode != 0:
                return False, f"git apply --check failed: {chk.stderr.strip()}"
            return True, "git apply --check passed"
        except Exception as exc:
            return False, f"git worktree verification error: {exc}"
        finally:
            if shutil.which("git"):
                subprocess.run(
                    ["git", "worktree", "remove", "--force", str(tmp_dir)],
                    cwd=repo_root,
                    capture_output=True,
                    text=True,
                    timeout=10,
                    check=False,
                )
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def run_multilang_checks(
        self,
        files: Dict[str, str],
        workspace: Optional[Path] = None,
    ) -> Tuple[bool, str]:
        """Run Python AST/pytest and JS/TS checks (node --check, tsc --noEmit, vitest) on a workspace."""
        issues: List[str] = []
        outputs: List[str] = []

        # 1. Python AST + pytest
        py_files = [p for p in files if p.endswith(".py")]
        for rel in py_files:
            try:
                ast.parse(files[rel], filename=rel)
            except SyntaxError as exc:
                issues.append(f"SyntaxError in {rel}:{exc.lineno}: {exc.msg}")

        py_tests = [
            p for p in py_files
            if Path(p).name.startswith("test_") or Path(p).name.endswith("_test.py")
        ]
        if py_tests and workspace and not issues:
            py_timeout = max(20.0, self.timeout_s)
            try:
                proc = subprocess.run(
                    [sys.executable, "-m", "pytest", "-q", "--tb=short"],
                    cwd=workspace,
                    env=build_sandboxed_env(workspace, scrub_env=self.limits.scrub_env),
                    preexec_fn=_posix_rlimit_preexec(self.limits.max_memory_mb, py_timeout),
                    capture_output=True,
                    text=True,
                    timeout=py_timeout,
                    check=False,
                )
                out = "\n".join(x for x in (proc.stdout.strip(), proc.stderr.strip()) if x)
                if out:
                    outputs.append(out)
                if proc.returncode != 0:
                    issues.append(f"pytest failed:\n{out}")
            except subprocess.TimeoutExpired:
                issues.append(f"pytest timed out after {py_timeout:.1f}s (check for infinite loops, deadlocks, or blocking input())")

        # 2. JS/TS checks
        js_files = [p for p in files if p.endswith((".js", ".mjs", ".cjs"))]
        ts_files = [p for p in files if p.endswith((".ts", ".tsx"))]
        if js_files and workspace and shutil.which("node"):
            for rel in js_files:
                target = workspace / rel
                if target.is_file():
                    try:
                        proc = subprocess.run(
                            ["node", "--check", str(target)],
                            cwd=workspace,
                            capture_output=True,
                            text=True,
                            timeout=10,
                            check=False,
                        )
                        if proc.returncode != 0:
                            issues.append(f"node --check failed for {rel}: {proc.stderr.strip()}")
                    except subprocess.TimeoutExpired:
                        issues.append(f"node --check timed out for {rel}")

        if ts_files and workspace:
            has_tsconfig = (workspace / "tsconfig.json").is_file()
            npx_bin = shutil.which("npx")
            if has_tsconfig and npx_bin:
                try:
                    proc = subprocess.run(
                        [npx_bin, "--no-install", "tsc", "--noEmit"],
                        cwd=workspace,
                        capture_output=True,
                        text=True,
                        timeout=max(25.0, self.timeout_s),
                        check=False,
                    )
                    if proc.returncode != 0:
                        issues.append(f"tsc --noEmit failed:\n{proc.stdout.strip() or proc.stderr.strip()}")
                    else:
                        outputs.append("tsc --noEmit passed")
                except subprocess.TimeoutExpired:
                    issues.append("tsc --noEmit timed out")
            has_vitest = any(p.endswith((".test.ts", ".test.tsx", ".spec.ts")) for p in ts_files)
            if has_vitest and npx_bin and (workspace / "node_modules").is_dir():
                try:
                    proc = subprocess.run(
                        [npx_bin, "--no-install", "vitest", "run"],
                        cwd=workspace,
                        capture_output=True,
                        text=True,
                        timeout=max(30.0, self.timeout_s),
                        check=False,
                    )
                    if proc.returncode != 0:
                        issues.append(f"vitest failed:\n{proc.stdout.strip() or proc.stderr.strip()}")
                    else:
                        outputs.append("vitest passed")
                except subprocess.TimeoutExpired:
                    issues.append("vitest run timed out")

        return len(issues) == 0, ("\n".join(issues) if issues else ("\n".join(outputs) or "Checks passed"))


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
    def __init__(
        self,
        test_runner: Optional[Callable[[str, str], bool]] = None,
        policy_engine: Optional[PolicyEngine] = None,
    ) -> None:
        self.test_runner = test_runner or fail_closed_test_runner
        self.policy_engine = policy_engine or PolicyEngine()

    def verify_l0(
        self,
        patch_diff: str,
        touched_files: List[str],
        write_set: List[str],
        patch_code: Optional[str] = None,
        repo_root: Optional[Path] = None,
    ) -> Tuple[bool, Optional[str]]:
        """L0 check: protected paths, write-set containment, syntax, and diff checks."""
        for f in touched_files:
            if self.policy_engine.is_protected_path(f):
                return False, f"File {f} is protected by policy (WP-19)"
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

        if any(f.endswith(".json") for f in touched_files) and patch_code is not None:
            try:
                json.loads(patch_code)
            except Exception as e:
                return False, f"JSON parse failure: {e}"

        if any(f.endswith((".yml", ".yaml")) for f in touched_files) and patch_code is not None:
            try:
                import yaml
                yaml.safe_load(patch_code)
            except Exception as e:
                return False, f"YAML parse failure: {e}"

        if any(f.endswith((".ts", ".tsx", ".js", ".jsx")) for f in touched_files):
            src = patch_code if patch_code is not None else "\n".join(
                line[1:] for line in patch_diff.splitlines()
                if line.startswith("+") and not line.startswith("+++")
            )
            if not _check_balanced_braces(src):
                return False, "Unbalanced braces/brackets/parens in JS/TS source"

        if repo_root is not None and patch_diff.strip() and "@@" in patch_diff and (repo_root / ".git").exists():
            with tempfile.TemporaryDirectory(prefix="rg_l0_patch_") as tmp:
                patch_file = Path(tmp) / "candidate.diff"
                patch_file.write_text(patch_diff, encoding="utf-8")
                proc = subprocess.run(
                    ["git", "apply", "--check", str(patch_file)],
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

    def verify_workspace(self, files_map: Dict[str, str], acceptance_tests: List[str]) -> Tuple[bool, Optional[str]]:
        """Verify generated workspace files before running approved contract tests."""
        if not files_map:
            return False, "No files to verify"
        for filename, source in files_map.items():
            l0_ok, l0_err = self.verify_l0("", [filename], [filename], patch_code=source)
            if not l0_ok:
                return False, l0_err
            l1_ok, l1_err = self.verify_l1(
                "\n".join(f"+{line}" for line in source.splitlines()),
                acceptance_tests=acceptance_tests,
            )
            if not l1_ok:
                return False, l1_err
        if acceptance_tests:
            python_sources = [source for name, source in files_map.items() if name.endswith(".py")]
            if python_sources:
                return self.verify_l2("\n\n".join(python_sources), acceptance_tests)
            return False, "Python acceptance tests cannot run without Python source files."
        return True, None
