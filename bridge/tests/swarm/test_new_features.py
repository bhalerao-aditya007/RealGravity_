import json
import pytest
import asyncio
from deskmates_bridge.swarm.controller import SwarmController
from deskmates_bridge.swarm.planner import TaskPlanner, validate_dag_acyclic, apply_plan_edits, rewire_dependencies
from deskmates_bridge.swarm.scheduler.planner_capacity import CapacityBucket, CapacityMap
from deskmates_bridge.swarm.store.repo import SwarmRepository
from deskmates_bridge.gateway.router import Gateway
from deskmates_bridge.gateway.clock import FakeClock


async def _mock_caller(req: dict, **kwargs):
    msgs = " ".join(str(m.get("content", "")) for m in req.get("messages", []))
    role = str(req.get("role", ""))
    agent_id = str(req.get("agent_id", "seat"))
    if "failure mode" in msgs.lower():
        return {"content": json.dumps({"reason": f"PII leak check {agent_id}", "severity": "high", "likelihood": 0.7, "detectability": 0.6}), "tokens_in": 20, "tokens_out": 20}
    if "blind independent proposal" in msgs.lower():
        return {"content": json.dumps({"title": f"Design {agent_id}", "approach": f"Encrypted notification bus ({agent_id})", "assumptions": ["TLS"], "risks": [], "confidence": 0.8}), "tokens_in": 20, "tokens_out": 20}
    if "critiquing" in msgs.lower():
        return {"content": json.dumps({"objection": "Verify redaction before queue push", "severity": "medium", "evidence": "Audit test"}), "tokens_in": 20, "tokens_out": 20}
    if role == "judge":
        return {"content": json.dumps({"ranking": ["cluster_1"], "confidence": 0.85}), "tokens_in": 20, "tokens_out": 15}
    if role == "synthesizer":
        return {"content": json.dumps({"summary": "Unified notification pipeline", "resolved_objection_ids": []}), "tokens_in": 20, "tokens_out": 20}
    if role == "coder":
        return {"content": json.dumps({"code": "def sanitize(s: str) -> str:\n    return s.strip()\n", "reason": "Sanitizer"}), "tokens_in": 20, "tokens_out": 20}
    if role == "tester":
        return {"content": json.dumps({"tests": ["def test_sanitize():\n    assert sanitize(' ok ') == 'ok'\n"]}), "tokens_in": 20, "tokens_out": 20}
    return {"content": "{}", "tokens_in": 5, "tokens_out": 5}


@pytest.mark.asyncio
async def test_premortem_and_plan_review_e2e():
    repo = SwarmRepository(":memory:")
    events_log = []
    cap = CapacityMap()
    for p in ("groq", "nvidia", "openrouter", "go"):
        cap.add_bucket(CapacityBucket(provider=p, model=f"{p}/fast", quota_group=f"{p}:free", rpm=600, tpm=500000))

    ctrl = SwarmController(
        run_id="run_features_test",
        n=10,
        task_kind="build",
        repo=repo,
        capacity_map=cap,
        llm_caller=_mock_caller,
        on_event=lambda ev, data: events_log.append((ev, data)),
        interactive=False,
    )

    rep = await ctrl.run_deliberation(
        goal="Build secure campus notification system",
        constraints=["Zero leak of student records"],
    )

    assert ctrl.state == "DONE"
    emitted = [e[0] for e in events_log]

    # Verify Pre-Mortem events fired
    assert "swarm.premortem_started" in emitted
    assert "swarm.premortem_reason" in emitted
    assert "swarm.premortem_clustered" in emitted
    assert "swarm.premortem_selected" in emitted

    # Verify Plan Review events fired
    assert "plan.review_requested" in emitted
    assert "plan.approved" in emitted

    # Verify pre-mortem injected constraints into frame
    assert ctrl.phase_engine is not None
    assert any("Avoid failure" in c for c in ctrl.phase_engine.frame_data["constraints"])


def test_dag_acyclic_and_rewire():
    # Valid acyclic DAG
    nodes = [{"id": "A"}, {"id": "B"}, {"id": "C"}]
    edges = [{"from": "A", "to": "B"}, {"from": "B", "to": "C"}]
    assert validate_dag_acyclic(nodes, edges) is True
    
    # Cyclic DAG
    cyclic_edges = [{"from": "A", "to": "B"}, {"from": "B", "to": "C"}, {"from": "C", "to": "A"}]
    assert validate_dag_acyclic(nodes, cyclic_edges) is False
    
    # Rewire dependency on delete: A -> B -> C, delete B -> A -> C
    dag = [
        {"id": "A", "deps": []},
        {"id": "B", "deps": ["A"]},
        {"id": "C", "deps": ["B"]},
    ]
    rewired = rewire_dependencies(dag, "B")
    remaining_ids = [n["id"] for n in rewired]
    assert "B" not in remaining_ids
    c_node = next(n for n in rewired if n["id"] == "C")
    assert "A" in c_node["deps"]


from deskmates_bridge.gateway.lane import LaneConfig
from deskmates_bridge.gateway.router import ModelRouter, ModelSpec
from tests.gateway.fakes import FakeUpstream


@pytest.mark.asyncio
async def test_gateway_pause_resume():
    clock = FakeClock(start_monotonic=100.0)
    models = [ModelSpec("a/main", "a", 128_000)]
    router = ModelRouter(models, {"manager": ["a/main"]})
    lanes = {"a": LaneConfig("a", rpm=60, concurrency=2)}
    up = FakeUpstream(clock, rpm=60, latency=0.1)
    gw = Gateway(router, lanes, up, clock)
    lane_a = gw.lane_for(models[0])
    
    assert gw.is_paused is False
    gw.pause()
    assert gw.is_paused is True
    assert lane_a.paused is True
    
    await clock.advance(15.0)
    assert clock.paused_duration == 15.0
    
    gw.resume()
    assert gw.is_paused is False
    assert gw.hub.lanes["a"].paused is False
