"""Raft-lite consensus node (reference solution)."""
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

    @property
    def _quorum(self) -> int:
        return (len(self.peers) + 1) // 2 + 1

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

    def _reset_election_timer(self, now: int) -> None:
        lo, hi = self.election_timeout_range
        self._election_deadline = now + self.rng.randint(lo, hi)

    def _step_down(self, new_term: int) -> None:
        self.current_term = new_term
        self.role = "follower"
        self.voted_for = None
        self.leader_id = None
        self.votes_received.clear()
        self._heartbeat_deadline = None

    def _apply_committed(self) -> None:
        limit = min(self.commit_index, len(self.log))
        while self.last_applied < limit:
            self.last_applied += 1
            self.applied.append(self.log[self.last_applied - 1].command)

    def _send(self, dst: str, kind: str, payload: Dict[str, Any]) -> None:
        self.outbox.append(Message(src=self.node_id, dst=dst, kind=kind, term=self.current_term, payload=payload))

    def _send_append_entries(self, peer: str) -> None:
        ni = self.next_index.get(peer, len(self.log) + 1)
        if ni < 1:
            ni = 1
        prev_idx = ni - 1
        prev_term = self.term_at(prev_idx)
        entries = list(self.log[prev_idx:])
        self._send(
            peer,
            "AppendEntries",
            {
                "prev_log_index": prev_idx,
                "prev_log_term": prev_term,
                "entries": entries,
                "leader_commit": self.commit_index,
            },
        )

    def _broadcast_append_entries(self) -> None:
        for peer in self.peers:
            self._send_append_entries(peer)

    def _become_leader(self, now: Optional[int]) -> None:
        self.role = "leader"
        self.leader_id = self.node_id
        self.votes_received.clear()
        self._election_deadline = None
        next_idx = self.last_log_index() + 1
        self.next_index = {p: next_idx for p in self.peers}
        self.match_index = {p: 0 for p in self.peers}
        self._broadcast_append_entries()
        self._heartbeat_deadline = (now + self.heartbeat_interval) if now is not None else None

    def _start_election(self, now: int) -> None:
        self.current_term += 1
        self.role = "candidate"
        self.voted_for = self.node_id
        self.leader_id = None
        self.votes_received = {self.node_id}
        self._heartbeat_deadline = None
        self._reset_election_timer(now)
        if len(self.votes_received) >= self._quorum:
            self._become_leader(now)
            return
        payload = {
            "last_log_index": self.last_log_index(),
            "last_log_term": self.last_log_term(),
        }
        for peer in self.peers:
            self._send(peer, "RequestVote", payload)

    def _advance_commit_index(self) -> None:
        if self.role != "leader":
            return
        my_last = self.last_log_index()
        quorum = self._quorum
        for n in range(my_last, self.commit_index, -1):
            if self.term_at(n) != self.current_term:
                continue
            replicated = 1  # self
            for peer in self.peers:
                if self.match_index.get(peer, 0) >= n:
                    replicated += 1
            if replicated >= quorum:
                self.commit_index = n
                self._apply_committed()
                break

    def tick(self, now: int) -> None:
        if self.role == "leader":
            if self._heartbeat_deadline is None or now >= self._heartbeat_deadline:
                self._broadcast_append_entries()
                self._heartbeat_deadline = now + self.heartbeat_interval
            return

        if self._election_deadline is None:
            self._reset_election_timer(now)
            return
        if now >= self._election_deadline:
            self._start_election(now)

    def propose(self, command: Any) -> bool:
        if self.role != "leader":
            return False
        self.log.append(LogEntry(term=self.current_term, command=command))
        self._advance_commit_index()
        self._broadcast_append_entries()
        return True

    def receive(self, msg: Message, now: int) -> None:
        if msg.term > self.current_term:
            self._step_down(msg.term)
            self._reset_election_timer(now)

        kind = msg.kind
        if kind == "RequestVote":
            self._handle_request_vote(msg, now)
        elif kind == "RequestVoteResp":
            self._handle_request_vote_resp(msg, now)
        elif kind == "AppendEntries":
            self._handle_append_entries(msg, now)
        elif kind == "AppendEntriesResp":
            self._handle_append_entries_resp(msg)

    def _handle_request_vote(self, msg: Message, now: int) -> None:
        if msg.term < self.current_term:
            self._send(msg.src, "RequestVoteResp", {"vote_granted": False})
            return

        cand_last_idx = int(msg.payload.get("last_log_index", 0))
        cand_last_term = int(msg.payload.get("last_log_term", 0))
        can_vote = self.voted_for is None or self.voted_for == msg.src
        if can_vote and self.is_up_to_date(cand_last_idx, cand_last_term):
            self.voted_for = msg.src
            self._reset_election_timer(now)
            self._send(msg.src, "RequestVoteResp", {"vote_granted": True})
        else:
            self._send(msg.src, "RequestVoteResp", {"vote_granted": False})

    def _handle_request_vote_resp(self, msg: Message, now: int) -> None:
        if self.role != "candidate" or msg.term != self.current_term:
            return
        if msg.payload.get("vote_granted"):
            self.votes_received.add(msg.src)
            if len(self.votes_received) >= self._quorum:
                self._become_leader(now)

    def _handle_append_entries(self, msg: Message, now: int) -> None:
        if msg.term < self.current_term:
            self._send(
                msg.src,
                "AppendEntriesResp",
                {
                    "success": False,
                    "match_index": 0,
                    "conflict_index": None,
                    "conflict_term": None,
                },
            )
            return

        if self.role == "candidate":
            self.role = "follower"
            self.votes_received.clear()
        self.leader_id = msg.src
        self._reset_election_timer(now)

        prev_idx = int(msg.payload.get("prev_log_index", 0))
        prev_term = int(msg.payload.get("prev_log_term", 0))
        entries: List[LogEntry] = list(msg.payload.get("entries", []))
        leader_commit = int(msg.payload.get("leader_commit", 0))

        if prev_idx > len(self.log):
            self._send(
                msg.src,
                "AppendEntriesResp",
                {
                    "success": False,
                    "match_index": len(self.log),
                    "conflict_index": len(self.log) + 1,
                    "conflict_term": None,
                },
            )
            return

        if prev_idx > 0 and self.term_at(prev_idx) != prev_term:
            conflict_term = self.term_at(prev_idx)
            conflict_index = prev_idx
            while conflict_index > 1 and self.term_at(conflict_index - 1) == conflict_term:
                conflict_index -= 1
            self._send(
                msg.src,
                "AppendEntriesResp",
                {
                    "success": False,
                    "match_index": 0,
                    "conflict_index": conflict_index,
                    "conflict_term": conflict_term,
                },
            )
            return

        for offset, entry in enumerate(entries):
            idx = prev_idx + 1 + offset
            if idx <= len(self.log):
                if self.log[idx - 1].term != entry.term:
                    self.log = self.log[: idx - 1]
                    self.log.extend(entries[offset:])
                    break
            else:
                self.log.extend(entries[offset:])
                break

        last_new_index = prev_idx + len(entries)
        if leader_commit > self.commit_index:
            new_commit = min(leader_commit, last_new_index, len(self.log))
            if new_commit > self.commit_index:
                self.commit_index = new_commit
                self._apply_committed()

        self._send(
            msg.src,
            "AppendEntriesResp",
            {
                "success": True,
                "match_index": last_new_index,
                "conflict_index": None,
                "conflict_term": None,
            },
        )

    def _handle_append_entries_resp(self, msg: Message) -> None:
        if self.role != "leader" or msg.term != self.current_term:
            return
        peer = msg.src
        if peer not in self.next_index:
            return

        if msg.payload.get("success"):
            resp_match = int(msg.payload.get("match_index", 0))
            if resp_match > self.match_index.get(peer, 0):
                self.match_index[peer] = resp_match
            if resp_match + 1 > self.next_index.get(peer, 1):
                self.next_index[peer] = resp_match + 1
            self._advance_commit_index()
            return

        cur_next = self.next_index[peer]
        min_next = self.match_index.get(peer, 0) + 1
        conflict_term = msg.payload.get("conflict_term")
        conflict_index = msg.payload.get("conflict_index")

        if conflict_term is not None:
            last_with_term = None
            for i in range(len(self.log), 0, -1):
                if self.log[i - 1].term == conflict_term:
                    last_with_term = i
                    break
            if last_with_term is not None:
                candidate_next = last_with_term + 1
            elif conflict_index is not None:
                candidate_next = int(conflict_index)
            else:
                candidate_next = cur_next - 1
        elif conflict_index is not None:
            candidate_next = int(conflict_index)
        else:
            candidate_next = cur_next - 1

        if candidate_next < cur_next:
            self.next_index[peer] = max(min_next, max(1, candidate_next))
