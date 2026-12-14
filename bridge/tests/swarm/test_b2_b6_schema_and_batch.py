import asyncio
import json
import time
import pytest
from pydantic import BaseModel, Field

from deskmates_bridge.swarm.verify.mutation import run_mutation_gate
from deskmates_bridge.swarm.verify.pipeline import SandboxedTestRunner
from deskmates_bridge.swarm.controller import SwarmController
from deskmates_bridge.swarm.scheduler.planner_capacity import CapacityBucket, CapacityMap
from deskmates_bridge.swarm.store.repo import SwarmRepository


class _SampleSchema(BaseModel):
    filename: str = Field(min_length=1)
    code: str = Field(min_length=1)


def test_sandboxed_batch_runner_evaluates_mutants_in_one_process():
    source_code = (
        "def add(a: int, b: int) -> int:\n"
        "    if a < 0:\n"
        "        return 0\n"
        "    return a + b\n"
    )
    weak_test = "def test_weak():\n    assert isinstance(add(1, 2), int)\n"
    strong_test = (
        "def test_strong():\n"
        "    assert add(2, 3) == 5\n"
        "    assert add(-1, 5) == 0\n"
    )
    runner = SandboxedTestRunner(use_docker=False, timeout_s=15.0)
    assert hasattr(runner, "run_batch")

    t0 = time.monotonic()
    gate = run_mutation_gate(
        source_code,
        [("t_weak", weak_test), ("t_strong", strong_test)],
        runner=runner,
        min_score=0.5,
        max_mutants=4,
    )
    elapsed = time.monotonic() - t0
    assert gate.total_mutants > 0
    assert "t_weak" in gate.quarantined_tests
    assert "t_strong" not in gate.quarantined_tests
    assert gate.killed_mutants > 0
    assert gate.passed is True
    # Batched execution should be much faster than 10 cold pytest spawns
    assert elapsed < 4.5, f"Batched mutation gate took too long: {elapsed:.2f}s"


@pytest.mark.asyncio
async def test_schema_guard_attaches_response_format_and_repairs_invalid_json():
    from deskmates_bridge.gateway.schema_guard import call_with_schema, json_schema_to_gbnf

    calls: list[dict] = []

    async def flaky_caller(req: dict):
        calls.append(req)
        if len(calls) == 1:
            return {"content": "Here is some broken non-json output ```foo", "tokens_in": 10, "tokens_out": 10}
        return {"content": json.dumps({"filename": "app.py", "code": "x = 1"}), "tokens_in": 12, "tokens_out": 8}

    parsed = await call_with_schema(
        flaky_caller,
        {"messages": [{"role": "user", "content": "Write app.py"}], "max_tokens": 200},
        _SampleSchema,
        max_repairs=1,
    )
    assert parsed.filename == "app.py"
    assert parsed.code == "x = 1"
    assert len(calls) == 2
    assert calls[0]["response_format"]["type"] == "json_schema"
    assert calls[0]["response_format"]["json_schema"]["strict"] is True

    gbnf = json_schema_to_gbnf(_SampleSchema)
    assert "root ::=" in gbnf and "filename" in gbnf and "code" in gbnf


@pytest.mark.asyncio
async def test_disjoint_build_cells_execute_concurrently(tmp_path):
    (tmp_path / "a.py").write_text("def fa():\n    return 1\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("def fb():\n    return 2\n", encoding="utf-8")

    active_coders = 0
    max_concurrent_coders = 0

    async def concurrent_caller(req: dict, **kwargs):
        nonlocal active_coders, max_concurrent_coders
        role = str(req.get("role", ""))
        msgs = " ".join(str(m.get("content", "")) for m in req.get("messages", []))
        if role == "coder":
            active_coders += 1
            max_concurrent_coders = max(max_concurrent_coders, active_coders)
            await asyncio.sleep(0.15)
            active_coders -= 1
            if "Target file: a.py" in msgs:
                return {"content": json.dumps({"code": "def fa():\n    return 10\n", "reason": "a"}), "tokens_in": 10, "tokens_out": 10}
            return {"content": json.dumps({"code": "def fb():\n    return 20\n", "reason": "b"}), "tokens_in": 10, "tokens_out": 10}
        if role == "tester":
            if "c_1" in msgs:
                return {"content": json.dumps({"tests": ["def test_a():\n    assert fa() == 10\n"]}), "tokens_in": 10, "tokens_out": 10}
            return {"content": json.dumps({"tests": ["def test_b():\n    assert fb() == 20\n"]}), "tokens_in": 10, "tokens_out": 10}
        return {"content": "{}", "tokens_in": 5, "tokens_out": 5}

    cmap = CapacityMap()
    cmap.add_bucket(CapacityBucket("groq", "m", "g", rpm=600, tpm=500000))
    ctrl = SwarmController(
        run_id="conc_build_1",
        n=4,
        task_kind="build",
        root_path=str(tmp_path),
        repo=SwarmRepository(":memory:"),
        capacity_map=cmap,
        llm_caller=concurrent_caller,
        auto_approve_plans=True,
    )
    ctrl.initialize(topic="Update a.py and b.py")
    await ctrl.run_build_phase("Update a.py and b.py", {"target_files": ["a.py", "b.py"]})
    assert max_concurrent_coders >= 2, f"Expected disjoint cells to run concurrently, max_concurrent={max_concurrent_coders}"
    assert ctrl.final_report["verified_cells"] == 2
