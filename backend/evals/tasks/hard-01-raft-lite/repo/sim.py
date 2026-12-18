"""Deterministic discrete-tick network simulator for Raft-lite."""
from __future__ import annotations

import heapq
import random
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from node import Message, RaftNode


class Cluster:
    """Deterministic simulated network connecting RaftNode instances."""

    def __init__(
        self,
        node_ids: Optional[Sequence[str]] = None,
        seed: int = 0,
        drop_rate: float = 0.0,
        dup_rate: float = 0.0,
        min_delay: int = 1,
        max_delay: int = 3,
        election_timeout_range: Tuple[int, int] = (15, 30),
        heartbeat_interval: int = 3,
    ) -> None:
        self.node_ids: List[str] = list(node_ids) if node_ids is not None else [f"n{i}" for i in range(5)]
        self.rng = random.Random(seed)
        self.drop_rate = float(drop_rate)
        self.dup_rate = float(dup_rate)
        self.min_delay = max(1, int(min_delay))
        self.max_delay = max(self.min_delay, int(max_delay))
        self.time = 0
        self._seq = 0
        self._in_flight: List[Tuple[int, int, Message]] = []
        self._blocked_links: Set[Tuple[str, str]] = set()
        self.crashed: Set[str] = set()
        self.delivered_count = 0
        self.dropped_count = 0

        self.nodes: Dict[str, RaftNode] = {}
        for idx, nid in enumerate(self.node_ids):
            peers = [p for p in self.node_ids if p != nid]
            node_seed = self.rng.randint(0, 2**31 - 1) + idx * 997
            self.nodes[nid] = RaftNode(
                node_id=nid,
                peers=peers,
                seed=node_seed,
                election_timeout_range=election_timeout_range,
                heartbeat_interval=heartbeat_interval,
            )

    def block_link(self, src: str, dst: str, symmetric: bool = True) -> None:
        self._blocked_links.add((src, dst))
        if symmetric:
            self._blocked_links.add((dst, src))

    def heal_link(self, src: str, dst: str, symmetric: bool = True) -> None:
        self._blocked_links.discard((src, dst))
        if symmetric:
            self._blocked_links.discard((dst, src))

    def heal_all(self) -> None:
        self._blocked_links.clear()

    def set_partition(self, groups: Sequence[Set[str]]) -> None:
        """Allow communication only within each group; block cross-group links."""
        self._blocked_links.clear()
        membership: Dict[str, int] = {}
        for gid, grp in enumerate(groups):
            for nid in grp:
                membership[nid] = gid
        for a in self.node_ids:
            for b in self.node_ids:
                if a == b:
                    continue
                if a not in membership or b not in membership or membership[a] != membership[b]:
                    self._blocked_links.add((a, b))

    def isolate(self, node_id: str) -> None:
        for other in self.node_ids:
            if other != node_id:
                self.block_link(node_id, other, symmetric=True)

    def crash(self, node_id: str) -> None:
        self.crashed.add(node_id)
        self.nodes[node_id].drain_outbox()

    def restart(self, node_id: str) -> None:
        if node_id in self.crashed:
            self.crashed.discard(node_id)
        self.nodes[node_id].crash_reset()

    def send(self, msg: Message) -> None:
        if msg.src in self.crashed or msg.dst in self.crashed:
            self.dropped_count += 1
            return
        if msg.dst not in self.nodes:
            self.dropped_count += 1
            return
        if (msg.src, msg.dst) in self._blocked_links:
            self.dropped_count += 1
            return
        if self.drop_rate > 0.0 and self.rng.random() < self.drop_rate:
            self.dropped_count += 1
            return
        self._enqueue(msg)
        if self.dup_rate > 0.0 and self.rng.random() < self.dup_rate:
            self._enqueue(msg)

    def _enqueue(self, msg: Message) -> None:
        delay = self.rng.randint(self.min_delay, self.max_delay)
        deliver_at = self.time + delay
        self._seq += 1
        heapq.heappush(self._in_flight, (deliver_at, self._seq, msg))

    def _flush_outboxes(self) -> None:
        for nid in self.node_ids:
            msgs = self.nodes[nid].drain_outbox()
            for msg in msgs:
                if nid in self.crashed:
                    self.dropped_count += 1
                else:
                    self.send(msg)

    def step(self) -> None:
        """Advance simulation by 1 tick."""
        self.time += 1
        due: List[Message] = []
        while self._in_flight and self._in_flight[0][0] <= self.time:
            _, _, msg = heapq.heappop(self._in_flight)
            due.append(msg)

        for msg in due:
            if msg.dst in self.crashed:
                self.dropped_count += 1
                continue
            if (msg.src, msg.dst) in self._blocked_links:
                self.dropped_count += 1
                continue
            self.delivered_count += 1
            self.nodes[msg.dst].receive(msg, self.time)

        for nid in self.node_ids:
            if nid not in self.crashed:
                self.nodes[nid].tick(self.time)

        self._flush_outboxes()

    def run(self, ticks: int, on_tick: Optional[Any] = None) -> None:
        for _ in range(ticks):
            self.step()
            if on_tick is not None:
                on_tick(self)

    def leaders(self) -> List[RaftNode]:
        return [
            self.nodes[nid]
            for nid in self.node_ids
            if nid not in self.crashed and self.nodes[nid].role == "leader"
        ]

    def current_leader(self) -> Optional[RaftNode]:
        ls = self.leaders()
        if not ls:
            return None
        return max(ls, key=lambda n: n.current_term)

    def submit(self, command: Any, target: Optional[str] = None) -> Tuple[bool, Optional[str]]:
        if target is not None:
            if target in self.crashed:
                return False, None
            ok = self.nodes[target].propose(command)
            self._flush_outboxes()
            return ok, target if ok else None
        leader = self.current_leader()
        if leader is None:
            return False, None
        ok = leader.propose(command)
        self._flush_outboxes()
        return ok, leader.node_id if ok else None
