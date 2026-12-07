import pytest
from deskmates_bridge.swarm.rounds.tally import SwarmBallot, VoteTallyEngine


def test_borda_and_early_decision():
    tally = VoteTallyEngine(cluster_ids=["c1", "c2", "c3"], total_seats_expected=10)

    for i in range(9):
        tally.add_ballot(SwarmBallot(
            seat_id=f"seat_{i+1}",
            ranking=["c1", "c2", "c3"],
            confidence=1.0,
            reliability_weight=1.0,
        ))

    can_decide, winner, margin = tally.can_decide_early()
    assert can_decide is True
    assert winner == "c1"
    assert margin > 4.5

    res = tally.finalize()
    assert res.winning_cluster_id == "c1"
    assert res.decided_early is True


def test_veto_requires_valid_objection_and_multi_family_support():
    tally = VoteTallyEngine(
        cluster_ids=["c1", "c2"],
        total_seats_expected=4,
        min_veto_families=2,
    )

    tally.add_ballot(SwarmBallot("s1", ranking=["c1", "c2"], confidence=1.0, model_family="qwen"))
    tally.add_ballot(SwarmBallot("s2", ranking=["c1", "c2"], confidence=1.0, model_family="llama"))

    # Two different model families cite a valid blocker objection -> upheld
    tally.add_ballot(SwarmBallot(
        "s3", ranking=["c2", "c1"], confidence=1.0,
        veto_cluster="c1", veto_objection="crit_blocker_1", model_family="deepseek",
    ))
    tally.add_ballot(SwarmBallot(
        "s4", ranking=["c2", "c1"], confidence=1.0,
        veto_cluster="c1", veto_objection="crit_blocker_1", model_family="gemma",
    ))

    res = tally.finalize(active_high_objections={"crit_blocker_1"})
    assert res.winning_cluster_id == "c2"
    assert res.vetoed_clusters == {"c1": "crit_blocker_1"}
    assert any(a["accepted"] is True for a in res.veto_audit)


def test_veto_rejects_fabricated_objection_when_empty():
    tally = VoteTallyEngine(cluster_ids=["c1", "c2"], total_seats_expected=4, min_veto_families=2)
    tally.add_ballot(SwarmBallot("s1", ranking=["c1", "c2"], confidence=1.0, model_family="qwen"))
    tally.add_ballot(SwarmBallot("s1b", ranking=["c1", "c2"], confidence=1.0, model_family="gemini"))
    tally.add_ballot(SwarmBallot(
        "s2", ranking=["c2", "c1"], confidence=0.5,
        veto_cluster="c1", veto_objection="fake_id", model_family="llama",
    ))
    tally.add_ballot(SwarmBallot(
        "s3", ranking=["c2", "c1"], confidence=0.5,
        veto_cluster="c1", veto_objection="fake_id", model_family="deepseek",
    ))

    # Empty active_high_objections MUST reject all vetoes (C7 fix)
    res = tally.finalize(active_high_objections=set())
    assert res.winning_cluster_id == "c1"
    assert res.vetoed_clusters == {}
    assert all(a["accepted"] is False for a in res.veto_audit)


def test_veto_rejects_single_seat_or_single_family_griefing():
    tally = VoteTallyEngine(cluster_ids=["c1", "c2"], total_seats_expected=4, min_veto_families=2)
    tally.add_ballot(SwarmBallot("s1", ranking=["c1", "c2"], confidence=1.0, model_family="qwen"))
    tally.add_ballot(SwarmBallot("s1b", ranking=["c1", "c2"], confidence=1.0, model_family="gemini"))
    tally.add_ballot(SwarmBallot(
        "s2", ranking=["c2", "c1"], confidence=0.5,
        veto_cluster="c1", veto_objection="crit_blocker_1", model_family="llama",
    ))
    tally.add_ballot(SwarmBallot(
        "s3", ranking=["c2", "c1"], confidence=0.5,
        veto_cluster="c1", veto_objection="crit_blocker_1", model_family="llama",
    ))

    # Only 1 model family ('llama') supported the veto -> rejected
    res = tally.finalize(active_high_objections={"crit_blocker_1"})
    assert res.winning_cluster_id == "c1"
    assert res.vetoed_clusters == {}
    assert any(a["reason"] == "insufficient_distinct_families" for a in res.veto_audit)
