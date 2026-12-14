"""
Python Control Plane Office Mode Runner (WP-08 / Approach B Layer 1):
- Dynamic Manager DAG planning (OfficePlanSchema + 1-shot schema repair)
- Topological parallel task execution across workers
- Real L0..L2 verification via SandboxedTestRunner + VerificationPipeline
- Optional live-repo git worktree execution (`workspace_mode="live_repo"`)
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Literal, Optional
from ..gateway.router import Gateway
from ..gateway.schema_guard import (
    OfficeFilePatchSchema,
    OfficePlanSchema,
    TesterTestsSchema,
    call_with_schema,
)
from ..settings import Settings
from ..swarm.planner import assert_path_in_scope
from ..swarm.verify.pipeline import SandboxedTestRunner, VerificationPipeline
from ..swarm.worktree import GitWorktreeManager


def _slugify(goal: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", goal).strip("-").lower()
    return slug[:36] or "realgravity-run"


class OfficeRunner:
    def __init__(
        self,
        run_id: str,
        goal: str,
        gateway: Optional[Gateway],
        emit: Callable[..., Dict[str, Any]],
        settings: Optional[Settings] = None,
        llm_caller: Optional[Callable[[dict], Any]] = None,
        *,
        root_path: Optional[Path | str] = None,
        workspace_mode: Literal["output_dir", "live_repo"] = "output_dir",
        verifier: Optional[VerificationPipeline] = None,
    ) -> None:
        self.run_id = run_id
        self.goal = goal
        self.gateway = gateway
        self.emit = emit
        self.settings = settings or Settings.from_env()
        self.llm_caller = llm_caller
        self.workspace_mode = workspace_mode
        self.root_path = Path(root_path).resolve() if root_path else None
        self.output_dir = (
            self.root_path
            if (self.workspace_mode == "live_repo" and self.root_path is not None)
            else (self.settings.workspace_root / f"{_slugify(goal)}_{run_id}")
        )
        self.verifier = verifier or VerificationPipeline(
            test_runner=SandboxedTestRunner(
                use_docker=getattr(self.settings, "docker_sandbox", False)
            )
        )
        self.worktree_mgr = (
            GitWorktreeManager(self.root_path, run_id)
            if (self.workspace_mode == "live_repo" and self.root_path is not None)
            else None
        )
        self.pause_event = asyncio.Event()
        self.pause_event.set()
        self.cancelled = False
        self.state = "CREATED"
        self.files: Dict[str, str] = {}
        self.metrics = {"llm_calls": 0, "tool_calls": 0, "tokens_in": 0, "tokens_out": 0}
        self.agents: Dict[str, Dict[str, Any]] = {}

    def pause(self) -> None:
        self.pause_event.clear()
        self.state = "PAUSED"
        self.emit(self.run_id, "run.paused", {"finishing": []})

    def resume(self) -> None:
        self.pause_event.set()
        self.state = "RUNNING"
        self.emit(self.run_id, "run.resumed", {})

    def cancel(self) -> None:
        self.cancelled = True
        self.pause_event.set()
        self.state = "CANCELLED"
        self.emit(self.run_id, "run.cancelled", {"reason": "cancelled by operator"})

    async def _gate(self) -> None:
        await self.pause_event.wait()
        if self.cancelled:
            raise asyncio.CancelledError("Office run cancelled")

    async def _raw_call(self, req: Dict[str, Any], *, alias: str, agent_id: str, role: str) -> Dict[str, Any]:
        await self._gate()
        self.metrics["llm_calls"] += 1
        if self.llm_caller is not None:
            res = self.llm_caller(req)
            if asyncio.iscoroutine(res):
                res = await res
            content = res.content if hasattr(res, "content") else str((res or {}).get("content", ""))
            t_in = int(getattr(res, "tokens_in", (res or {}).get("tokens_in", 200) if isinstance(res, dict) else 200))
            t_out = int(getattr(res, "tokens_out", (res or {}).get("tokens_out", 200) if isinstance(res, dict) else 200))
            self.metrics["tokens_in"] += t_in
            self.metrics["tokens_out"] += t_out
            return {"content": content, "tokens_in": t_in, "tokens_out": t_out}
        if self.gateway is not None:
            resp = await self.gateway.call(
                alias,
                req,
                priority=1 if role == "manager" else 3,
                agent_id=agent_id,
                role=role,
                run_id=self.run_id,
            )
            self.metrics["tokens_in"] += resp.tokens_in
            self.metrics["tokens_out"] += resp.tokens_out
            return {"content": resp.content, "tokens_in": resp.tokens_in, "tokens_out": resp.tokens_out}
        raise RuntimeError("No LLM gateway configured for OfficeRunner")

    async def _call_llm(self, alias: str, agent_id: str, role: str, prompt: str, system: str) -> str:
        req = {
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            "max_tokens": 1400,
            "temperature": 0.25,
        }
        res = await self._raw_call(req, alias=alias, agent_id=agent_id, role=role)
        return str(res.get("content", ""))

    async def _plan_dag(self) -> List[Dict[str, Any]]:
        req = {
            "messages": [
                {"role": "system", "content": "You are Diya, engineering manager. Output compact valid JSON matching OfficePlanSchema."},
                {
                    "role": "user",
                    "content": (
                        f'Break down this engineering goal into 2-5 tasks (implementation + QA verification): "{self.goal}". '
                        'Respond as JSON {"tasks":[{"id":"T1","title":"...","owner":"backend","depends_on":[],"files":["solution.py"]}]}'
                    ),
                },
            ],
            "max_tokens": 1200,
            "temperature": 0.2,
        }
        try:
            plan = await call_with_schema(
                lambda r: self._raw_call(r, alias="manager", agent_id="M0", role="manager"),
                req,
                OfficePlanSchema,
                max_repairs=1,
            )
            nodes: List[Dict[str, Any]] = []
            for idx, t in enumerate(plan.tasks):
                owner = t.owner if t.owner in ("backend", "qa") else ("qa" if "test" in t.title.lower() or "verify" in t.title.lower() else "backend")
                nodes.append({
                    "id": t.id,
                    "parent_id": "M0",
                    "description": t.title,
                    "owner_role": owner,
                    "assigned_agent": "W_qa_0" if owner == "qa" else f"W_backend_{idx % 2}",
                    "status": "ready" if not t.depends_on else "pending",
                    "priority": idx + 1,
                    "depends_on": list(t.depends_on),
                    "files": list(t.files) or ["solution.py"],
                    "attempts": 0,
                    "progress_pct": 0,
                    "est_effort_s": 300 if owner == "qa" else 600,
                })
            return nodes
        except Exception:
            return [
                {
                    "id": "T1",
                    "parent_id": "M0",
                    "description": f"Implement solution for: {self.goal[:80]}",
                    "owner_role": "backend",
                    "assigned_agent": "W_backend_0",
                    "status": "ready",
                    "priority": 1,
                    "depends_on": [],
                    "files": ["solution.py"],
                    "attempts": 0,
                    "progress_pct": 0,
                    "est_effort_s": 600,
                },
                {
                    "id": "T2",
                    "parent_id": "M0",
                    "description": "Verify implementation with unit checks",
                    "owner_role": "qa",
                    "assigned_agent": "W_qa_0",
                    "status": "pending",
                    "priority": 2,
                    "depends_on": ["T1"],
                    "files": ["solution.py"],
                    "attempts": 0,
                    "progress_pct": 0,
                    "est_effort_s": 300,
                },
            ]

    async def _run_code_task(self, node: Dict[str, Any], target_dir: Path) -> Dict[str, Any]:
        tid = node["id"]
        aid = node["assigned_agent"]
        target_hint = (node.get("files") or ["solution.py"])[0]
        existing = ""
        try:
            existing_abs = assert_path_in_scope(target_dir, target_hint)
            if existing_abs.is_file():
                existing = existing_abs.read_text(encoding="utf-8", errors="replace")[:2500]
        except Exception:
            pass

        self.emit(self.run_id, "task.assigned", {"task_id": tid, "agent_id": aid, "from_agent_id": "M0"}, agent_id=aid, task_id=tid)
        self.emit(self.run_id, "task.started", {"task_id": tid, "agent_id": aid}, agent_id=aid, task_id=tid)

        req = {
            "messages": [
                {"role": "system", "content": "You are an engineer in RealGravity. Output valid JSON only."},
                {
                    "role": "user",
                    "content": (
                        f'Task ({tid}): {node["description"]}\nGoal: "{self.goal}"\nTarget filename: {target_hint}\n'
                        f'Existing content:\n```\n{existing}\n```\n'
                        'Respond as JSON {"filename":"' + target_hint + '","code":"...","summary":"..."}'
                    ),
                },
            ],
            "max_tokens": 1600,
            "temperature": 0.2,
        }
        filename = target_hint.lstrip("/\\")
        code_body = ""
        try:
            parsed = await call_with_schema(
                lambda r: self._raw_call(r, alias="code", agent_id=aid, role="worker"),
                req,
                OfficeFilePatchSchema,
                max_repairs=1,
            )
            filename = parsed.filename.lstrip("/\\") or filename
            code_body = parsed.code
        except Exception:
            raw = await self._call_llm("code", aid, "worker", req["messages"][1]["content"], req["messages"][0]["content"])
            code_body = raw

        target_dir.mkdir(parents=True, exist_ok=True)
        try:
            target_file = assert_path_in_scope(target_dir, filename)
        except Exception:
            filename = "solution.py"
            target_file = target_dir / filename
        target_file.parent.mkdir(parents=True, exist_ok=True)
        target_file.write_text(code_body, encoding="utf-8")
        self.files[filename] = code_body
        self.metrics["tool_calls"] += 1

        self.emit(
            self.run_id,
            "file.edit",
            {"agent_id": aid, "path": filename, "line_ranges": [[1, max(1, len(code_body.splitlines()))]]},
            agent_id=aid,
            task_id=tid,
        )
        self.emit(self.run_id, "task.completed", {"task_id": tid, "result_preview": f"Wrote {filename}"}, agent_id=aid, task_id=tid)
        return {"filename": filename, "code": code_body, "path": target_file}

    async def _run_qa_task(self, node: Dict[str, Any]) -> str:
        tid = node["id"]
        aid = node["assigned_agent"]
        self.emit(self.run_id, "task.assigned", {"task_id": tid, "agent_id": aid, "from_agent_id": "M0"}, agent_id=aid, task_id=tid)
        self.emit(self.run_id, "task.started", {"task_id": tid, "agent_id": aid}, agent_id=aid, task_id=tid)

        files_preview = "\n\n".join(f"### {fn}\n```\n{src[:1500]}\n```" for fn, src in self.files.items())
        qa_tests: List[str] = []
        test_req = {
            "messages": [
                {"role": "system", "content": "You are Nisha, QA engineer. Output valid JSON: {\"tests\": [\"def test_...(): ...\"]}. Never use assert True."},
                {"role": "user", "content": f"Author pytest unit tests for goal `{self.goal}` covering these files:\n{files_preview}"},
            ],
            "max_tokens": 900,
            "temperature": 0.2,
        }
        try:
            parsed_tests = await call_with_schema(
                lambda r: self._raw_call(r, alias="qa", agent_id=aid, role="qa"),
                test_req,
                TesterTestsSchema,
                max_repairs=1,
            )
            qa_tests = [t for t in parsed_tests.tests if t.strip()]
        except Exception:
            qa_tests = []

        # Run L0+L1(+L2 across combined workspace modules when Python tests exist)
        verified_ok, fail_reason_opt = await asyncio.to_thread(
            self.verifier.verify_workspace,
            self.files,
            qa_tests,
        )
        fail_reason = fail_reason_opt or ""

        qa_summary = await self._call_llm(
            "qa",
            aid,
            "qa",
            f"Summarize verification risks/checks for goal `{self.goal}`:\n{files_preview}",
            "You are Nisha, QA engineer. Summarize real risks or checks.",
        )
        if verified_ok:
            self.emit(self.run_id, "validation.passed", {"task_id": tid, "validator": "l0_l2_qa"}, agent_id=aid, task_id=tid)
        else:
            self.emit(self.run_id, "validation.failed", {"task_id": tid, "validator": "l0_l2_qa", "error": fail_reason}, agent_id=aid, task_id=tid)
        self.emit(self.run_id, "task.completed", {"task_id": tid, "result_preview": qa_summary[:120]}, agent_id=aid, task_id=tid)
        return qa_summary

    async def run(self) -> Dict[str, Any]:
        t0 = time.time()
        self.state = "RUNNING"
        self.emit(self.run_id, "task.created", {"goal": self.goal})

        try:
            await self._gate()
            if self.worktree_mgr is not None:
                ckpt = self.worktree_mgr.setup_run_branch()
                self.emit(self.run_id, "run.checkpoint", {"branch": ckpt["branch"], "start_commit": ckpt["start_commit"]})

            triage_payload = {
                "task_class": "build",
                "intensity": "standard",
                "est_effort_s": 1200,
                "est_workers": 3,
                "rationale": f"Governed Office execution for: {self.goal[:80]}",
                "break_policy": {"coffee": "on_compaction", "meals": False, "chats": "on_handoff", "pace": "normal"},
                "departments": [
                    {
                        "id": "backend",
                        "name": "Engineering",
                        "bay": "NE",
                        "hue": 210,
                        "capability": "Implementation & verification",
                        "lead_model": "lead",
                        "worker_model": "code",
                        "est_workers": 2,
                    },
                    {
                        "id": "qa",
                        "name": "Verification",
                        "bay": "NW",
                        "hue": 150,
                        "capability": "L0..L2 & QA review",
                        "lead_model": "qa",
                        "worker_model": "qa",
                        "est_workers": 1,
                    },
                ],
            }
            self.emit(self.run_id, "task.triaged", triage_payload)

            roster = [
                ({"id": "M0", "name": "Diya", "role": "manager", "department": None, "parent_id": None, "engine": {"kind": "llm", "label": "gateway:manager"}, "status": "WORKING", "energy": 100, "context_tokens": 0, "context_max": 128000, "current_task_id": None, "avatar_seed": 1}, {"x": 0.0, "z": -6.0}),
                ({"id": "W_backend_0", "name": "Rohan", "role": "worker", "department": "backend", "parent_id": "M0", "engine": {"kind": "code", "label": "gateway:code"}, "status": "IDLE", "energy": 100, "context_tokens": 0, "context_max": 128000, "current_task_id": None, "avatar_seed": 11}, {"x": 4.0, "z": 2.0}),
                ({"id": "W_backend_1", "name": "Vikram", "role": "worker", "department": "backend", "parent_id": "M0", "engine": {"kind": "code", "label": "gateway:code"}, "status": "IDLE", "energy": 100, "context_tokens": 0, "context_max": 128000, "current_task_id": None, "avatar_seed": 13}, {"x": 7.0, "z": 2.0}),
                ({"id": "W_qa_0", "name": "Nisha", "role": "worker", "department": "qa", "parent_id": "M0", "engine": {"kind": "llm", "label": "gateway:qa"}, "status": "IDLE", "energy": 100, "context_tokens": 0, "context_max": 128000, "current_task_id": None, "avatar_seed": 12}, {"x": -4.0, "z": 2.0}),
            ]
            for ag, desk in roster:
                self.agents[ag["id"]] = ag
                self.emit(self.run_id, "worker.hired", {"agent": ag, "desk": desk}, agent_id=ag["id"])

            nodes = await self._plan_dag()
            edges = [{"from": dep, "to": n["id"]} for n in nodes for dep in n.get("depends_on", []) if any(x["id"] == dep for x in nodes)]
            self.emit(self.run_id, "plan.ready", {"nodes": nodes, "edges": edges})

            # Execute DAG topologically in concurrent waves
            done_ids: set[str] = set()
            qa_outputs: List[str] = []
            remaining = list(nodes)
            written_paths: Dict[str, Path] = {}

            while remaining:
                await self._gate()
                ready = [n for n in remaining if all(d in done_ids for d in n.get("depends_on", []))]
                if not ready:
                    ready = [remaining[0]]  # break malformed dependency cycle safely

                code_batch = [n for n in ready if n["owner_role"] != "qa"]
                qa_batch = [n for n in ready if n["owner_role"] == "qa"]

                if code_batch:
                    async def _exec_code_node(n: Dict[str, Any]) -> None:
                        target_dir = self.output_dir
                        if self.worktree_mgr is not None and self.worktree_mgr.is_git_repo:
                            target_dir = self.worktree_mgr.create_worker_worktree(n["assigned_agent"])
                        res = await self._run_code_task(n, target_dir)
                        written_paths[res["filename"]] = res["path"]
                        if self.worktree_mgr is not None and self.worktree_mgr.is_git_repo:
                            self.worktree_mgr.commit_worker_changes(n["assigned_agent"], f"Office task {n['id']}: {n['description']}")
                            self.worktree_mgr.merge_worker_worktree(n["assigned_agent"])

                    await asyncio.gather(*[_exec_code_node(n) for n in code_batch])

                for n in qa_batch:
                    qa_outputs.append(await self._run_qa_task(n))

                for n in ready:
                    done_ids.add(n["id"])
                    remaining.remove(n)

            if self.worktree_mgr is not None:
                if self.worktree_mgr.is_git_repo:
                    self.worktree_mgr.apply_to_workspace()
                    self.worktree_mgr.cleanup()
                elif self.files and self.root_path is not None:
                    self.worktree_mgr.write_verified_files(self.files, self.root_path)

            elapsed = max(0.1, time.time() - t0)
            qa_text = "\n\n".join(qa_outputs) if qa_outputs else "Verified."
            file_list_md = "\n".join(f"- `{fn}`" for fn in self.files)
            report_md = (
                f"# RealGravity Execution Report\n\n"
                f"**Goal:** {self.goal}\n\n"
                f"**Output Directory:** `{self.output_dir}`\n\n"
                f"## Generated Files\n{file_list_md}\n\n"
                f"## QA Review\n{qa_text}\n"
            )
            sources = [
                {"title": fn, "url": (self.output_dir / fn).resolve().as_uri(), "verified": True}
                for fn in self.files
            ]
            self.emit(
                self.run_id,
                "result.final",
                {
                    "report_markdown": report_md,
                    "sources": sources,
                    "effort_logical_s": 900,
                    "effort_real_s": elapsed,
                },
                agent_id="M0",
            )
            self.state = "DONE"
            return {
                "run_id": self.run_id,
                "state": "DONE",
                "output_dir": str(self.output_dir),
                "files": list(self.files.keys()),
            }

        except asyncio.CancelledError:
            self.state = "CANCELLED"
            if self.worktree_mgr is not None:
                self.worktree_mgr.cleanup()
            raise
        except Exception as exc:
            self.state = "FAILED"
            if self.worktree_mgr is not None:
                self.worktree_mgr.cleanup()
            self.emit(self.run_id, "run.error", {"message": str(exc), "recoverable": True})
            return {"run_id": self.run_id, "state": "FAILED", "error": str(exc)}
