# RG_CANARY_HARD01_9a4f2c81e7b03d56
"""Hidden property-based and scenario tests for hard-01-raft-lite."""
from __future__ import annotations

import random
from typing import Dict, List, Set, Tuple

import pytest

from node import LogEntry, Message, RaftNode
from sim import Cluster


class SafetyMonitor:
    """Checks Raft safety invariants on every simulation tick."""

    def __init__(self) -> None:
        self.leaders_by_term: Dict[int, Set[str]] = {}
        self.leader_term_history: List[Tuple[int, str]] = []
        # Committed entry recorded as (term, command) at each 1-based index
        self.committed_at_index: Dict[int, Tuple[int, object]] = {}
        # Highest term in which a given index was first observed committed
        self.committed_in_term: Dict[int, int] = {}

    def check(self, cluster: Cluster) -> None:
        nodes = [cluster.nodes[nid] for nid in cluster.node_ids]

        # 1. Election Safety: at most one leader per term.
        for n in nodes:
            if n.node_id not in cluster.crashed and n.role == "leader":
                seen = self.leaders_by_term.setdefault(n.current_term, set())
                seen.add(n.node_id)
                assert len(seen) <= 1, (
                    f"Election safety violated in term {n.current_term}: leaders={sorted(seen)}"
                )
                entry = (n.current_term, n.node_id)
                if not self.leader_term_history or self.leader_term_history[-1] != entry:
                    self.leader_term_history.append(entry)

                # 2. Leader Completeness: every previously committed entry must be in this leader's log.
                for idx, expected in self.committed_at_index.items():
                    orig_term = self.committed_in_term[idx]
                    if n.current_term > orig_term:
                        actual = n.entry_at(idx)
                        assert actual is not None, (
                            f"Leader completeness violated: leader {n.node_id} (term {n.current_term}) "
                            f"missing committed index {idx} from term {orig_term}"
                        )
                        assert (actual.term, actual.command) == expected, (
                            f"Leader completeness mismatch at idx={idx}: "
                            f"leader {n.node_id} (term {n.current_term}) has {(actual.term, actual.command)}, "
                            f"expected {expected}"
                        )

        # 3. Log Matching: same (index, term) implies identical prefix up to index.
        for i in range(len(nodes)):
            for j in range(i + 1, len(nodes)):
                a, b = nodes[i], nodes[j]
                shared = min(len(a.log), len(b.log))
                for idx in range(shared, 0, -1):
                    if a.log[idx - 1].term == b.log[idx - 1].term:
                        assert a.log[:idx] == b.log[:idx], (
                            f"Log matching violated between {a.node_id} and {b.node_id} at idx={idx}"
                        )
                        break

        # 4. State Machine Safety & Committed Entry Durability.
        for n in nodes:
            assert n.last_applied == n.commit_index, (
                f"Node {n.node_id}: last_applied={n.last_applied} != commit_index={n.commit_index}"
            )
            assert len(n.applied) == n.last_applied, (
                f"Node {n.node_id}: len(applied)={len(n.applied)} != last_applied={n.last_applied}"
            )
            for idx in range(1, n.commit_index + 1):
                entry = n.entry_at(idx)
                assert entry is not None, f"Node {n.node_id} committed idx={idx} missing from log"
                val = (entry.term, entry.command)
                if idx in self.committed_at_index:
                    assert self.committed_at_index[idx] == val, (
                        f"State machine safety violated at idx={idx}: "
                        f"node {n.node_id} committed {val}, expected {self.committed_at_index[idx]}"
                    )
                else:
                    self.committed_at_index[idx] = val
                    self.committed_in_term[idx] = max(n.current_term, entry.term)
                assert n.applied[idx - 1] == entry.command, (
                    f"Applied mismatch on {n.node_id} at idx={idx}"
                )

    def check_final_durability(self, cluster: Cluster) -> None:
        if not self.committed_at_index:
            return
        max_committed = max(self.committed_at_index)
        for nid in cluster.node_ids:
            n = cluster.nodes[nid]
            assert n.last_log_index() >= max_committed, (
                f"Node {nid} lost committed entries: len={n.last_log_index()} < {max_committed}"
            )
            for idx, expected in self.committed_at_index.items():
                actual = n.entry_at(idx)
                assert actual is not None and (actual.term, actual.command) == expected, (
                    f"Durability violated on {nid} at idx={idx}: {actual} != {expected}"
                )


def _wait_for_leader(cluster: Cluster, monitor: SafetyMonitor, max_ticks: int = 120) -> RaftNode:
    for _ in range(max_ticks):
        cluster.step()
        monitor.check(cluster)
        leader = cluster.current_leader()
        if leader is not None:
            return leader
    raise AssertionError("Cluster failed to elect a leader within timeout")


def test_basic_election_and_replication() -> None:
    cluster = Cluster(seed=42, max_delay=2)
    monitor = SafetyMonitor()
    leader = _wait_for_leader(cluster, monitor)
    for i in range(5):
        ok, lid = cluster.submit(f"cmd-{i}")
        assert ok and lid == leader.node_id
    cluster.run(60, on_tick=monitor.check)
    monitor.check_final_durability(cluster)
    for nid in cluster.node_ids:
        assert cluster.nodes[nid].applied == [f"cmd-{i}" for i in range(5)]


def test_minority_partition_cannot_commit_and_majority_progresses() -> None:
    cluster = Cluster(seed=7, max_delay=2)
    monitor = SafetyMonitor()
    leader = _wait_for_leader(cluster, monitor)
    assert cluster.submit("init")[0]
    cluster.run(40, on_tick=monitor.check)

    old_leader_id = leader.node_id
    others = [nid for nid in cluster.node_ids if nid != old_leader_id]
    minority = {old_leader_id, others[0]}
    majority = set(others[1:])
    cluster.set_partition([minority, majority])

    # Submit to old leader in minority — must never commit.
    old_commit = cluster.nodes[old_leader_id].commit_index
    cluster.submit("minority-cmd", target=old_leader_id)
    cluster.run(80, on_tick=monitor.check)
    assert cluster.nodes[old_leader_id].commit_index == old_commit

    # Majority must elect a leader and commit new entries.
    maj_leaders = [nid for nid in majority if cluster.nodes[nid].role == "leader"]
    assert len(maj_leaders) == 1
    assert cluster.submit("majority-cmd", target=maj_leaders[0])[0]
    cluster.run(60, on_tick=monitor.check)
    assert any(cluster.nodes[nid].commit_index > old_commit for nid in majority)

    # Heal partition; old leader must step down and discard uncommitted minority entry.
    cluster.heal_all()
    cluster.run(100, on_tick=monitor.check)
    monitor.check_final_durability(cluster)
    expected = ["init", "majority-cmd"]
    for nid in cluster.node_ids:
        assert cluster.nodes[nid].applied == expected


def test_leader_crash_restart_preserves_committed() -> None:
    cluster = Cluster(seed=13, max_delay=2)
    monitor = SafetyMonitor()
    _wait_for_leader(cluster, monitor)
    for k in range(4):
        assert cluster.submit(f"before-{k}")[0]
    cluster.run(50, on_tick=monitor.check)

    old_leader = cluster.current_leader()
    assert old_leader is not None
    crashed_id = old_leader.node_id
    cluster.crash(crashed_id)
    cluster.run(90, on_tick=monitor.check)

    new_leader = cluster.current_leader()
    assert new_leader is not None and new_leader.node_id != crashed_id
    for k in range(3):
        assert cluster.submit(f"after-{k}")[0]
    cluster.run(60, on_tick=monitor.check)

    cluster.restart(crashed_id)
    cluster.run(80, on_tick=monitor.check)
    monitor.check_final_durability(cluster)
    expected = [f"before-{k}" for k in range(4)] + [f"after-{k}" for k in range(3)]
    for nid in cluster.node_ids:
        assert cluster.nodes[nid].applied == expected


def test_figure_8_indirect_commit_safety() -> None:
    """Raft §5.4.2: leader must NOT commit prior-term entry by replica count alone."""
    n = RaftNode("n0", ["n1", "n2", "n3", "n4"], seed=1)
    n.current_term = 4
    n.role = "leader"
    n.log = [LogEntry(term=1, command="a"), LogEntry(term=2, command="b")]
    n.next_index = {"n1": 3, "n2": 3, "n3": 3, "n4": 3}
    n.match_index = {"n1": 0, "n2": 0, "n3": 0, "n4": 0}
    n.commit_index = 0

    # Majority (n0, n1, n2) acknowledge index 2, but index 2 has term 2 < current_term 4.
    for src in ("n1", "n2"):
        n.receive(
            Message(src=src, dst="n0", kind="AppendEntriesResp", term=4, payload={"success": True, "match_index": 2}),
            now=10,
        )
    assert n.commit_index == 0, "Leader illegally committed prior-term entry solely by replica count"

    # Once a current-term entry (index 3, term 4) reaches a majority, both 2 and 3 commit.
    assert n.propose("c") is True
    for src in ("n1", "n2"):
        n.receive(
            Message(src=src, dst="n0", kind="AppendEntriesResp", term=4, payload={"success": True, "match_index": 3}),
            now=12,
        )
    assert n.commit_index == 3
    assert n.applied == ["a", "b", "c"]


def test_stale_short_append_entries_does_not_truncate_matching_suffix() -> None:
    n = RaftNode("n1", ["n0", "n2", "n3", "n4"], seed=2)
    n.current_term = 2
    n.log = [
        LogEntry(term=1, command="x"),
        LogEntry(term=2, command="y"),
        LogEntry(term=2, command="z"),
    ]
    n.receive(
        Message(
            src="n0",
            dst="n1",
            kind="AppendEntries",
            term=2,
            payload={
                "prev_log_index": 0,
                "prev_log_term": 0,
                "entries": [LogEntry(term=1, command="x")],
                "leader_commit": 0,
            },
        ),
        now=5,
    )
    assert len(n.log) == 3
    assert [e.command for e in n.log] == ["x", "y", "z"]


def test_duplicate_vote_responses_do_not_elect_leader() -> None:
    n = RaftNode("n0", ["n1", "n2", "n3", "n4"], seed=3)
    n.tick(1)
    n.tick(100)  # trigger election
    assert n.role == "candidate"
    # Same peer grants vote 5 times; total unique votes is only 2 < quorum(3).
    for t in range(101, 106):
        n.receive(
            Message(src="n1", dst="n0", kind="RequestVoteResp", term=n.current_term, payload={"vote_granted": True}),
            now=t,
        )
    assert n.role == "candidate"


def test_stale_rpc_triggers_no_step_down_and_higher_term_steps_down() -> None:
    n = RaftNode("n0", ["n1", "n2", "n3", "n4"], seed=4)
    n.current_term = 5
    n.role = "leader"
    n.receive(
        Message(src="n1", dst="n0", kind="RequestVote", term=4, payload={"last_log_index": 99, "last_log_term": 4}),
        now=10,
    )
    assert n.role == "leader"
    assert n.current_term == 5
    msgs = n.drain_outbox()
    assert len(msgs) == 1 and msgs[0].payload["vote_granted"] is False

    # Higher term response forces immediate step-down.
    n.receive(
        Message(src="n2", dst="n0", kind="AppendEntriesResp", term=7, payload={"success": False, "match_index": 0}),
        now=11,
    )
    assert n.role == "follower"
    assert n.current_term == 7
    assert n.voted_for is None


def test_200_seeded_partition_schedules_safety_and_durability() -> None:
    """Property test: Raft invariants & committed durability across 200 seeded schedules."""
    for seed in range(200):
        rng = random.Random(10000 + seed)
        drop_rate = rng.choice([0.0, 0.0, 0.05, 0.1])
        dup_rate = rng.choice([0.0, 0.0, 0.05, 0.1])
        max_delay = rng.choice([2, 3, 4])
        cluster = Cluster(
            seed=seed,
            drop_rate=drop_rate,
            dup_rate=dup_rate,
            min_delay=1,
            max_delay=max_delay,
            election_timeout_range=(12, 24),
            heartbeat_interval=3,
        )
        monitor = SafetyMonitor()
        cmd_seq = 0
        nodes = list(cluster.node_ids)

        for tick in range(180):
            # Apply random fault events at selected ticks.
            if tick in (35, 75, 115):
                fault = rng.choice(["split_2_3", "isolate_leader", "crash_restart", "asymmetric", "heal"])
                if fault == "split_2_3":
                    shuffled = nodes[:]
                    rng.shuffle(shuffled)
                    cluster.set_partition([set(shuffled[:2]), set(shuffled[2:])])
                elif fault == "isolate_leader":
                    ldr = cluster.current_leader()
                    target = ldr.node_id if ldr is not None else rng.choice(nodes)
                    cluster.isolate(target)
                elif fault == "crash_restart":
                    # Restart previously crashed node if any, crash another.
                    for cid in list(cluster.crashed):
                        cluster.restart(cid)
                    ldr = cluster.current_leader()
                    victim = ldr.node_id if ldr is not None else rng.choice(nodes)
                    cluster.crash(victim)
                elif fault == "asymmetric":
                    a, b = rng.sample(nodes, 2)
                    cluster.block_link(a, b, symmetric=False)
                else:
                    cluster.heal_all()

            if tick % 18 == 0 and tick > 0:
                ldr = cluster.current_leader()
                if ldr is not None:
                    cmd_seq += 1
                    cluster.submit(f"s{seed}-c{cmd_seq}", target=ldr.node_id)

            cluster.step()
            monitor.check(cluster)

        # Heal everything, disable packet drops/dups, restart crashed nodes, verify durability.
        cluster.heal_all()
        cluster.drop_rate = 0.0
        cluster.dup_rate = 0.0
        for cid in list(cluster.crashed):
            cluster.restart(cid)
        cluster.run(120, on_tick=monitor.check)
        monitor.check_final_durability(cluster)
        # Verify liveness on at least every 5th seed to keep runtime crisp while thoroughly verifying convergence.
        if seed % 5 == 0:
            leader = cluster.current_leader()
            assert leader is not None, f"Seed {seed}: no leader after healing"
            final_cmd = f"s{seed}-final"
            assert cluster.submit(final_cmd, target=leader.node_id)[0]
            cluster.run(80, on_tick=monitor.check)
            monitor.check_final_durability(cluster)
            for nid in nodes:
                assert final_cmd in cluster.nodes[nid].applied, (
                    f"Seed {seed}: final command not replicated to {nid}"
                )
