"""Raft-lite consensus node (stub)."""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple


@dataclass(frozen=True)
class LogEntry:
    term: int
    command: Any


@dataclass
class Message:
    src: str
    dst: str
    kind: str
    term: int
    payload: Dict[str, Any] = field(default_factory=dict)


class RaftNode:
    """Raft-lite node state machine.

    Log indexing convention:
    - `self.log` is a 0-based Python list of LogEntry objects.
    - Raft logical log index `i` (1-based) corresponds to `self.log[i - 1]`.
    - `commit_index == 0` and `last_applied == 0` mean no entries committed/applied.
    """

    def __init__(
        self,
        node_id: str,
        peers: List[str],
        seed: int = 0,
        election_timeout_range: Tuple[int, int] = (15, 30),
        heartbeat_interval: int = 3,
    ) -> None:
        self.node_id = node_id
        self.peers = [p for p in peers if p != node_id]
        self.rng = random.Random(seed)
        self.election_timeout_range = election_timeout_range
        self.heartbeat_interval = heartbeat_interval

        # Persistent state
        self.current_term: int = 0
        self.voted_for: Optional[str] = None
        self.log: List[LogEntry] = []

        # Volatile state
        self.role: str = "follower"
        self.leader_id: Optional[str] = None
        self.commit_index: int = 0
        self.last_applied: int = 0
        self.applied: List[Any] = []
        self.votes_received: Set[str] = set()
        self.next_index: Dict[str, int] = {}
        self.match_index: Dict[str, int] = {}
        self.outbox: List[Message] = []

        self._election_deadline: Optional[int] = None
        self._heartbeat_deadline: Optional[int] = None

    def last_log_index(self) -> int:
        return len(self.log)

    def last_log_term(self) -> int:
        return self.log[-1].term if self.log else 0

    def term_at(self, index: int) -> int:
        if index <= 0 or index > len(self.log):
            return 0
        return self.log[index - 1].term

    def entry_at(self, index: int) -> Optional[LogEntry]:
        if index <= 0 or index > len(self.log):
            return None
        return self.log[index - 1]

    def is_up_to_date(self, cand_last_index: int, cand_last_term: int) -> bool:
        my_term = self.last_log_term()
        if cand_last_term != my_term:
            return cand_last_term > my_term
        return cand_last_index >= self.last_log_index()

    def drain_outbox(self) -> List[Message]:
        msgs = self.outbox
        self.outbox = []
        return msgs

    def crash_reset(self) -> None:
        self.role = "follower"
        self.leader_id = None
        self.commit_index = 0
        self.last_applied = 0
        self.applied = []
        self.votes_received = set()
        self.next_index = {}
        self.match_index = {}
        self.outbox = []
        self._election_deadline = None
        self._heartbeat_deadline = None

    def tick(self, now: int) -> None:
        # TODO: implement election timeout and leader heartbeat scheduling
        raise NotImplementedError("Implement RaftNode.tick")

    def receive(self, msg: Message, now: int) -> None:
        # TODO: implement RequestVote, RequestVoteResp, AppendEntries, AppendEntriesResp
        raise NotImplementedError("Implement RaftNode.receive")

    def propose(self, command: Any) -> bool:
        # TODO: append entry if leader and replicate to peers
        raise NotImplementedError("Implement RaftNode.propose")
