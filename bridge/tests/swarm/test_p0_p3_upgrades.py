"""Tests for P0-P3 architectural upgrades:
- P0: Wired deliberation-to-build `execution_brief` pipe (`planner.py`, `controller.py`, `assurance.py`)
- P0: Repo-wide visible pytest execution inside `SwarmController` (excluding `*hidden*`)
- P1: Raw fenced code / SEARCH-REPLACE parsing in `CoderAgent` (no JSON escaping required)
- P2: AST API skeleton + raw fenced Python primary path in `TesterAgent`
- P2: Expanded high-signal AST mutants in `mutation.py` (incl. `DropFinallyCleanup`)
- P2: `recommended_arm` complexity routing + `sycophancy.py` methodology note
- P3: Sandboxed `BashAgent` tool-use loop & `realgravity_swe.run_instance_with_realgravity`
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any, Dict, List

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from deskmates_bridge.gateway.complexity import assess_complexity
from deskmates_bridge.swarm.agents.bash_agent import BashAgent, _is_blocked_command, _parse_action
from deskmates_bridge.swarm.agents.coder import CoderAgent, extract_patch_from_response
from deskmates_bridge.swarm.agents.tester import TesterAgent, extract_ast_skeleton
from deskmates_bridge.swarm.blackboard import Blackboard
from deskmates_bridge.swarm.bus import MessageBus
from deskmates_bridge.swarm.controller import SwarmController, run_visible_tests
from deskmates_bridge.swarm.events import SwarmEventStream
from deskmates_bridge.swarm.planner import TaskPlanner, build_execution_brief
from deskmates_bridge.swarm.scheduler.planner_capacity import CapacityBucket, CapacityMap
from deskmates_bridge.swarm.store.repo import SwarmRepository
from deskmates_bridge.swarm.verify.mutation import generate_mutants


def test_execution_brief_and_planner_carry_deliberation_context(tmp_path: Path) -> None:
    (tmp_path / "cache.py").write_text("class Cache:\n    pass\n", encoding="utf-8")
    brief = build_execution_brief(
        {"synthesis_summary": "Use per-key threading.Event singleflight with generation guard."},
        premortem_risks=["Deadlock under nested lock", "Stale write overwrites invalidation"],
        critiques=[
            {
                "severity": "high",
                "objection": "Single RLock deadlocks during background refresh.",
                "counterexample": "refresh() waits on loader holding lock",
                "fix": "Release lock before running loader; clear inflight in finally.",
            },
            {"severity": "low", "objection": "Minor naming nit."},
        ],
        constraints=["Must be thread-safe", "Must be verifiable and modular"],
    )
    assert "singleflight" in brief["rendered"]
    assert "Deadlock under nested lock" in brief["rendered"]
    assert "Single RLock deadlocks" in brief["rendered"]
    assert "Minor naming nit" not in brief["rendered"]
    assert "Must be verifiable and modular" not in brief["rendered"]

    planner = TaskPlanner(tmp_path)
    cells = planner.plan_cells_from_synthesis(
        "r1",
        "Fix cache stampede",
        {"synthesis_summary": "Singleflight + SWR"},
        target_files=["cache.py"],
        premortem_risks=["Avoid deadlock"],
        critiques=[{"severity": "blocker", "objection": "Must clear inflight in finally"}],
    )
    assert len(cells) == 1
    assert "Singleflight + SWR" in cells[0].contract["execution_brief"]
    assert "Avoid deadlock" in cells[0].contract["invariants"]
    assert len(cells[0].contract["critiques"]) == 1


def test_coder_prefers_raw_fenced_and_search_replace_with_json_fallback() -> None:
    raw_py = "REASON: fix regex escaping\n```python\nimport re\nPAT = r'\\d+'\n```"
    code, reason = extract_patch_from_response(raw_py)
    assert "PAT = r'\\d+'" in code
    assert reason == "fix regex escaping"

    orig = "def add(a, b):\n    return a - b\n"
    sr = "REASON: use plus\n<<<SEARCH\n    return a - b\n===\n    return a + b\n>>>REPLACE"
    code2, reason2 = extract_patch_from_response(sr, orig)
    assert "return a + b" in code2
    assert reason2 == "use plus"

    js = '{"code": "def ok():\\n    return 1", "reason": "compat"}'
    code3, reason3 = extract_patch_from_response(js)
    assert "return 1" in code3
    assert reason3 == "compat"


def test_tester_ast_skeleton_and_raw_fenced_primary() -> None:
    src = (
        'MAX_SIZE = 10\n'
        'class StampedeCache:\n'
        '    """Thread-safe cache."""\n'
        '    def __init__(self, ttl: float = 1.0) -> None:\n'
        '        self.ttl = ttl\n'
        '    def get_or_load(self, key: str, loader) -> object:\n'
        '        return None\n'
    )
    skel = extract_ast_skeleton(src)
    assert "class StampedeCache:" in skel
    assert "def get_or_load(self, key: str, loader) -> object: ..." in skel
    assert "MAX_SIZE = ..." in skel

    seen_prompts: List[str] = []

    async def fake_llm(req: Dict[str, Any]) -> Dict[str, Any]:
        seen_prompts.append(str(req["messages"][1]["content"]))
        return {
            "content": "```python\ndef test_basic():\n    assert StampedeCache(ttl=1.0).ttl == 1.0\n```",
            "tokens_in": 10,
            "tokens_out": 20,
        }

    tester = TesterAgent("t1", "tester", "qa", "m", "nemotron", 0.2, MessageBus(), Blackboard(), SwarmEventStream("r"), fake_llm)
    tests = asyncio.run(
        tester.author_tests(
            cell_id="c_1",
            contract_spec={"write_set": ["cache.py"]},
            existing_code=src,
            goal="Prevent stampede",
            execution_brief="Avoid deadlock under nested lock",
            target_skeleton=skel,
        )
    )
    assert len(tests) == 1
    assert "def test_basic" in tests[0]
    assert "Avoid deadlock under nested lock" in seen_prompts[0]
    assert "Exact target module API skeleton" in seen_prompts[0]


def test_expanded_mutation_gate_generates_systems_mutants() -> None:
    src = (
        "def guard(x, y, ev):\n"
        "    try:\n"
        "        if x <= 10 and y is not None:\n"
        "            return x + 1\n"
        "        return 0\n"
        "    finally:\n"
        "        ev.set()\n"
    )
    mutants = generate_mutants(src, max_mutants=20, include_return_none=True)
    descs = {d for d, _ in mutants}
    assert "LtE->Lt" in descs
    assert "And->Or" in descs
    assert "IsNot->Is" in descs
    assert "Return->None" in descs
    assert "DropFinallyCleanup" in descs


def test_visible_tests_helper_excludes_hidden_tests(tmp_path: Path) -> None:
    (tmp_path / "math_mod.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
    (tmp_path / "test_visible.py").write_text("from math_mod import add\ndef test_add():\n    assert add(2, 3) == 5\n", encoding="utf-8")
    (tmp_path / "hidden_tests.py").write_text("assert False, 'must never run'\n", encoding="utf-8")
    (tmp_path / "test_hidden_eval.py").write_text("assert False, 'must never run'\n", encoding="utf-8")

    ok_bad, out_bad, found_bad = run_visible_tests(tmp_path, {"math_mod.py": "def add(a, b):\n    return a - b\n"})
    assert found_bad == ["test_visible.py"]
    assert ok_bad is False
    assert "AssertionError" in out_bad or "failed" in out_bad.lower()

    ok_good, _out_good, found_good = run_visible_tests(tmp_path, {"math_mod.py": "def add(a, b):\n    return a + b\n"})
    assert found_good == ["test_visible.py"]
    assert ok_good is True


def test_swarm_controller_wires_brief_and_gates_on_visible_tests(tmp_path: Path) -> None:
    (tmp_path / "calc.py").write_text("def add(a, b):\n    return 0\n", encoding="utf-8")
    (tmp_path / "test_calc.py").write_text("from calc import add\ndef test_add():\n    assert add(2, 3) == 5\n", encoding="utf-8")
    (tmp_path / "hidden_tests.py").write_text("assert False, 'must not leak'\n", encoding="utf-8")

    call_log: List[Dict[str, Any]] = []
    coder_calls = 0

    async def fake_llm(req: Dict[str, Any], **kwargs: Any) -> Dict[str, Any]:
        nonlocal coder_calls
        role = str(req.get("role") or "")
        user_msg = str(req["messages"][-1]["content"])
        call_log.append({"role": role, "user": user_msg})
        if role == "coder":
            coder_calls += 1
            if coder_calls == 1:
                # First attempt intentionally fails visible test so rework fires.
                return {"content": "REASON: initial\n```python\ndef add(a, b):\n    return a - b\n```", "tokens_in": 10, "tokens_out": 10}
            return {"content": "REASON: fix op\n```python\ndef add(a, b):\n    return a + b\n```", "tokens_in": 10, "tokens_out": 10}
        if role == "tester":
            # Intentionally emit overly-strict authored test to prove visible tests prevent FN verdict.
            return {
                "content": "```python\ndef test_overstrict():\n    assert add(2, 3) == 999\n```",
                "tokens_in": 10,
                "tokens_out": 10,
            }
        return {"content": "{}", "tokens_in": 5, "tokens_out": 5}

    db_path = tmp_path / "swarm.db"
    repo = SwarmRepository(str(db_path))
    cmap = CapacityMap()
    cmap.add_bucket(CapacityBucket(provider="fake", model="fake/m", quota_group="fake:1", rpm=600, tpm=500000))
    ctrl = SwarmController(
        run_id="run_wire_1",
        n=2,
        task_kind="build",
        root_path=str(tmp_path),
        repo=repo,
        capacity_map=cmap,
        llm_caller=fake_llm,
        target_files=["calc.py"],
        enable_verify=True,
        enable_mutation=False,
    )
    ctrl.initialize("Add two integers safely")
    ctrl.phase_engine.selected_premortem_failures = ["Wrong sign operator bug"]
    ctrl.phase_engine.critiques = [{"severity": "high", "objection": "Do not subtract a and b", "fix": "Use a + b"}]
    ctrl.final_report = {"run_id": "run_wire_1", "goal": "Add two integers safely"}

    rep = asyncio.run(
        ctrl.run_build_phase(
            "Add two integers safely",
            {"synthesis_summary": "Implement addition cleanly."},
        )
    )
    repo.conn.close()

    # Coder received the deliberation execution brief BEFORE writing code, and Tester ran AFTER Coder.
    roles_order = [c["role"] for c in call_log]
    assert roles_order[0] == "coder"
    assert "tester" in roles_order
    assert roles_order.index("coder") < roles_order.index("tester")
    assert "Implement addition cleanly." in call_log[0]["user"]
    assert "Wrong sign operator bug" in call_log[0]["user"]
    assert "Do not subtract a and b" in call_log[0]["user"]

    patch_info = rep["cell_patches"]["c_1"]
    assert patch_info["execution_brief_wired"] is True
    assert patch_info["visible_tests_found"] == ["test_calc.py"]
    assert patch_info["visible_tests_passed"] is True
    assert "return a + b" in patch_info["code"]
    # Assurance stays PASS on real visible tests, with overstrict authored test logged as advisory defeater.
    assert rep["assurance_verdict"] == "PASS"
    assert any(d["kind"] == "advisory_test_mismatch" for d in rep["assurance_defeaters"])


def test_bash_agent_safety_and_end_to_end_pytest_fix(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("ALLOW_HOST_SHELL", "1")
    assert _is_blocked_command("cat hidden_tests.py") is not None
    assert _is_blocked_command("rm -rf /") is not None
    assert _is_blocked_command("pytest -q") is None

    k, tgt, _ = _parse_action("READ: app.py")
    assert (k, tgt) == ("READ", "app.py")

    (tmp_path / "app.py").write_text("def double(n):\n    return n + 1\n", encoding="utf-8")
    (tmp_path / "test_app.py").write_text("from app import double\ndef test_double():\n    assert double(4) == 8\n", encoding="utf-8")
    (tmp_path / "hidden_tests.py").write_text("SECRET = 'nope'\n", encoding="utf-8")

    turns = [
        "READ: hidden_tests.py",
        "READ: ../outside.py",
        "EDIT: app.py\n<<<SEARCH\n    return n + 1\n===\n    return n * 2\n>>>REPLACE",
        "BASH: pytest -q test_app.py",
        "DONE",
    ]
    idx = 0
    obs_seen: List[str] = []

    async def fake_llm(req: Dict[str, Any]) -> Dict[str, Any]:
        nonlocal idx
        last = str(req["messages"][-1]["content"])
        obs_seen.append(last)
        out = turns[min(idx, len(turns) - 1)]
        idx += 1
        return {"content": out, "tokens_in": 5, "tokens_out": 5}

    agent = BashAgent(fake_llm, max_steps=6)
    updated, meta = asyncio.run(agent.solve("Fix double()", tmp_path))
    assert meta["finished"] is True
    assert "app.py" in updated
    assert "return n * 2" in updated["app.py"]
    assert any("[DENIED]" in o and "hidden" in o.lower() for o in obs_seen)
    assert any("[DENIED]" in o for o in obs_seen[2:3])
    assert any("exit_code=0" in o for o in obs_seen)


def test_complexity_router_recommends_arms() -> None:
    low = assess_complexity("Fix typo in readme", task_kind="build")
    med = assess_complexity("Refactor api pipeline with edge case handling", task_kind="build")
    high = assess_complexity(
        "Design distributed auth security migration with concurrency lock sandbox firewall verification",
        task_kind="build",
        target_files=["a.py", "b.py", "c.py"],
    )
    assert low.recommended_arm == "A0"
    assert med.recommended_arm == "E2-het-fast"
    assert high.recommended_arm == "E3-het"


def test_swe_adapter_and_sycophancy_methodology_note(tmp_path: Path) -> None:
    from bench.adapters.realgravity_swe import run_instance_with_realgravity
    from bench.analysis.sycophancy import analyze_logs

    (tmp_path / "mod.py").write_text("def inc(x):\n    return x\n", encoding="utf-8")

    turns = [
        "WRITE: mod.py\n```python\ndef inc(x):\n    return x + 1\n```",
        "DONE",
    ]
    i = 0

    async def fake_llm(_req: Dict[str, Any]) -> Dict[str, Any]:
        nonlocal i
        out = turns[min(i, len(turns) - 1)]
        i += 1
        return {"content": out}

    pred = asyncio.run(
        run_instance_with_realgravity(
            {"instance_id": "demo-1", "problem_statement": "Make inc add 1"},
            tmp_path,
            fake_llm,
        )
    )
    assert pred["instance_id"] == "demo-1"
    assert "+    return x + 1" in pred["model_patch"]

    rep = analyze_logs(run_ids=[])
    assert rep["primary_metric"] == "false_approval_on_fail"
    assert rep["e3_critic_seats"]["prompt_conditioned"] is True
    assert "Do NOT directly compare" in rep["methodology_note"]
