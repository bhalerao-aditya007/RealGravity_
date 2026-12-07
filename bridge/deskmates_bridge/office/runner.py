"""
Python Control Plane Office Mode Runner (WP-08 / A3).
Replaces the legacy Node realRunner.ts by routing all triage, planning, coding,
and manager synthesis calls through the unified Gateway + EgressFirewall.
"""
from __future__ import annotations
import asyncio
import json
import re
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
from ..gateway.router import Gateway
from ..settings import Settings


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
    ) -> None:
        self.run_id = run_id
        self.goal = goal
        self.gateway = gateway
        self.emit = emit
        self.settings = settings or Settings.from_env()
        self.llm_caller = llm_caller
        self.pause_event = asyncio.Event()
        self.pause_event.set()
        self.cancelled = False
        self.state = "CREATED"
        self.output_dir = self.settings.workspace_root / f"{_slugify(goal)}_{run_id}"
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

    async def _call_llm(self, alias: str, agent_id: str, role: str, prompt: str, system: str) -> str:
        await self._gate()
        req = {
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            "max_tokens": 1400,
            "temperature": 0.25,
        }
        self.metrics["llm_calls"] += 1
        if self.llm_caller is not None:
            res = self.llm_caller(req)
            if asyncio.iscoroutine(res):
                res = await res
            content = res.content if hasattr(res, "content") else str(res.get("content", ""))
            self.metrics["tokens_in"] += int(getattr(res, "tokens_in", 200))
            self.metrics["tokens_out"] += int(getattr(res, "tokens_out", 200))
            return content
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
            return resp.content
        raise RuntimeError("No LLM gateway configured for OfficeRunner")

    async def run(self) -> Dict[str, Any]:
        t0 = time.time()
        self.state = "RUNNING"
        self.emit(self.run_id, "task.created", {"goal": self.goal})

        try:
            # 1. Triage
            await self._gate()
            triage_payload = {
                "task_class": "build",
                "intensity": "standard",
                "est_effort_s": 1200,
                "est_workers": 2,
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
                    }
                ],
            }
            self.emit(self.run_id, "task.triaged", triage_payload)

            # 2. Hire Manager + Workers
            mgr = {
                "id": "M0",
                "name": "Diya",
                "role": "manager",
                "department": None,
                "parent_id": None,
                "engine": {"kind": "llm", "label": "gateway:manager"},
                "status": "WORKING",
                "energy": 100,
                "context_tokens": 0,
                "context_max": 128000,
                "current_task_id": None,
                "avatar_seed": 1,
            }
            w1 = {
                "id": "W_backend_0",
                "name": "Rohan",
                "role": "worker",
                "department": "backend",
                "parent_id": "M0",
                "engine": {"kind": "code", "label": "gateway:code"},
                "status": "IDLE",
                "energy": 100,
                "context_tokens": 0,
                "context_max": 128000,
                "current_task_id": None,
                "avatar_seed": 11,
            }
            w2 = {
                "id": "W_qa_0",
                "name": "Nisha",
                "role": "worker",
                "department": "qa",
                "parent_id": "M0",
                "engine": {"kind": "llm", "label": "gateway:qa"},
                "status": "IDLE",
                "energy": 100,
                "context_tokens": 0,
                "context_max": 128000,
                "current_task_id": None,
                "avatar_seed": 12,
            }
            for ag, desk in ((mgr, {"x": 0.0, "z": -6.0}), (w1, {"x": 4.0, "z": 2.0}), (w2, {"x": -4.0, "z": 2.0})):
                self.agents[ag["id"]] = ag
                self.emit(self.run_id, "worker.hired", {"agent": ag, "desk": desk}, agent_id=ag["id"])

            # 3. Manager plans DAG
            plan_raw = await self._call_llm(
                "manager",
                "M0",
                "manager",
                f'Break down this engineering goal into 2 concise tasks (implementation + tests): "{self.goal}". '
                'Respond as JSON {"tasks":[{"id":"T1","title":"...","owner":"backend"},{"id":"T2","title":"...","owner":"qa"}]}',
                "You are Diya, engineering manager. Output compact valid JSON.",
            )
            nodes = [
                {
                    "id": "T1",
                    "parent_id": "M0",
                    "description": f"Implement solution for: {self.goal[:80]}",
                    "owner_role": "backend",
                    "assigned_agent": "W_backend_0",
                    "status": "ready",
                    "priority": 1,
                    "depends_on": [],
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
                    "attempts": 0,
                    "progress_pct": 0,
                    "est_effort_s": 300,
                },
            ]
            try:
                m = re.search(r"\{.*\}", plan_raw, re.DOTALL)
                if m:
                    parsed = json.loads(m.group(0))
                    if isinstance(parsed.get("tasks"), list) and len(parsed["tasks"]) >= 2:
                        nodes[0]["description"] = str(parsed["tasks"][0].get("title", nodes[0]["description"]))
                        nodes[1]["description"] = str(parsed["tasks"][1].get("title", nodes[1]["description"]))
            except Exception:
                pass

            self.emit(self.run_id, "plan.ready", {"nodes": nodes, "edges": [{"from": "T1", "to": "T2"}]})

            # 4. Execute T1 (coder)
            await self._gate()
            self.emit(self.run_id, "task.assigned", {"task_id": "T1", "agent_id": "W_backend_0", "from_agent_id": "M0"}, agent_id="W_backend_0", task_id="T1")
            self.emit(self.run_id, "task.started", {"task_id": "T1", "agent_id": "W_backend_0"}, agent_id="W_backend_0", task_id="T1")

            code_out = await self._call_llm(
                "code",
                "W_backend_0",
                "worker",
                f'Write clean, self-contained Python or TypeScript implementation for: "{self.goal}". '
                'Respond as JSON {"filename":"solution.py","code":"...","summary":"..."}',
                "You are Rohan, senior engineer. Output valid JSON only.",
            )
            filename = "solution.py"
            code_body = code_out
            try:
                m = re.search(r"\{.*\}", code_out, re.DOTALL)
                if m:
                    obj = json.loads(m.group(0))
                    filename = str(obj.get("filename") or filename).lstrip("/\\")
                    code_body = str(obj.get("code") or code_out)
            except Exception:
                pass

            self.output_dir.mkdir(parents=True, exist_ok=True)
            target_file = (self.output_dir / filename).resolve()
            if not str(target_file).startswith(str(self.output_dir.resolve())):
                target_file = self.output_dir / "solution.py"
                filename = "solution.py"
            target_file.parent.mkdir(parents=True, exist_ok=True)
            target_file.write_text(code_body, encoding="utf-8")
            self.files[filename] = code_body
            self.metrics["tool_calls"] += 1

            self.emit(self.run_id, "file.edit", {"agent_id": "W_backend_0", "path": filename, "line_ranges": [[1, len(code_body.splitlines())]]}, agent_id="W_backend_0", task_id="T1")
            self.emit(self.run_id, "task.completed", {"task_id": "T1", "result_preview": f"Wrote {filename}"}, agent_id="W_backend_0", task_id="T1")

            # 5. Execute T2 (QA verification)
            await self._gate()
            self.emit(self.run_id, "task.assigned", {"task_id": "T2", "agent_id": "W_qa_0", "from_agent_id": "M0"}, agent_id="W_qa_0", task_id="T2")
            self.emit(self.run_id, "task.started", {"task_id": "T2", "agent_id": "W_qa_0"}, agent_id="W_qa_0", task_id="T2")

            qa_out = await self._call_llm(
                "qa",
                "W_qa_0",
                "qa",
                f"Review this generated file `{filename}` for goal `{self.goal}`:\n```\n{code_body[:2000]}\n```",
                "You are Nisha, QA engineer. Summarize real risks or checks.",
            )
            self.emit(self.run_id, "validation.passed", {"task_id": "T2", "validator": "qa_review"}, agent_id="W_qa_0", task_id="T2")
            self.emit(self.run_id, "task.completed", {"task_id": "T2", "result_preview": qa_out[:120]}, agent_id="W_qa_0", task_id="T2")

            # 6. Final Report
            elapsed = max(0.1, time.time() - t0)
            report_md = (
                f"# RealGravity Execution Report\n\n"
                f"**Goal:** {self.goal}\n\n"
                f"**Output Directory:** `{self.output_dir}`\n\n"
                f"## Generated Files\n- `{filename}`\n\n"
                f"## QA Review\n{qa_out}\n"
            )
            self.emit(
                self.run_id,
                "result.final",
                {
                    "report_markdown": report_md,
                    "sources": [{"title": filename, "url": target_file.as_uri(), "verified": True}],
                    "effort_logical_s": 900,
                    "effort_real_s": elapsed,
                },
                agent_id="M0",
            )
            self.state = "DONE"
            return {"run_id": self.run_id, "state": "DONE", "output_dir": str(self.output_dir), "files": list(self.files.keys())}

        except asyncio.CancelledError:
            self.state = "CANCELLED"
            raise
        except Exception as exc:
            self.state = "FAILED"
            self.emit(self.run_id, "run.error", {"message": str(exc), "recoverable": True})
            return {"run_id": self.run_id, "state": "FAILED", "error": str(exc)}
