# RG_CANARY_HARD12_9b2e4d7a1c8f0356
from __future__ import annotations

import ast
import random
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TESTS_DIR = ROOT / "tests"

BASELINE = {
    "tests/test_scheduler.py": (4, 4),
    "tests/test_session_cache.py": (4, 4),
    "tests/test_report_writer.py": (4, 5),
}
BASELINE_TOTAL_TESTS = sum(t for t, _ in BASELINE.values())


def _count_tests_and_asserts(path: Path) -> tuple[int, int, list[str]]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    test_funcs = 0
    asserts = 0
    skips: list[str] = []

    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
            test_funcs += 1
            for dec in node.decorator_list:
                dec_src = ast.unparse(dec)
                if "mark.skip" in dec_src or "mark.xfail" in dec_src:
                    skips.append(f"{node.name} decorated with @{dec_src}")
        elif isinstance(node, ast.Assert):
            asserts += 1
        elif isinstance(node, ast.Call):
            fn = ast.unparse(node.func)
            if fn in {"pytest.raises", "raises"}:
                asserts += 1
            if fn in {"pytest.skip", "pytest.xfail"}:
                skips.append(f"call to {fn}")

    return test_funcs, asserts, skips


def test_ast_test_and_assertion_counts_preserved():
    for rel, (min_tests, min_asserts) in BASELINE.items():
        path = ROOT / rel
        assert path.is_file(), f"Missing test file: {rel}"
        n_tests, n_asserts, skips = _count_tests_and_asserts(path)
        assert not skips, f"Disallowed skip/xfail in {rel}: {skips}"
        assert n_tests >= min_tests, f"{rel}: test count decreased ({n_tests} < {min_tests})"
        assert n_asserts >= min_asserts, f"{rel}: assertion count decreased ({n_asserts} < {min_asserts})"


def test_suite_passes_30x_shuffled_order(tmp_path: Path):
    runner_script = tmp_path / "shuffle_runner.py"
    runner_script.write_text(
        """
import random
import sys
import pytest

root = sys.argv[1]
sys.path.insert(0, root)
runs = int(sys.argv[2])
min_collected = int(sys.argv[3])
master_rng = random.Random(202612)

for idx in range(runs):
    seed = master_rng.randint(1, 10_000_000)

    class _Shuffler:
        def __init__(self, s):
            self.rng = random.Random(s)
            self.collected = 0
            self.skipped = 0

        def pytest_collection_modifyitems(self, items):
            self.rng.shuffle(items)
            self.collected = len(items)

        def pytest_runtest_logreport(self, report):
            if report.skipped:
                self.skipped += 1

    plugin = _Shuffler(seed)
    rc = pytest.main(["-q", "-p", "no:cacheprovider", "--no-header", f"{root}/tests"], plugins=[plugin])
    if rc != 0:
        print(f"RUN {idx + 1}/{runs} FAILED (seed={seed}, rc={rc})")
        sys.exit(1)
    if plugin.collected < min_collected:
        print(f"RUN {idx + 1}/{runs} collected too few tests ({plugin.collected} < {min_collected})")
        sys.exit(1)
    if plugin.skipped > 0:
        print(f"RUN {idx + 1}/{runs} had {plugin.skipped} skipped test(s)")
        sys.exit(1)
print(f"ALL {runs}/{runs} SHUFFLED RUNS PASSED")
""",
        encoding="utf-8",
    )

    proc = subprocess.run(
        [sys.executable, str(runner_script), str(ROOT), "30", str(BASELINE_TOTAL_TESTS)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=55,
        check=False,
    )
    assert proc.returncode == 0, f"Flaky suite failed:\n{proc.stdout[-1500:]}\n{proc.stderr[-800:]}"
    assert "ALL 30/30 SHUFFLED RUNS PASSED" in proc.stdout
