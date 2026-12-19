"""
SQLite Repository for Swarm Mode.
Persists runs, seats, phases, proposals, clusters, critiques, votes, facts,
candidates, messages, directives, and egress audit records.
"""
from __future__ import annotations
import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
from ..events import RunMode, build_envelope


class SwarmRepository:
    def __init__(self, db_path: str | Path = ":memory:") -> None:
        self.db_path = str(db_path)
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self._run_seqs: Dict[str, int] = {}
        self._write_queue: Optional[asyncio.Queue] = None
        self._writer_task: Optional[asyncio.Task] = None
        self._writer_executor: Optional[ThreadPoolExecutor] = None
        self._init_db()

    # ---- Async single-writer queue (WP-06 / B3) ----
    async def start_async_writer(self) -> None:
        if self._writer_task is not None and not self._writer_task.done():
            return
        self._write_queue = asyncio.Queue()
        self._writer_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="rg-sqlite-writer")
        loop = asyncio.get_running_loop()

        async def _worker() -> None:
            assert self._write_queue is not None
            while True:
                item = await self._write_queue.get()
                try:
                    if item is None:
                        return
                    fn, fut = item
                    try:
                        res = await loop.run_in_executor(self._writer_executor, self._exec_write, fn)
                        if fut is not None and not fut.done():
                            fut.set_result(res)
                    except Exception as exc:
                        if fut is not None and not fut.done():
                            fut.set_exception(exc)
                finally:
                    self._write_queue.task_done()

        self._writer_task = loop.create_task(_worker())

    def _exec_write(self, fn: Callable[[], Any]) -> Any:
        with self._lock:
            return fn()

    def enqueue_write(self, fn: Callable[[], Any]) -> Optional[asyncio.Future]:
        if self._write_queue is not None and self._writer_task is not None and not self._writer_task.done():
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                # Threadpool/sync worker calls fall back cleanly to lock-guarded synchronous SQLite write.
                self._exec_write(fn)
                return None
            fut = loop.create_future()
            self._write_queue.put_nowait((fn, fut))
            return fut
        self._exec_write(fn)
        return None

    async def flush_async_writes(self) -> None:
        if self._write_queue is not None:
            await self._write_queue.join()

    async def stop_async_writer(self) -> None:
        if self._write_queue is not None and self._writer_task is not None and not self._writer_task.done():
            await self._write_queue.join()
            self._write_queue.put_nowait(None)
            await self._writer_task
        self._writer_task = None
        self._write_queue = None
        if self._writer_executor is not None:
            self._writer_executor.shutdown(wait=True)
            self._writer_executor = None

    def _init_db(self) -> None:
        with self._lock:
            if self.db_path != ":memory:":
                self.conn.execute("PRAGMA journal_mode=WAL;")
                self.conn.execute("PRAGMA synchronous=NORMAL;")
            self.conn.execute("PRAGMA foreign_keys=ON;")
            schema_path = Path(__file__).resolve().parent / "schema.sql"
            if schema_path.exists():
                self.conn.executescript(schema_path.read_text(encoding="utf-8"))
                self.conn.commit()
            self._run_migrations()

    def _run_migrations(self) -> None:
        mig_dir = Path(__file__).resolve().parent / "migrations"
        if not mig_dir.is_dir():
            return
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
              version INTEGER PRIMARY KEY,
              name TEXT NOT NULL,
              applied_at REAL NOT NULL
            )
            """
        )
        applied = {
            int(r["version"])
            for r in self.conn.execute("SELECT version FROM schema_migrations").fetchall()
        }
        for sql_file in sorted(mig_dir.glob("*.sql")):
            prefix = sql_file.name.split("_", 1)[0]
            if not prefix.isdigit():
                continue
            ver = int(prefix)
            if ver in applied:
                continue
            self.conn.executescript(sql_file.read_text(encoding="utf-8"))
            self.conn.execute(
                "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
                (ver, sql_file.name, time.time()),
            )
            self.conn.commit()

    # ---- Swarm Run ----
    def create_run(
        self,
        run_id: str,
        mode: str,
        n: int,
        privacy_mode: str,
        root_path: str,
        supervisor_policy: str = "balanced",
        task_kind: str = "deliberative",
        budget: Optional[dict] = None,
        owner_uid: Optional[str] = None,
    ) -> None:
        with self._lock:
            with self.conn:
                self.conn.execute(
                    """
                    INSERT OR REPLACE INTO swarm_run
                    (run_id, mode, n, privacy_mode, root_path, supervisor_policy, task_kind, state, started_at, budget_json, owner_uid)
                    VALUES (?, ?, ?, ?, ?, ?, ?, 'CREATED', ?, ?, ?)
                    """,
                    (
                        run_id, mode, n, privacy_mode, root_path, supervisor_policy, task_kind,
                        time.time(), json.dumps(budget or {}), owner_uid,
                    )
                )

    def update_run_state(self, run_id: str, state: str) -> None:
        ended_at = time.time() if state in ("DONE", "FAILED", "CANCELLED") else None
        with self._lock:
            with self.conn:
                if ended_at:
                    self.conn.execute(
                        "UPDATE swarm_run SET state = ?, ended_at = ? WHERE run_id = ?",
                        (state, ended_at, run_id)
                    )
                else:
                    self.conn.execute(
                        "UPDATE swarm_run SET state = ? WHERE run_id = ?",
                        (state, run_id)
                    )

    def get_run(self, run_id: str) -> Optional[dict]:
        with self._lock:
            cur = self.conn.execute("SELECT * FROM swarm_run WHERE run_id = ?", (run_id,))
            row = cur.fetchone()
            return dict(row) if row else None

    def list_active_runs(self) -> List[Dict[str, Any]]:
        with self._lock:
            cur = self.conn.execute(
                "SELECT * FROM swarm_run WHERE state NOT IN ('DONE', 'FAILED', 'CANCELLED') ORDER BY started_at DESC"
            )
            return [dict(r) for r in cur.fetchall()]

    def save_runtime_config(self, cfg: Dict[str, Any], key: str = "default") -> None:
        with self._lock:
            with self.conn:
                self.conn.execute(
                    """
                    INSERT INTO runtime_config (key, value_json, updated_at)
                    VALUES (?, ?, ?)
                    ON CONFLICT(key) DO UPDATE SET
                        value_json = excluded.value_json,
                        updated_at = excluded.updated_at
                    """,
                    (key, json.dumps(cfg), time.time()),
                )

    def load_runtime_config(self, key: str = "default") -> Dict[str, Any]:
        with self._lock:
            cur = self.conn.execute(
                "SELECT value_json FROM runtime_config WHERE key = ?",
                (key,),
            )
            row = cur.fetchone()
            if not row:
                return {}
            try:
                parsed = json.loads(row["value_json"] or "{}")
                return parsed if isinstance(parsed, dict) else {}
            except Exception:
                return {}

    # ---- Seats ----
    def create_seat(
        self,
        seat_id: str,
        run_id: str,
        seat_no: int,
        persona: str,
        function_role: str,
        model: str,
        family: str,
        temperature: float,
        color: str,
        ring: int = 1,
        angle: float = 0.0,
    ) -> None:
        with self.conn:
            self.conn.execute(
                """
                INSERT OR REPLACE INTO swarm_seat
                (seat_id, run_id, seat_no, persona, function_role, model, family, temperature, color, ring, angle)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (seat_id, run_id, seat_no, persona, function_role, model, family, temperature, color, ring, angle)
            )

    def get_seats(self, run_id: str) -> List[dict]:
        cur = self.conn.execute("SELECT * FROM swarm_seat WHERE run_id = ? ORDER BY seat_no ASC", (run_id,))
        return [dict(r) for r in cur.fetchall()]

    # ---- Phases ----
    def set_phase(
        self,
        run_id: str,
        phase: str,
        state: str,
        calls_planned: int = 0,
        tokens_planned: int = 0,
        quorum: float = 1.0,
    ) -> None:
        with self.conn:
            self.conn.execute(
                """
                INSERT INTO swarm_phase (run_id, phase, state, calls_planned, tokens_planned, quorum, started_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(run_id, phase) DO UPDATE SET
                    state = excluded.state,
                    started_at = CASE WHEN excluded.state = 'active' THEN excluded.started_at ELSE swarm_phase.started_at END
                """,
                (run_id, phase, state, calls_planned, tokens_planned, quorum, time.time())
            )

    def update_phase_progress(
        self,
        run_id: str,
        phase: str,
        state: Optional[str] = None,
        calls_inc: int = 0,
        tokens_inc: int = 0,
    ) -> None:
        ended_at = time.time() if state == "done" else None
        with self.conn:
            sql = """
                UPDATE swarm_phase SET
                    calls_done = calls_done + ?,
                    tokens_used = tokens_used + ?
            """
            params: list[Any] = [calls_inc, tokens_inc]
            if state:
                sql += ", state = ?"
                params.append(state)
            if ended_at:
                sql += ", ended_at = ?"
                params.append(ended_at)
            sql += " WHERE run_id = ? AND phase = ?"
            params.extend([run_id, phase])
            self.conn.execute(sql, tuple(params))

    def get_phases(self, run_id: str) -> List[dict]:
        cur = self.conn.execute("SELECT * FROM swarm_phase WHERE run_id = ?", (run_id,))
        return [dict(r) for r in cur.fetchall()]

    # ---- Proposals ----
    def record_proposal(
        self,
        proposal_id: str,
        run_id: str,
        seat_id: str,
        title: str,
        body: str,
        assumptions: list[str],
        risks: list[str],
        confidence: float,
        cluster_id: Optional[str] = None,
        is_outlier: bool = False,
    ) -> None:
        with self.conn:
            self.conn.execute(
                """
                INSERT OR REPLACE INTO swarm_proposal
                (proposal_id, run_id, seat_id, title, body, assumptions_json, risks_json, confidence, cluster_id, is_outlier)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    proposal_id, run_id, seat_id, title, body,
                    json.dumps(assumptions), json.dumps(risks), confidence,
                    cluster_id, 1 if is_outlier else 0
                )
            )

    def get_proposals(self, run_id: str) -> List[dict]:
        cur = self.conn.execute("SELECT * FROM swarm_proposal WHERE run_id = ?", (run_id,))
        rows = [dict(r) for r in cur.fetchall()]
        for r in rows:
            r["assumptions"] = json.loads(r.get("assumptions_json") or "[]")
            r["risks"] = json.loads(r.get("risks_json") or "[]")
        return rows

    # ---- Clusters ----
    def record_cluster(
        self,
        cluster_id: str,
        run_id: str,
        name: str,
        summary: str,
        member_ids: list[str],
        family_coverage: float,
        seat_share: float,
        is_outlier_tray: bool = False,
    ) -> None:
        with self.conn:
            self.conn.execute(
                """
                INSERT OR REPLACE INTO swarm_cluster
                (cluster_id, run_id, name, summary, member_ids_json, family_coverage, seat_share, is_outlier_tray)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    cluster_id, run_id, name, summary,
                    json.dumps(member_ids), family_coverage, seat_share,
                    1 if is_outlier_tray else 0
                )
            )

    def get_clusters(self, run_id: str) -> List[dict]:
        cur = self.conn.execute("SELECT * FROM swarm_cluster WHERE run_id = ?", (run_id,))
        rows = [dict(r) for r in cur.fetchall()]
        for r in rows:
            r["member_ids"] = json.loads(r.get("member_ids_json") or "[]")
        return rows

    # ---- Critiques ----
    def record_critique(
        self,
        critique_id: str,
        run_id: str,
        seat_id: str,
        cluster_id: str,
        objection: str,
        severity: str,
        counterexample: Optional[str] = None,
        evidence: Optional[str] = None,
        fix: Optional[str] = None,
        weight: float = 1.0,
    ) -> None:
        with self.conn:
            self.conn.execute(
                """
                INSERT OR REPLACE INTO swarm_critique
                (critique_id, run_id, seat_id, cluster_id, objection, evidence, severity, fix, weight)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (critique_id, run_id, seat_id, cluster_id, objection, evidence or counterexample, severity, fix, weight)
            )

    def get_critiques(self, run_id: str) -> List[dict]:
        cur = self.conn.execute("SELECT * FROM swarm_critique WHERE run_id = ?", (run_id,))
        return [dict(r) for r in cur.fetchall()]

    # ---- Votes ----
    def record_vote(
        self,
        vote_id: str,
        run_id: str,
        seat_id: str,
        ranking: list[str],
        confidence: float,
        veto_cluster: Optional[str] = None,
        veto_objection: Optional[str] = None,
        cancelled: bool = False,
    ) -> None:
        with self.conn:
            self.conn.execute(
                """
                INSERT OR REPLACE INTO swarm_vote
                (vote_id, run_id, seat_id, ranking_json, confidence, veto_cluster, veto_objection, cancelled)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    vote_id, run_id, seat_id, json.dumps(ranking), confidence,
                    veto_cluster, veto_objection, 1 if cancelled else 0
                )
            )

    def get_votes(self, run_id: str) -> List[dict]:
        cur = self.conn.execute("SELECT * FROM swarm_vote WHERE run_id = ?", (run_id,))
        rows = [dict(r) for r in cur.fetchall()]
        for r in rows:
            r["ranking"] = json.loads(r.get("ranking_json") or "[]")
        return rows

    # ---- Estimate ----
    def record_estimate(
        self,
        run_id: str,
        n: int,
        task_kind: str,
        calls_planned: int,
        tokens_planned: int,
        time_low_s: int,
        time_high_s: int,
        cooldown_pressure: str,
        profile_age_s: int,
    ) -> None:
        with self.conn:
            self.conn.execute(
                """
                INSERT OR REPLACE INTO swarm_estimate
                (run_id, n, task_kind, calls_planned, tokens_planned, time_low_s, time_high_s, cooldown_pressure, profile_age_s)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (run_id, n, task_kind, calls_planned, tokens_planned, time_low_s, time_high_s, cooldown_pressure, profile_age_s)
            )

    def update_estimate_actuals(self, run_id: str, calls_actual: int, tokens_actual: int, time_actual_s: int) -> None:
        with self.conn:
            self.conn.execute(
                """
                UPDATE swarm_estimate
                SET calls_actual = ?, tokens_actual = ?, time_actual_s = ?
                WHERE run_id = ?
                """,
                (calls_actual, tokens_actual, time_actual_s, run_id)
            )

    def get_estimate(self, run_id: str) -> Optional[dict]:
        cur = self.conn.execute("SELECT * FROM swarm_estimate WHERE run_id = ?", (run_id,))
        row = cur.fetchone()
        return dict(row) if row else None

    # ---- Egress Audit ----
    def record_egress_audit(
        self,
        run_id: str,
        provider: str,
        model: str,
        key_id: str,
        bytes_count: int,
        payload_sha256: str,
        labels: list[str],
        redactions: list[str],
        consent_id: str,
    ) -> None:
        with self.conn:
            self.conn.execute(
                """
                INSERT INTO egress_audit
                (run_id, ts, provider, model, key_id, bytes, payload_sha256, labels_json, redactions_json, consent_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id, time.time(), provider, model, key_id, bytes_count, payload_sha256,
                    json.dumps(labels), json.dumps(redactions), consent_id
                )
            )

    def get_egress_audits(self, run_id: str) -> List[dict]:
        cur = self.conn.execute("SELECT * FROM egress_audit WHERE run_id = ? ORDER BY seq ASC", (run_id,))
        rows = [dict(r) for r in cur.fetchall()]
        for r in rows:
            r["labels"] = json.loads(r.get("labels_json") or "[]")
            r["redactions"] = json.loads(r.get("redactions_json") or "[]")
        return rows

    # ---- Facts & Blackboard ----
    def record_fact(
        self,
        fact_id: str,
        run_id: str,
        kind: str,
        text: str,
        evidence: list[str],
        author_family: str,
        status: str = "hypothesis",
        version: int = 1,
    ) -> None:
        with self.conn:
            self.conn.execute(
                """
                INSERT OR REPLACE INTO swarm_fact
                (fact_id, run_id, kind, text, evidence_json, author_family, confirmations_json, status, version)
                VALUES (?, ?, ?, ?, ?, ?, '[]', ?, ?)
                """,
                (fact_id, run_id, kind, text, json.dumps(evidence), author_family, status, version)
            )

    def promote_fact(self, fact_id: str, status: str = "verified") -> None:
        with self.conn:
            self.conn.execute(
                "UPDATE swarm_fact SET status = ? WHERE fact_id = ?",
                (status, fact_id)
            )

    def get_facts(self, run_id: str) -> List[dict]:
        cur = self.conn.execute("SELECT * FROM swarm_fact WHERE run_id = ?", (run_id,))
        rows = [dict(r) for r in cur.fetchall()]
        for r in rows:
            r["evidence"] = json.loads(r.get("evidence_json") or "[]")
            r["confirmations"] = json.loads(r.get("confirmations_json") or "[]")
        return rows

    # ---- Cells & Candidates ----
    def record_cell(
        self,
        cell_id: str,
        run_id: str,
        title: str,
        difficulty: float,
        verifiable: bool,
        write_set: list[str],
        contract: dict,
        token_cap: int = 150000,
    ) -> None:
        with self.conn:
            self.conn.execute(
                """
                INSERT OR REPLACE INTO swarm_cell
                (cell_id, run_id, title, difficulty, verifiable, write_set_json, contract_json, state, token_cap)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'PENDING', ?)
                """,
                (cell_id, run_id, title, difficulty, 1 if verifiable else 0, json.dumps(write_set), json.dumps(contract), token_cap)
            )

    def get_cells(self, run_id: str) -> List[dict]:
        cur = self.conn.execute("SELECT * FROM swarm_cell WHERE run_id = ?", (run_id,))
        rows = [dict(r) for r in cur.fetchall()]
        for r in rows:
            r["write_set"] = json.loads(r.get("write_set_json") or "[]")
            r["contract"] = json.loads(r.get("contract_json") or "{}")
        return rows

    def record_candidate(
        self,
        cand_id: str,
        cell_id: str,
        agent_id: str,
        round_no: int,
        patch: str,
        reason: str,
        linked_check: str,
        l0: int = 0,
        l1: int = 0,
        l2: int = 0,
        cross_pass: float = 0.0,
        cluster_id: Optional[str] = None,
        critic_score: float = 0.0,
        score: float = 0.0,
        status: str = "proposed",
    ) -> None:
        with self.conn:
            self.conn.execute(
                """
                INSERT OR REPLACE INTO swarm_candidate
                (cand_id, cell_id, agent_id, round, patch, reason, linked_check, l0, l1, l2, cross_pass, cluster_id, critic_score, score, status)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (cand_id, cell_id, agent_id, round_no, patch, reason, linked_check, l0, l1, l2, cross_pass, cluster_id, critic_score, score, status)
            )

    def get_candidates(self, cell_id: str) -> List[dict]:
        cur = self.conn.execute("SELECT * FROM swarm_candidate WHERE cell_id = ?", (cell_id,))
        return [dict(r) for r in cur.fetchall()]

    # ---- Messages ----
    def record_msg(
        self,
        msg_id: str,
        run_id: str,
        from_agent: str,
        to_agent: Optional[str],
        topic: str,
        msg_type: str,
        cell_id: Optional[str],
        round_no: int,
        refs: list[str],
        payload: dict,
        trust: str = "unverified",
        tokens: int = 0,
    ) -> int:
        with self.conn:
            cur = self.conn.execute(
                """
                INSERT INTO swarm_msg
                (msg_id, run_id, ts, from_agent, to_agent, topic, type, cell_id, round, refs_json, payload_json, trust, tokens)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    msg_id, run_id, time.time(), from_agent, to_agent, topic, msg_type,
                    cell_id, round_no, json.dumps(refs), json.dumps(payload), trust, tokens
                )
            )
            return cur.lastrowid or 0

    def get_msgs(self, run_id: str, topic: Optional[str] = None, limit: int = 100) -> List[dict]:
        with self._lock:
            if topic:
                cur = self.conn.execute(
                    "SELECT * FROM swarm_msg WHERE run_id = ? AND topic = ? ORDER BY seq ASC LIMIT ?",
                    (run_id, topic, limit)
                )
            else:
                cur = self.conn.execute(
                    "SELECT * FROM swarm_msg WHERE run_id = ? ORDER BY seq ASC LIMIT ?",
                    (run_id, limit)
                )
            rows = [dict(r) for r in cur.fetchall()]
        for r in rows:
            r["refs"] = json.loads(r.get("refs_json") or "[]")
            r["payload"] = json.loads(r.get("payload_json") or "{}")
        return rows

    # ---- Durable Per-Run Event Log & Replay (WP-06 / C2) ----
    def append_event(
        self,
        run_id: str,
        event_type: str,
        payload: Dict[str, Any],
        *,
        mode: RunMode = "LIVE",
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        ts_sim: str = "09:00",
    ) -> Dict[str, Any]:
        with self._lock:
            if run_id not in self._run_seqs:
                cur = self.conn.execute(
                    "SELECT COALESCE(MAX(seq), 0) AS max_seq FROM run_events WHERE run_id = ?",
                    (run_id,),
                )
                self._run_seqs[run_id] = int(cur.fetchone()["max_seq"])
            next_seq = self._run_seqs[run_id] + 1
            self._run_seqs[run_id] = next_seq
            envelope = build_envelope(
                seq=next_seq,
                run_id=run_id,
                event_type=event_type,
                payload=payload,
                mode=mode,
                agent_id=agent_id,
                task_id=task_id,
                ts_sim=ts_sim,
            )

        def _write() -> None:
            with self.conn:
                self.conn.execute(
                    """
                    INSERT INTO run_events (run_id, seq, ts_real, ts_sim, mode, type, agent_id, task_id, payload_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        run_id,
                        next_seq,
                        envelope["ts_real"],
                        envelope["ts_sim"],
                        envelope["mode"],
                        envelope["type"],
                        envelope.get("agent_id"),
                        envelope.get("task_id"),
                        json.dumps(envelope.get("payload", {})),
                    ),
                )

        self.enqueue_write(_write)
        return envelope

    def get_events(self, run_id: str, since_seq: int = 0, limit: int = 500) -> List[Dict[str, Any]]:
        with self._lock:
            cur = self.conn.execute(
                """
                SELECT run_id, seq, ts_real, ts_sim, mode, type, agent_id, task_id, payload_json
                FROM run_events
                WHERE run_id = ? AND seq > ?
                ORDER BY seq ASC
                LIMIT ?
                """,
                (run_id, since_seq, limit),
            )
            rows = cur.fetchall()
        out: List[Dict[str, Any]] = []
        for r in rows:
            out.append({
                "seq": r["seq"],
                "run_id": r["run_id"],
                "ts_real": r["ts_real"],
                "ts_sim": r["ts_sim"],
                "mode": r["mode"],
                "type": r["type"],
                "agent_id": r["agent_id"],
                "task_id": r["task_id"],
                "payload": json.loads(r["payload_json"] or "{}"),
            })
        return out

    def list_runs(self, limit: int = 50, owner_uid: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._lock:
            if owner_uid is not None:
                cur = self.conn.execute(
                    "SELECT * FROM swarm_run WHERE owner_uid = ? ORDER BY started_at DESC LIMIT ?",
                    (owner_uid, limit),
                )
            else:
                cur = self.conn.execute(
                    "SELECT * FROM swarm_run ORDER BY started_at DESC LIMIT ?",
                    (limit,),
                )
            return [dict(r) for r in cur.fetchall()]

    # ---- Failure Ledger (WP-14) ----
    def record_failure_prediction(
        self,
        prediction_id: str,
        run_id: str,
        persona: str,
        model: str,
        family: str,
        prediction: str,
        severity: str = "medium",
        likelihood: float = 0.5,
        detectability: float = 0.5,
    ) -> None:
        with self._lock:
            with self.conn:
                self.conn.execute(
                    """
                    INSERT OR REPLACE INTO failure_ledger
                    (prediction_id, run_id, persona, model, family, prediction, severity, likelihood, detectability, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        prediction_id, run_id, persona, model, family, prediction,
                        severity, likelihood, detectability, time.time(),
                    ),
                )

    def resolve_failure_prediction(
        self,
        prediction_id: str,
        outcome: str,
        evidence_link: Optional[str] = None,
    ) -> bool:
        with self._lock:
            with self.conn:
                cur = self.conn.execute(
                    """
                    UPDATE failure_ledger
                    SET outcome = ?, resolved_at = ?, evidence_link = ?
                    WHERE prediction_id = ?
                    """,
                    (outcome, time.time(), evidence_link, prediction_id),
                )
                return cur.rowcount > 0

    def get_failure_predictions(self, run_id: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._lock:
            if run_id:
                cur = self.conn.execute(
                    "SELECT * FROM failure_ledger WHERE run_id = ? ORDER BY created_at DESC",
                    (run_id,),
                )
            else:
                cur = self.conn.execute("SELECT * FROM failure_ledger ORDER BY created_at DESC")
            return [dict(r) for r in cur.fetchall()]

    # ---- Assurance Cases & Attestations (WP-20) ----
    def save_assurance_case(
        self,
        run_id: str,
        passed: bool,
        case_json: str,
        markdown: str,
        signature_b64: str,
        public_key_b64: str,
    ) -> None:
        with self._lock:
            with self.conn:
                self.conn.execute(
                    """
                    INSERT OR REPLACE INTO assurance_cases
                    (run_id, passed, case_json, markdown, signature_b64, public_key_b64, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (run_id, 1 if passed else 0, case_json, markdown, signature_b64, public_key_b64, time.time()),
                )

    def get_assurance_case(self, run_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            cur = self.conn.execute("SELECT * FROM assurance_cases WHERE run_id = ?", (run_id,))
            row = cur.fetchone()
            return dict(row) if row else None

    def append_attestation(
        self,
        run_id: str,
        step_idx: int,
        agent_id: str,
        model: str,
        prompt_hash: str,
        inputs_hash: str,
        outputs_hash: str,
        prev_hash: str,
        entry_hash: str,
        signature_b64: str,
    ) -> None:
        with self._lock:
            with self.conn:
                self.conn.execute(
                    """
                    INSERT INTO attestations
                    (run_id, step_idx, agent_id, model, prompt_hash, inputs_hash, outputs_hash, prev_hash, entry_hash, signature_b64, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        run_id, step_idx, agent_id, model, prompt_hash,
                        inputs_hash, outputs_hash, prev_hash, entry_hash, signature_b64, time.time(),
                    ),
                )

    def get_attestations(self, run_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            cur = self.conn.execute(
                "SELECT * FROM attestations WHERE run_id = ? ORDER BY step_idx ASC, id ASC",
                (run_id,),
            )
            return [dict(r) for r in cur.fetchall()]

    # ---- Users & RBAC (MC-3) ----
    def get_user(self, uid: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            cur = self.conn.execute("SELECT * FROM users WHERE uid = ?", (uid,))
            row = cur.fetchone()
            return dict(row) if row else None

    def upsert_user(
        self,
        uid: str,
        *,
        email: Optional[str] = None,
        display_name: Optional[str] = None,
        default_role: str = "developer",
    ) -> Dict[str, Any]:
        from datetime import datetime, timezone
        now_iso = datetime.now(timezone.utc).isoformat(timespec="microseconds")
        with self._lock:
            with self.conn:
                existing = self.conn.execute("SELECT * FROM users WHERE uid = ?", (uid,)).fetchone()
                if existing is None:
                    self.conn.execute(
                        """
                        INSERT INTO users (uid, email, display_name, role, disabled, created_at, last_login_at)
                        VALUES (?, ?, ?, ?, 0, ?, ?)
                        """,
                        (uid, email, display_name, default_role, now_iso, now_iso),
                    )
                else:
                    self.conn.execute(
                        """
                        UPDATE users
                        SET email = COALESCE(?, email),
                            display_name = COALESCE(?, display_name),
                            last_login_at = ?
                        WHERE uid = ?
                        """,
                        (email, display_name, now_iso, uid),
                    )
                row = self.conn.execute("SELECT * FROM users WHERE uid = ?", (uid,)).fetchone()
                return dict(row)

    def list_users(self, limit: int = 200) -> List[Dict[str, Any]]:
        with self._lock:
            cur = self.conn.execute(
                "SELECT uid, email, display_name, role, disabled, created_at, last_login_at "
                "FROM users ORDER BY created_at ASC LIMIT ?",
                (limit,),
            )
            return [dict(r) for r in cur.fetchall()]

    def count_active_admins(self) -> int:
        with self._lock:
            row = self.conn.execute(
                "SELECT COUNT(*) AS c FROM users WHERE role = 'admin' AND disabled = 0"
            ).fetchone()
            return int(row["c"]) if row else 0

    def set_user_role(self, uid: str, role: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            with self.conn:
                self.conn.execute("UPDATE users SET role = ? WHERE uid = ?", (role, uid))
                row = self.conn.execute("SELECT * FROM users WHERE uid = ?", (uid,)).fetchone()
                return dict(row) if row else None

    def set_user_disabled(self, uid: str, disabled: bool) -> Optional[Dict[str, Any]]:
        with self._lock:
            with self.conn:
                self.conn.execute(
                    "UPDATE users SET disabled = ? WHERE uid = ?",
                    (1 if disabled else 0, uid),
                )
                row = self.conn.execute("SELECT * FROM users WHERE uid = ?", (uid,)).fetchone()
                return dict(row) if row else None

    # ---- Audit Log Queries (writes go directly through AuditChain under _lock) ----
    def query_audit_log(
        self,
        *,
        limit: int = 100,
        before_seq: Optional[int] = None,
        action: Optional[str] = None,
        actor_uid: Optional[str] = None,
        run_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        clauses: List[str] = []
        params: List[Any] = []
        if before_seq is not None:
            clauses.append("seq < ?")
            params.append(int(before_seq))
        if action:
            clauses.append("action = ?")
            params.append(action)
        if actor_uid:
            clauses.append("actor_uid = ?")
            params.append(actor_uid)
        if run_id:
            clauses.append("run_id = ?")
            params.append(run_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(max(1, min(int(limit), 500)))
        with self._lock:
            cur = self.conn.execute(
                f"SELECT * FROM audit_log {where} ORDER BY seq DESC LIMIT ?",
                tuple(params),
            )
            return [dict(r) for r in cur.fetchall()]

    # ---- GitHub PR & CI Rounds (MC-3) ----
    def get_pr_run(self, run_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self.conn.execute("SELECT * FROM pr_runs WHERE run_id = ?", (run_id,)).fetchone()
            return dict(row) if row else None

    def upsert_pr_run(
        self,
        run_id: str,
        *,
        repo: str,
        branch: str,
        base_branch: str,
        state: str,
        pr_number: Optional[int] = None,
        pr_url: Optional[str] = None,
        head_sha: Optional[str] = None,
        ci_round: int = 0,
    ) -> Dict[str, Any]:
        from datetime import datetime, timezone
        now_iso = datetime.now(timezone.utc).isoformat(timespec="microseconds")
        with self._lock:
            with self.conn:
                self.conn.execute(
                    """
                    INSERT INTO pr_runs
                    (run_id, repo, branch, base_branch, pr_number, pr_url, head_sha, state, ci_round, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(run_id) DO UPDATE SET
                        repo = excluded.repo,
                        branch = excluded.branch,
                        base_branch = excluded.base_branch,
                        pr_number = COALESCE(excluded.pr_number, pr_runs.pr_number),
                        pr_url = COALESCE(excluded.pr_url, pr_runs.pr_url),
                        head_sha = COALESCE(excluded.head_sha, pr_runs.head_sha),
                        state = excluded.state,
                        ci_round = excluded.ci_round,
                        updated_at = excluded.updated_at
                    """,
                    (run_id, repo, branch, base_branch, pr_number, pr_url, head_sha, state, ci_round, now_iso),
                )
                row = self.conn.execute("SELECT * FROM pr_runs WHERE run_id = ?", (run_id,)).fetchone()
                return dict(row)

    def record_ci_round(
        self,
        run_id: str,
        round_no: int,
        *,
        head_sha: str,
        conclusion: Optional[str] = None,
        failure_fingerprint: Optional[str] = None,
        summary: Optional[str] = None,
        fix_commit_sha: Optional[str] = None,
        started_at: Optional[str] = None,
        finished_at: Optional[str] = None,
    ) -> None:
        safe_summary = summary[:1500] if summary else None
        with self._lock:
            with self.conn:
                self.conn.execute(
                    """
                    INSERT INTO ci_rounds
                    (run_id, round, head_sha, conclusion, failure_fingerprint, summary, fix_commit_sha, started_at, finished_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(run_id, round) DO UPDATE SET
                        head_sha = excluded.head_sha,
                        conclusion = COALESCE(excluded.conclusion, ci_rounds.conclusion),
                        failure_fingerprint = COALESCE(excluded.failure_fingerprint, ci_rounds.failure_fingerprint),
                        summary = COALESCE(excluded.summary, ci_rounds.summary),
                        fix_commit_sha = COALESCE(excluded.fix_commit_sha, ci_rounds.fix_commit_sha),
                        started_at = COALESCE(excluded.started_at, ci_rounds.started_at),
                        finished_at = COALESCE(excluded.finished_at, ci_rounds.finished_at)
                    """,
                    (
                        run_id, int(round_no), head_sha, conclusion,
                        failure_fingerprint, safe_summary, fix_commit_sha, started_at, finished_at,
                    ),
                )

    def get_ci_rounds(self, run_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            cur = self.conn.execute(
                "SELECT * FROM ci_rounds WHERE run_id = ? ORDER BY round ASC",
                (run_id,),
            )
            return [dict(r) for r in cur.fetchall()]
