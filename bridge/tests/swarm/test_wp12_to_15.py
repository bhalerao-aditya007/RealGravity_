import asyncio
from typing import Dict, List
import pytest
from hypothesis import given, settings, strategies as st

from deskmates_bridge.swarm.agents.base import BaseAgent
from deskmates_bridge.swarm.blackboard import Blackboard
from deskmates_bridge.swarm.bus import MessageBus
from deskmates_bridge.swarm.controller import SwarmController
from deskmates_bridge.swarm.events import SwarmEventStream
from deskmates_bridge.swarm.ledger import FailureLedger
from deskmates_bridge.swarm.rounds.assign import CritiqueAssignmentSolver
from deskmates_bridge.swarm.rounds.cluster_local import LocalClusterer, SwarmClusterGroup
from deskmates_bridge.swarm.rounds.neff import compute_n_eff
from deskmates_bridge.swarm.rounds.personas import PersonaSeatAllocator
from deskmates_bridge.swarm.rounds.tally import SwarmBallot, VoteTallyEngine
from deskmates_bridge.swarm.store.repo import SwarmRepository
from deskmates_bridge.swarm.verify.mutation import run_mutation_gate
from deskmates_bridge.swarm.verify.pipeline import SandboxedTestRunner


@given(n_seats=st.integers(min_value=4, max_value=14), seed=st.integers(min_value=0, max_value=999))
@settings(max_examples=20, deadline=None)
def test_hypothesis_critique_assignment_and_singleton_clustering(n_seats: int, seed: int):
    seats = PersonaSeatAllocator().allocate_seats("hyp_run", n_seats)
    families = {s.seat_id: s.family for s in seats}
    proposals = [
        {
            "proposal_id": f"prop_{s.seat_id}",
            "seat_id": s.seat_id,
            "title": f"Design {i} alpha{i} beta{i}",
            "approach": f"Unique strategy token_{i}_{s.persona_id} modulo_{i * 17}",
            "assumptions": [s.lens],
        }
        for i, s in enumerate(seats)
    ]

    clusterer = LocalClusterer(tau=0.85, k_max=6)
    clusters = clusterer.cluster_proposals(proposals, families)

    # Zero proposals may ever be dropped
    clustered_ids = [pid for c in clusters for pid in c.member_ids]
    assert len(clustered_ids) == len(proposals)
    assert set(clustered_ids) == {p["proposal_id"] for p in proposals}

    prop_to_cluster = {pid: c.id for c in clusters for pid in c.member_ids}
    seat_to_prop = {p["seat_id"]: p["proposal_id"] for p in proposals}

    assignments = CritiqueAssignmentSolver.solve(seats, clusters, prop_to_cluster, seat_to_prop, seed=seed)
    for c_id, assigned_seats in assignments.items():
        cluster_members = next(c.member_ids for c in clusters if c.id == c_id)
        for critic in assigned_seats:
            # Never assign a seat to critique its own proposal when alternatives exist
            if len(clusters) > 1:
                assert seat_to_prop[critic.seat_id] not in cluster_members


def test_failure_ledger_brier_calibration_changes_vote_weights():
    repo = SwarmRepository(":memory:")
    ledger = FailureLedger(repo)

    # Persona A accurately predicted a high-likelihood materialized failure -> Brier ~ (0.9 - 1.0)^2 = 0.01 -> boosted
    pid_a = ledger.record_prediction("r1", "skeptic", "m1", "qwen", "Race condition", likelihood=0.9)
    ledger.resolve(pid_a, "materialized")

    # Persona B predicted 0.9 likelihood on a false alarm -> Brier = 0.81 -> penalized to 0.5
    pid_b = ledger.record_prediction("r1", "optimist", "m2", "llama", "Meteor hit", likelihood=0.9)
    ledger.resolve(pid_b, "false_alarm")

    w_a = ledger.get_reliability_weight("skeptic", "m1")
    w_b = ledger.get_reliability_weight("optimist", "m2")
    assert w_a > 1.2
    assert w_b == pytest.approx(0.5)

    # Feed calibrated weights into VoteTallyEngine: 1 calibrated vote beats 1 penalized vote
    engine = VoteTallyEngine(cluster_ids=["c_good", "c_bad"], total_seats_expected=2)
    engine.add_ballot(SwarmBallot(seat_id="s_a", ranking=["c_good", "c_bad"], confidence=1.0, reliability_weight=w_a, model_family="qwen"))
    engine.add_ballot(SwarmBallot(seat_id="s_b", ranking=["c_bad", "c_good"], confidence=1.0, reliability_weight=w_b, model_family="llama"))
    res = engine.finalize(active_high_objections=set())
    assert res.winning_cluster_id == "c_good"


def test_mutation_gate_quarantines_weak_tests_and_scores_real_tests():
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
    runner = SandboxedTestRunner(use_docker=False, timeout_s=10.0)
    gate = run_mutation_gate(
        source_code,
        [("t_weak", weak_test), ("t_strong", strong_test)],
        runner=runner,
        min_score=0.5,
        max_mutants=4,
    )
    assert gate.total_mutants > 0
    assert "t_weak" in gate.quarantined_tests
    assert "t_strong" not in gate.quarantined_tests
    assert gate.killed_mutants > 0
    assert gate.passed is True


def test_neff_enforces_30_task_minimum_and_computes_bootstrap_ci():
    # Below 30 tasks -> insufficient_data
    small = {f"s{i}": [0, 1] * 10 for i in range(4)}  # 20 tasks
    rep_small = compute_n_eff(small)
    assert rep_small.status == "insufficient_data"
    assert rep_small.n_eff is None

    # >= 30 tasks with independent error patterns -> valid N_eff & CI
    full = {
        "s0": [1 if t % 2 == 0 else 0 for t in range(32)],
        "s1": [1 if t % 3 == 0 else 0 for t in range(32)],
        "s2": [1 if t % 5 == 0 else 0 for t in range(32)],
        "s3": [1 if t % 7 == 0 else 0 for t in range(32)],
    }
    rep_full = compute_n_eff(full, bootstrap_iters=50)
    assert rep_full.status == "ok"
    assert rep_full.n_eff is not None and 1.0 <= rep_full.n_eff <= 4.0
    assert rep_full.ci_low is not None and rep_full.ci_high is not None
    assert rep_full.ci_low <= rep_full.n_eff <= rep_full.ci_high


@pytest.mark.asyncio
async def test_base_agent_fails_closed_and_controller_steering():
    bus = MessageBus()
    bb = Blackboard()
    events = SwarmEventStream(lambda _ev, _p: None)
    agent = BaseAgent("a1", "coder", "code", "m", "qwen", 0.2, bus, bb, events, call_fn=None)
    with pytest.raises(RuntimeError, match="fail closed"):
        await agent.execute_call({"messages": []})

    # Verify pause/resume/cancel primitives on SwarmController
    repo = SwarmRepository(":memory:")
    ctrl = SwarmController(run_id="steer_test", n=4, repo=repo)
    ctrl.steer("pause")
    assert ctrl.paused is True
    assert not ctrl._pause_gate.is_set()

    ctrl.steer("resume")
    assert ctrl.paused is False
    assert ctrl._pause_gate.is_set()

    ctrl.steer("cancel")
    assert ctrl.cancelled is True
    assert ctrl.state == "CANCELLED"
    with pytest.raises(asyncio.CancelledError):
        await ctrl._check_gates()
