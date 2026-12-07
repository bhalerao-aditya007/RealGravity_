import json
import pytest
from deskmates_bridge.swarm.controller import SwarmController, classify_swarm_worthiness
from deskmates_bridge.swarm.scheduler.planner_capacity import CapacityBucket, CapacityMap
from deskmates_bridge.swarm.store.repo import SwarmRepository


def _fast_capacity() -> CapacityMap:
    cmap = CapacityMap()
    for p in ("groq", "nvidia", "openrouter", "go"):
        cmap.add_bucket(CapacityBucket(provider=p, model=f"{p}/fast", quota_group=f"{p}:free", rpm=600, tpm=500000))
    return cmap


async def _mock_llm_caller(req: dict, **kwargs):
    msgs = " ".join(str(m.get("content", "")) for m in req.get("messages", []))
    role = str(req.get("role", ""))
    agent_id = str(req.get("agent_id", "seat"))
    if "failure mode" in msgs.lower() or "premortem" in msgs.lower():
        return {"content": json.dumps({"reason": f"Failure check by {agent_id}", "severity": "high", "likelihood": 0.7, "detectability": 0.6}), "tokens_in": 40, "tokens_out": 30}
    if "blind independent proposal" in msgs.lower():
        return {"content": json.dumps({"title": f"{agent_id} Modular Pipeline", "approach": f"Validated typed approach from {agent_id} covering edge cases.", "assumptions": ["Typed input"], "risks": ["Timeout"], "confidence": 0.85}), "tokens_in": 60, "tokens_out": 40}
    if "critiquing" in msgs.lower():
        return {"content": json.dumps({"objection": f"Check boundary validation in {agent_id}", "severity": "medium", "evidence": "Unit contract check", "fix": "Add explicit guard"}), "tokens_in": 50, "tokens_out": 30}
    if role == "judge" or "rank top clusters" in msgs.lower():
        return {"content": json.dumps({"ranking": ["cluster_1"], "confidence": 0.9}), "tokens_in": 40, "tokens_out": 20}
    if role == "synthesizer":
        return {"content": json.dumps({"summary": "Unified validated approach addressing edge cases.", "resolved_objection_ids": []}), "tokens_in": 60, "tokens_out": 30}
    if role == "coder":
        code = "def validate_positive(x: int) -> int:\n    if x < 0:\n        raise ValueError('negative')\n    return x\n"
        return {"content": json.dumps({"code": code, "reason": "Implements validation utility"}), "tokens_in": 80, "tokens_out": 60}
    if role == "tester":
        tests = [
            "def test_valid():\n    assert validate_positive(5) == 5\n",
            "def test_negative_raises():\n    import pytest\n    with pytest.raises(ValueError):\n        validate_positive(-1)\n",
        ]
        return {"content": json.dumps({"tests": tests}), "tokens_in": 70, "tokens_out": 50}
    return {"content": "{}", "tokens_in": 10, "tokens_out": 10}


@pytest.mark.asyncio
async def test_controller_fails_closed_without_llm_caller():
    repo = SwarmRepository(":memory:")
    ctrl = SwarmController(run_id="run_no_llm", n=10, repo=repo)
    with pytest.raises(RuntimeError, match="llm_caller"):
        await ctrl.run_deliberation(goal="Design distributed cache")


@pytest.mark.asyncio
async def test_full_deliberative_flow_end_to_end():
    repo = SwarmRepository(":memory:")
    events_log = []
    ctrl = SwarmController(
        run_id="run_delib_1",
        n=10,
        task_kind="deliberative",
        privacy_mode="free_with_redaction",
        repo=repo,
        capacity_map=_fast_capacity(),
        llm_caller=_mock_llm_caller,
        on_event=lambda ev, data: events_log.append((ev, data)),
    )

    report = await ctrl.run_deliberation(
        goal="Design high-throughput event processing architecture",
        constraints=["Zero data loss", "Sub-10ms p99"],
    )

    assert ctrl.state == "DONE"
    assert report["run_id"] == "run_delib_1"
    assert "synthesis" in report
    assert "tally" in report
    assert report["verifiability_badge"] == "partial"

    emitted_types = [e[0] for e in events_log]
    for ev_name in (
        "swarm.run_started", "swarm.agent_joined", "swarm.phase", "swarm.frame",
        "swarm.proposal", "swarm.cluster", "swarm.critique", "swarm.vote",
        "swarm.tally", "swarm.synthesis", "swarm.report_ready", "result.final",
    ):
        assert ev_name in emitted_types

    joined_with_meta = [p for ev, p in events_log if ev == "swarm.agent_joined"]
    assert all("role_meta" in p for p in joined_with_meta)


@pytest.mark.asyncio
async def test_full_build_flow_end_to_end(tmp_path):
    (tmp_path / "validation.py").write_text("def validate_positive(x: int) -> int:\n    return x\n", encoding="utf-8")
    repo = SwarmRepository(":memory:")
    events_log = []
    ctrl = SwarmController(
        run_id="run_build_1",
        n=10,
        task_kind="build",
        privacy_mode="free_with_redaction",
        root_path=str(tmp_path),
        repo=repo,
        capacity_map=_fast_capacity(),
        llm_caller=_mock_llm_caller,
        on_event=lambda ev, data: events_log.append((ev, data)),
    )

    report = await ctrl.run_deliberation(
        goal="Implement data validation utilities",
    )

    assert ctrl.state == "DONE"
    assert "cell_patches" in report
    assert report["verified_cells"] >= 1, report["cell_patches"]
    assert report["verifiability_badge"] == "high"

    # Structured estimate in plan.review_requested (C16)
    review_evs = [p for ev, p in events_log if ev == "plan.review_requested"]
    assert review_evs and isinstance(review_evs[0]["estimate"], dict)
    assert "planned_calls" in review_evs[0]["estimate"]

    run_record = repo.get_run("run_build_1")
    assert run_record is not None
    assert run_record["state"] == "DONE"
    assert len(repo.get_proposals("run_build_1")) == 10
    assert len(repo.get_votes("run_build_1")) == 10


def test_classify_swarm_worthiness():
    trivial = classify_swarm_worthiness("Fix typo in README", "deliberative")
    assert trivial["worthy"] is False and trivial["recommended_n"] == 1
    complex_task = classify_swarm_worthiness("Design distributed auth migration protocol", "build")
    assert complex_task["worthy"] is True
