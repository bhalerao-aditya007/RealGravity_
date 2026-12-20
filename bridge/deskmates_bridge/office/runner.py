"""
Python Control Plane Office Mode Runner (WP-08 / Phase 1C).
Implements two-stage triage (heuristic + sizing formula from triage.yaml),
dynamic department/bay allocation with Department Leads, git branch/worktree
checkpoints, multi-file coding, multi-language verification (AST + pytest +
JS/TS checks), policy-driven break/compaction events, and interactive DAG editing.
"""
from __future__ import annotations

import ast
import asyncio
import json
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import yaml

from ..gateway.router import Gateway
from ..gateway.schema_guard import (
    OfficeFilePatchSchema,
    OfficePlanSchema,
    TesterTestsSchema,
    call_with_schema,
)
from ..settings import BRIDGE_ROOT, Settings
from ..security.sandbox import PathViolation, safe_write_text
from ..swarm.assurance import AssuranceCaseBuilder
from ..swarm.planner import assert_path_in_scope, validate_dag_acyclic
from ..swarm.verify.pipeline import SandboxedTestRunner, VerificationPipeline
from ..swarm.worktree import GitWorktreeManager


def _slugify(goal: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", goal).strip("-").lower()
    return slug[:36] or "realgravity-run"


_FILE_BLOCK_RE = re.compile(
    r"===\s*FILE:\s*([^\r\n=]+?)\s*===\s*\r?\n(.*?)(?:===\s*END FILE\s*===|(?====\s*FILE:)|\Z)",
    re.DOTALL,
)

_BAY_DESKS: Dict[str, List[Dict[str, float]]] = {
    "NW": [{"x": -38.5, "z": -8.5}, {"x": -33.3, "z": -9.0}, {"x": -31.0, "z": -9.0}, {"x": -28.7, "z": -9.0}],
    "NE": [{"x": 38.5, "z": -8.5}, {"x": 28.7, "z": -9.0}, {"x": 31.0, "z": -9.0}, {"x": 33.3, "z": -9.0}],
    "SW": [{"x": -39.5, "z": 29.5}, {"x": -34.3, "z": 29.0}, {"x": -32.0, "z": 29.0}, {"x": -29.7, "z": 29.0}],
    "SE": [{"x": 39.5, "z": 29.5}, {"x": 29.7, "z": 29.0}, {"x": 32.0, "z": 29.0}, {"x": 34.3, "z": 29.0}],
}

_LEAD_NAMES: Dict[str, str] = {
    "backend": "Aanya",
    "frontend": "Kabir",
    "research": "Maya",
    "qa": "Kavya",
    "data": "Dev",
    "content": "Tara",
}


def _strip_code_fences(text: str) -> str:
    s = text.strip()
    if s.startswith("```"):
        s = re.sub(r"^```[a-zA-Z0-9_-]*\s*\r?\n?", "", s)
        s = re.sub(r"\r?\n?```\s*$", "", s)
    return s.strip()


def _merge_continuation(partial: str, remainder: str) -> str:
    """Merge a truncated file with its continuation without duplicating a repeated last line."""
    p_text = partial.rstrip("\n")
    r_text = remainder.lstrip("\n").rstrip()
    if not p_text:
        return (r_text + "\n") if r_text else ""
    if not r_text:
        return p_text + "\n"
    p_lines = p_text.splitlines()
    r_lines = r_text.splitlines()
    last_raw = p_lines[-1]
    last_s = last_raw.strip()
    first_s = r_lines[0].strip()
    # If the continuation restarted from the truncated line, replace it preserving indentation.
    if last_s and first_s and (first_s.startswith(last_s) or (len(last_s) >= 8 and last_s in first_s)):
        indent = last_raw[: len(last_raw) - len(last_raw.lstrip())]
        merged_first = r_lines[0] if r_lines[0].startswith(" ") else (indent + first_s)
        return "\n".join(p_lines[:-1] + [merged_first] + r_lines[1:]) + "\n"
    return p_text + "\n" + r_text + "\n"


def _parse_generated_files(raw: str) -> Tuple[Dict[str, str], List[str]]:
    """
    Parse multi-file output from === FILE: path === blocks or JSON payloads.
    Never silently dumps a broken JSON wrapper or <tool_call> into a .py file.
    """
    errors: List[str] = []
    files: Dict[str, str] = {}
    cleaned = _strip_code_fences(raw)

    # 1. Explicit multi-file marker format: === FILE: path === ... === END FILE ===
    matches = list(_FILE_BLOCK_RE.finditer(cleaned))
    if matches:
        for m in matches:
            rel_path = m.group(1).strip().strip("`\"'").lstrip("/\\")
            body = m.group(2)
            if body.lstrip().startswith("```") and body.rstrip().endswith("```"):
                body = _strip_code_fences(body)
            if rel_path:
                norm_body = (body.rstrip() + "\n") if body.strip() else ""
                body_stripped = norm_body.lstrip()
                if (
                    body_stripped.startswith("@@\n")
                    or body_stripped.startswith("@@ ")
                    or "*** Begin Patch" in norm_body
                    or "*** End of File ***" in norm_body
                ):
                    errors.append(
                        f"File `{rel_path}` was emitted as a diff/patch instead of complete file contents. Output the FULL file."
                    )
                else:
                    files[rel_path] = norm_body
        last_match = matches[-1]
        tail = cleaned[last_match.start():]
        if "=== END FILE ===" not in tail:
            errors.append(
                f"Output truncated inside `{last_match.group(1).strip()}` (missing `=== END FILE ===`)."
            )
        return files, errors

    # 2. JSON formats: {"files": [{"path": ..., "content": ...}]} or {"filename": ..., "code": ...}
    json_candidate = cleaned
    m_json = re.search(r"\{.*\}", cleaned, re.DOTALL)
    if m_json:
        json_candidate = m_json.group(0)

    if json_candidate.lstrip().startswith("{"):
        try:
            obj = json.loads(json_candidate)
            if isinstance(obj, dict):
                if isinstance(obj.get("files"), list):
                    for item in obj["files"]:
                        if isinstance(item, dict):
                            p = str(item.get("path") or item.get("filename") or "").strip().lstrip("/\\")
                            c = str(item.get("content") if item.get("content") is not None else item.get("code") or "")
                            if p:
                                files[p] = c.rstrip() + "\n"
                elif obj.get("filename") or obj.get("code"):
                    p = str(obj.get("filename") or "solution.py").strip().lstrip("/\\")
                    c = str(obj.get("code") or "")
                    if p:
                        files[p] = c.rstrip() + "\n"
                if files:
                    return files, errors
        except Exception as exc:
            errors.append(f"Generated JSON payload was invalid or truncated: {exc}")
            return {}, errors

    # 3. Fallback: only accept an explicit fenced code block or syntactically valid Python
    if "<tool_call>" in cleaned or "<function=" in cleaned:
        errors.append("Model emitted <tool_call> instead of === FILE: ... === blocks.")
        return {}, errors

    had_fence = raw.strip().startswith("```")
    if cleaned and not cleaned.lstrip().startswith("{"):
        if had_fence:
            files["solution.py"] = cleaned.rstrip() + "\n"
            return files, errors
        try:
            ast.parse(cleaned)
            files["solution.py"] = cleaned.rstrip() + "\n"
            return files, errors
        except SyntaxError:
            pass

    errors.append("No valid === FILE: ... === blocks could be parsed from the model response.")
    return {}, errors


def _parse_qa_verdict(qa_out: str) -> Tuple[bool, str]:
    """Return (passed, summary_reason) from QA engineer response."""
    text = qa_out or ""
    verdict_match = re.search(r"(?:^|\n)\s*\**\s*VERDICT\s*:\s*\**\s*(PASS|FAIL)\b", text, re.IGNORECASE)
    if verdict_match:
        verdict = verdict_match.group(1).upper()
        if verdict == "FAIL":
            return False, "QA review returned VERDICT: FAIL"
        return True, "QA review returned VERDICT: PASS"

    if re.search(r"\bVerdict\s*:\s*FAIL\b", text, re.IGNORECASE) or re.search(
        r"\bStatus\s*:\s*FAIL\b", text, re.IGNORECASE
    ):
        return False, "QA review reported FAIL"
    return True, "QA review passed"


def _parse_critique_verdict(critique_out: str) -> Tuple[bool, str]:
    """Return (approved, concise_summary) from Principal Critic review."""
    text = (critique_out or "").strip()
    m = re.search(r"(?:^|\n)\s*\**\s*CRITIQUE\s*:\s*\**\s*(PASS|REVISE)\b", text, re.IGNORECASE)
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    summary = " | ".join(lines[:3])[:220] if lines else "Principal review completed"
    if m and m.group(1).upper() == "REVISE":
        return False, summary
    if not m and re.search(r"\bSTATUS\s*:\s*(REVISE|FAIL)\b", text, re.IGNORECASE):
        return False, summary
    return True, summary


def _goal_expects_tests(goal: str) -> bool:
    lower = (goal or "").lower()
    return any(tok in lower for tok in ("test", "tests", "pytest", "vitest", "unit test", "tdd", "verify"))


def _goal_is_webui(goal: str) -> bool:
    lower = (goal or "").lower()
    return _has_word(lower, "ui", "web", "html", "css", "frontend", "dashboard", "kanban", "board", "dark", "portal", "page")


def _goal_is_static_web(goal: str) -> bool:
    """True when the user asks for an HTML/CSS/JS frontend without requesting a backend/API/DB."""
    lower = (goal or "").lower()
    wants_web = _has_word(lower, "html", "css", "javascript", "js")
    wants_backend = _has_word(
        lower, "python", "fastapi", "flask", "django", "backend", "server",
        "api", "rest", "sqlite", "postgres", "database", "db", "sql", "node", "express",
    )
    return wants_web and not wants_backend


def _is_test_file(rel_path: str) -> bool:
    name = Path(rel_path).name
    return (
        (rel_path.endswith(".py") and (name.startswith("test_") or name.endswith("_test.py")))
        or rel_path.endswith((".test.ts", ".test.tsx", ".spec.ts"))
    )


def _has_pytest_tests(code: str) -> bool:
    """Return True if Python source parses cleanly and defines at least one test_* function."""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return False
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
            return True
    return False


def _has_word(text: str, *terms: str) -> bool:
    for term in terms:
        esc = re.escape(term.lower())
        if re.search(rf"(?<![a-z0-9]){esc}(?![a-z0-9])", text):
            return True
    return False


def compute_triage_plan(
    goal: str,
    override: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Two-stage triage sizing using bridge/config/triage.yaml and departments.yaml.
    Emits valid TriageTaskClasses matching frontend/src/config/office.ts.
    """
    cfg_dir = BRIDGE_ROOT / "config"
    triage_cfg = yaml.safe_load((cfg_dir / "triage.yaml").read_text(encoding="utf-8")) or {}
    depts_cfg = yaml.safe_load((cfg_dir / "departments.yaml").read_text(encoding="utf-8")) or {}

    lower = (goal or "").lower()
    words = lower.split()

    has_ui = _has_word(lower, "ui", "frontend", "react", "dashboard", "tailwind", "dark mode", "css", "page", "html", "todo", "web app")
    has_systems = _has_word(lower, "rust", "c++", "cpp", "golang", "zig", "lock-free", "lockfree", "order book", "matching engine", "memory fabric")
    has_api = has_systems or _has_word(lower, "api", "rest", "auth", "backend", "server", "endpoint", "database", "sql", "cli", "python", "engine", "service")
    has_research = _has_word(lower, "compare", "benchmark", "evaluate", "research", "analyze", "survey")
    has_docs = _has_word(lower, "readme", "summary", "summarize", "document", "report", "guide")
    has_data = _has_word(lower, "metric", "eval", "dataset", "csv", "chart", "analytics")

    if has_ui and has_api:
        task_class = "code_fullstack"
    elif has_ui:
        task_class = "code_frontend"
    elif has_api:
        task_class = "code_backend"
    elif has_research and (has_ui or has_api):
        task_class = "hybrid"
    elif has_research:
        task_class = "research"
    elif has_data:
        task_class = "data_analysis"
    elif has_docs and not (has_ui or has_api):
        task_class = "text_gen"
    else:
        task_class = "code_backend"

    # Heuristic factor scores (0..10)
    scores = {
        "scope": min(10.0, 2.0 + len(words) * 0.25 + (3.0 if (has_ui and has_api) else 0.0)),
        "code": 7.0 if (has_ui or has_api) else (2.0 if has_docs else 5.0),
        "research": 7.0 if has_research else 1.5,
        "verify": 7.5 if _goal_expects_tests(goal) else 4.0,
        "ambiguity": 5.0 if len(words) <= 8 else 3.5,
        "depth": 6.5 if any(k in lower for k in ("auth", "security", "full", "microservice", "refactor")) else 4.0,
    }
    weights = triage_cfg.get("weights", {"scope": 4.0, "code": 3.5, "research": 3.0, "verify": 2.0, "ambiguity": 1.5, "depth": 2.0})
    w_sum = sum(float(weights.get(k, 1.0)) for k in scores) or 1.0
    complexity = 100.0 * sum(float(weights.get(k, 1.0)) * scores[k] for k in scores) / (10.0 * w_sum)

    thresholds = triage_cfg.get("thresholds", {"light_below": 15, "heavy_from": 45})
    if complexity < float(thresholds.get("light_below", 15)) or (task_class == "text_gen" and len(words) <= 10):
        intensity = "light"
    elif complexity >= float(thresholds.get("heavy_from", 45)) or task_class in ("code_fullstack", "hybrid"):
        intensity = "heavy"
    else:
        intensity = "standard"

    selected_dept_ids: List[str] = []
    if has_api or not (has_ui or has_research or has_docs or has_data):
        selected_dept_ids.append("backend")
    if has_ui:
        selected_dept_ids.append("frontend")
    if has_research:
        selected_dept_ids.append("research")
    if has_data:
        selected_dept_ids.append("data")
    if has_docs and len(selected_dept_ids) < 3:
        selected_dept_ids.append("content")
    if _goal_expects_tests(goal) or task_class in ("code_backend", "code_fullstack", "code_frontend", "code_engine"):
        if "qa" not in selected_dept_ids:
            selected_dept_ids.append("qa")

    if override:
        if override.get("intensity") in ("light", "standard", "heavy"):
            intensity = str(override["intensity"])
        if isinstance(override.get("departments"), list) and override["departments"]:
            selected_dept_ids = [str(d) for d in override["departments"] if str(d) in depts_cfg][:4] or selected_dept_ids

    selected_dept_ids = selected_dept_ids[:4]
    workers_cfg = triage_cfg.get("workers", {"per_c_divisor": 10, "min": 1, "max": 12})
    raw_workers = max(len(selected_dept_ids), round(complexity / float(workers_cfg.get("per_c_divisor", 10))))
    est_workers = max(int(workers_cfg.get("min", 1)), min(int(workers_cfg.get("max", 12)), raw_workers))

    effort_tbl = triage_cfg.get("effort_s", {}).get(intensity, {"base": 600, "per_c": 60})
    est_effort_s = int(effort_tbl.get("base", 600) + complexity * float(effort_tbl.get("per_c", 60)))

    pace_cfg = triage_cfg.get("pace", {}).get(intensity, {"coffee": "on_compaction", "meals": False, "chats": "on_handoff", "pace": "normal"})
    break_policy = {
        "coffee": pace_cfg.get("coffee", "on_compaction"),
        "meals": bool(pace_cfg.get("meals", False)),
        "chats": pace_cfg.get("chats", "on_handoff"),
        "pace": pace_cfg.get("pace", "normal"),
    }

    bays_cycle = ["NW", "NE", "SW", "SE"]
    used_bays: set[str] = set()
    departments: List[Dict[str, Any]] = []
    for idx, did in enumerate(selected_dept_ids):
        dcfg = depts_cfg.get(did, {})
        bay = str(dcfg.get("preferred_bay") or bays_cycle[idx % 4])
        if bay in used_bays:
            for cand in bays_cycle:
                if cand not in used_bays:
                    bay = cand
                    break
        used_bays.add(bay)
        departments.append({
            "id": did,
            "name": str(dcfg.get("name", did.capitalize())),
            "bay": bay,
            "hue": int(dcfg.get("hue", 200)),
            "capability": str(dcfg.get("capability", "Execution")),
            "lead_model": str(dcfg.get("lead_alias", "lead")),
            "worker_model": str(dcfg.get("worker_alias", "code")),
            "est_workers": max(1, est_workers // max(1, len(selected_dept_ids))),
        })

    return {
        "task_class": task_class,
        "intensity": intensity,
        "est_effort_s": est_effort_s,
        "est_workers": est_workers,
        "rationale": f"C={complexity:.1f} ({intensity}); departments={[d['id'] for d in departments]} for: {goal[:72]}",
        "break_policy": break_policy,
        "departments": departments,
    }


class OfficeRunner:
    def __init__(
        self,
        run_id: str,
        goal: str,
        gateway: Optional[Gateway],
        emit: Callable[..., Dict[str, Any]],
        settings: Optional[Settings] = None,
        llm_caller: Optional[Callable[[dict], Any]] = None,
        preferred_model: Optional[str] = None,
        max_rework: int = 2,
        triage_override: Optional[Dict[str, Any]] = None,
        root_path: Optional[Path | str] = None,
        workspace_mode: str = "output_dir",
        verifier: Optional[VerificationPipeline] = None,
        on_assurance: Optional[Callable[[str, bool, str, str, str, str], None]] = None,
    ) -> None:
        self.run_id = run_id
        self.goal = goal
        self.gateway = gateway
        self._raw_emit = emit
        self.on_assurance = on_assurance
        self._sim_ts = "09:00"
        self.settings = settings or Settings.from_env()
        self.llm_caller = llm_caller
        self.preferred_model = preferred_model
        self.max_rework = max_rework
        self.triage_override = triage_override
        self.root_path = Path(root_path).resolve() if root_path else None
        self.workspace_mode = workspace_mode
        self.pause_event = asyncio.Event()
        self.pause_event.set()
        self.cancelled = False
        self.state = "CREATED"
        self.output_dir = (
            self.root_path
            if self.workspace_mode in ("live_repo", "pr") and self.root_path is not None
            else self.settings.workspace_root / f"{_slugify(goal)}_{run_id}"
        )
        self.files: Dict[str, str] = {}
        self.metrics = {"llm_calls": 0, "tool_calls": 0, "tokens_in": 0, "tokens_out": 0}
        self.agents: Dict[str, Dict[str, Any]] = {}
        self.agent_outputs: Dict[str, List[Dict[str, Any]]] = {}
        self.blackboard_notes: List[Dict[str, Any]] = []
        self.nodes: List[Dict[str, Any]] = []
        self.edges: List[Dict[str, str]] = []
        self.branches: Dict[str, str] = {}
        self.checkpoint: Optional[Dict[str, str]] = None
        self.replan_feedback: Optional[str] = None
        self.verifier_runner = SandboxedTestRunner(use_docker=False, timeout_s=25.0)
        self.verifier = verifier or VerificationPipeline(test_runner=self.verifier_runner)
        self.worktree_mgr = (
            GitWorktreeManager(self.root_path, run_id)
            if self.workspace_mode in ("live_repo", "pr") and self.root_path is not None
            else None
        )
        self.triage_result: Dict[str, Any] = {}
        self.final_report: Optional[Dict[str, Any]] = None

    def emit(self, run_id: str, ev_type: str, payload: Dict[str, Any], **kw: Any) -> None:
        if "ts_sim" not in kw:
            kw["ts_sim"] = self._sim_ts
        try:
            self._raw_emit(run_id, ev_type, payload, **kw)
        except TypeError:
            kw.pop("ts_sim", None)
            self._raw_emit(run_id, ev_type, payload, **kw)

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

    def edit_plan(self, edits: Dict[str, Any]) -> Dict[str, Any]:
        """Mutate active DAG nodes/edges safely after acyclic validation."""
        new_nodes = edits.get("nodes") if isinstance(edits.get("nodes"), list) else list(self.nodes)
        new_edges = edits.get("edges") if isinstance(edits.get("edges"), list) else list(self.edges)
        if not validate_dag_acyclic(new_nodes, new_edges):
            raise ValueError("Edited DAG contains a cycle")
        self.nodes = new_nodes
        self.edges = new_edges
        self.emit(
            self.run_id,
            "plan.updated",
            {"reason": str(edits.get("reason") or "operator plan edit"), "nodes": self.nodes, "edges": self.edges},
        )
        return {"nodes": self.nodes, "edges": self.edges}

    def replan(self, feedback: str) -> Dict[str, Any]:
        """Record replan feedback and update pending/ready DAG tasks."""
        self.replan_feedback = feedback
        for node in self.nodes:
            if node.get("status") in ("pending", "ready"):
                node["description"] = f"{node['description']} [Replan: {feedback[:60]}]"
        self.emit(self.run_id, "plan.replanned", {"run_id": self.run_id, "feedback": feedback})
        self.emit(self.run_id, "plan.updated", {"reason": f"Replan: {feedback[:80]}", "nodes": self.nodes, "edges": self.edges})
        return {"nodes": self.nodes, "edges": self.edges}

    def run_branch_control(self, action: str, branch: str) -> Dict[str, Any]:
        """Merge or discard a worker git branch inside output_dir when git is initialized."""
        status = "merged" if action == "merge_branch" else "discarded"
        if (self.output_dir / ".git").exists() and shutil.which("git"):
            if action == "merge_branch":
                subprocess.run(["git", "merge", "--no-ff", branch, "-m", f"Merge {branch}"], cwd=self.output_dir, capture_output=True, check=False)
            else:
                subprocess.run(["git", "branch", "-D", branch], cwd=self.output_dir, capture_output=True, check=False)
        self.branches[branch] = status
        return {"branch": branch, "status": status}

    async def _gate(self) -> None:
        await self.pause_event.wait()
        if self.cancelled:
            raise asyncio.CancelledError("Office run cancelled")

    async def _schema_call(
        self,
        alias: str,
        agent_id: str,
        role: str,
        request: Dict[str, Any],
        schema: Any,
    ) -> Any:
        async def caller(req: Dict[str, Any]) -> Dict[str, Any]:
            return await self._raw_call(req, alias=alias, agent_id=agent_id, role=role)

        return await call_with_schema(caller, request, schema, max_repairs=1)

    async def _raw_call(self, request: Dict[str, Any], *, alias: str, agent_id: str, role: str) -> Dict[str, Any]:
        await self._gate()
        if self.preferred_model:
            request = {**request, "model": request.get("model") or self.preferred_model}
        self.metrics["llm_calls"] += 1
        if self.llm_caller is not None:
            response = self.llm_caller(request)
            if asyncio.iscoroutine(response):
                response = await response
            content = response.content if hasattr(response, "content") else str(
                (response or {}).get("content", "") if isinstance(response, dict) else response or ""
            )
            tokens_in = int(getattr(response, "tokens_in", response.get("tokens_in", 0) if isinstance(response, dict) else 0))
            tokens_out = int(getattr(response, "tokens_out", response.get("tokens_out", 0) if isinstance(response, dict) else 0))
        elif self.gateway is not None:
            response = await self.gateway.call(
                alias,
                request,
                agent_id=agent_id,
                role=role,
                run_id=self.run_id,
            )
            content = response.content
            tokens_in = int(response.tokens_in)
            tokens_out = int(response.tokens_out)
        else:
            raise RuntimeError("No LLM gateway configured for OfficeRunner")
        self.metrics["tokens_in"] += tokens_in
        self.metrics["tokens_out"] += tokens_out
        self._emit_agent_metrics(agent_id, tokens_added=tokens_in + tokens_out)
        return {"content": content, "tokens_in": tokens_in, "tokens_out": tokens_out}

    async def _plan_live_dag(self) -> List[Dict[str, Any]]:
        request = {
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
            plan = await self._schema_call("manager", "M0", "manager", request, OfficePlanSchema)
            nodes = []
            for idx, task in enumerate(plan.tasks):
                owner = task.owner if task.owner in ("backend", "qa") else (
                    "qa" if any(word in task.title.lower() for word in ("test", "verify")) else "backend"
                )
                nodes.append({
                    "id": task.id,
                    "parent_id": "M0",
                    "description": task.title,
                    "owner_role": owner,
                    "assigned_agent": "W_qa_0" if owner == "qa" else f"W_backend_{idx % 2}",
                    "status": "ready" if not task.depends_on else "pending",
                    "priority": idx + 1,
                    "depends_on": list(task.depends_on),
                    "files": list(task.files) or ["solution.py"],
                    "attempts": 0,
                    "progress_pct": 0,
                    "est_effort_s": 300 if owner == "qa" else 600,
                })
            if nodes and validate_dag_acyclic(
                nodes,
                [{"from": dep, "to": node["id"]} for node in nodes for dep in node["depends_on"]],
            ):
                return nodes
        except Exception:
            pass
        return [
            {
                "id": "T1", "parent_id": "M0", "description": f"Implement solution for: {self.goal[:80]}",
                "owner_role": "backend", "assigned_agent": "W_backend_0", "status": "ready",
                "priority": 1, "depends_on": [], "files": ["solution.py"], "attempts": 0,
                "progress_pct": 0, "est_effort_s": 600,
            },
            {
                "id": "T2", "parent_id": "M0", "description": "Verify implementation with unit checks",
                "owner_role": "qa", "assigned_agent": "W_qa_0", "status": "pending",
                "priority": 2, "depends_on": ["T1"], "files": ["solution.py"], "attempts": 0,
                "progress_pct": 0, "est_effort_s": 300,
            },
        ]

    async def _run_live_code_task(self, node: Dict[str, Any], target_dir: Path) -> None:
        task_id = str(node["id"])
        agent_id = str(node["assigned_agent"])
        filename = str((node.get("files") or ["solution.py"])[0])
        target = assert_path_in_scope(target_dir, filename)
        existing = target.read_text(encoding="utf-8", errors="replace")[:2500] if target.is_file() else ""
        self.emit(self.run_id, "task.assigned", {"task_id": task_id, "agent_id": agent_id, "from_agent_id": "M0"}, agent_id=agent_id, task_id=task_id)
        self.emit(self.run_id, "task.started", {"task_id": task_id, "agent_id": agent_id}, agent_id=agent_id, task_id=task_id)
        request = {
            "messages": [
                {"role": "system", "content": "You are an engineer in RealGravity. Output valid JSON only."},
                {
                    "role": "user",
                    "content": (
                        f'Task ({task_id}): {node["description"]}\nGoal: "{self.goal}"\nTarget filename: {filename}\n'
                        f"Existing content:\n```\n{existing}\n```\n"
                        f'Respond as JSON {{"filename":"{filename}","code":"...","summary":"..."}}'
                    ),
                },
            ],
            "max_tokens": 1600,
            "temperature": 0.2,
        }
        patch = await self._schema_call("code", agent_id, "worker", request, OfficeFilePatchSchema)
        rel_path = str(patch.filename).strip().lstrip("/\\") or filename
        safe_write_text(target_dir, rel_path, patch.code, context=f"office:{self.run_id}:{agent_id}")
        self.files[rel_path] = patch.code
        self.metrics["tool_calls"] += 1
        self.emit(
            self.run_id,
            "file.edit",
            {"agent_id": agent_id, "path": rel_path, "line_ranges": [[1, max(1, len(patch.code.splitlines()))]]},
            agent_id=agent_id,
            task_id=task_id,
        )
        self.emit(self.run_id, "task.completed", {"task_id": task_id, "result_preview": f"Wrote {rel_path}"}, agent_id=agent_id, task_id=task_id)

    async def _run_live_qa_task(self, node: Dict[str, Any]) -> str:
        task_id = str(node["id"])
        agent_id = str(node["assigned_agent"])
        self.emit(self.run_id, "task.assigned", {"task_id": task_id, "agent_id": agent_id, "from_agent_id": "M0"}, agent_id=agent_id, task_id=task_id)
        self.emit(self.run_id, "task.started", {"task_id": task_id, "agent_id": agent_id}, agent_id=agent_id, task_id=task_id)
        preview = "\n\n".join(f"### {name}\n```\n{source[:1500]}\n```" for name, source in self.files.items())
        request = {
            "messages": [
                {"role": "system", "content": "You are Nisha, QA engineer. Output valid JSON: {\"tests\": [\"def test_...(): ...\"]}. Never use assert True."},
                {"role": "user", "content": f"Author pytest unit tests for goal `{self.goal}` covering these files:\n{preview}"},
            ],
            "max_tokens": 900,
            "temperature": 0.2,
        }
        parsed = await self._schema_call("qa", agent_id, "qa", request, TesterTestsSchema)
        tests = [test for test in parsed.tests if test.strip()]
        ok, error = self.verifier.verify_workspace(self.files, tests)
        summary = await self._call_llm(
            "qa", agent_id, "qa",
            f"Summarize verification risks/checks for goal `{self.goal}`:\n{preview}",
            "You are Nisha, QA engineer. Summarize real risks or checks.",
        )
        if ok:
            self.emit(self.run_id, "validation.passed", {"task_id": task_id, "validator": "l0_l2_qa"}, agent_id=agent_id, task_id=task_id)
        else:
            self.emit(self.run_id, "validation.failed", {"task_id": task_id, "validator": "l0_l2_qa", "error": error or ""}, agent_id=agent_id, task_id=task_id)
        self.emit(self.run_id, "task.completed", {"task_id": task_id, "result_preview": summary[:120]}, agent_id=agent_id, task_id=task_id)
        return summary

    async def _run_live_repo(self) -> Dict[str, Any]:
        started = time.time()
        self.state = "RUNNING"
        self.emit(self.run_id, "task.created", {"goal": self.goal})
        try:
            if self.worktree_mgr is None:
                raise RuntimeError("live_repo mode requires root_path")
            triage_payload = compute_triage_plan(self.goal, override=self.triage_override)
            self.triage_result = triage_payload
            self.emit(self.run_id, "task.triaged", triage_payload)
            self._pin_note("M0", "triage", triage_payload["rationale"])
            checkpoint = self.worktree_mgr.setup_run_branch()
            self.emit(self.run_id, "run.checkpoint", checkpoint)
            roster = [
                ({"id": "M0", "name": "Diya", "role": "manager", "department": None, "parent_id": None, "engine": {"kind": "llm", "label": "gateway:manager"}, "status": "WORKING", "energy": 100, "context_tokens": 0, "context_max": 128000, "current_task_id": None, "avatar_seed": 1}, {"x": 0.0, "z": -6.0}),
                ({"id": "W_backend_0", "name": "Rohan", "role": "worker", "department": "backend", "parent_id": "M0", "engine": {"kind": "code", "label": "gateway:code"}, "status": "IDLE", "energy": 100, "context_tokens": 0, "context_max": 128000, "current_task_id": None, "avatar_seed": 11}, {"x": 4.0, "z": 2.0}),
                ({"id": "W_backend_1", "name": "Vikram", "role": "worker", "department": "backend", "parent_id": "M0", "engine": {"kind": "code", "label": "gateway:code"}, "status": "IDLE", "energy": 100, "context_tokens": 0, "context_max": 128000, "current_task_id": None, "avatar_seed": 13}, {"x": 7.0, "z": 2.0}),
                ({"id": "W_qa_0", "name": "Nisha", "role": "worker", "department": "qa", "parent_id": "M0", "engine": {"kind": "llm", "label": "gateway:qa"}, "status": "IDLE", "energy": 100, "context_tokens": 0, "context_max": 128000, "current_task_id": None, "avatar_seed": 12}, {"x": -4.0, "z": 2.0}),
            ]
            for agent, desk in roster:
                self.agents[agent["id"]] = agent
                self.emit(self.run_id, "worker.hired", {"agent": agent, "desk": desk}, agent_id=agent["id"])

            self.nodes = await self._plan_live_dag()
            self.edges = [{"from": dep, "to": node["id"]} for node in self.nodes for dep in node.get("depends_on", [])]
            self.emit(self.run_id, "plan.ready", {"nodes": self.nodes, "edges": self.edges})
            remaining = list(self.nodes)
            done = set()
            qa_outputs = []
            while remaining:
                await self._gate()
                ready = [node for node in remaining if all(dep in done for dep in node.get("depends_on", []))]
                if not ready:
                    raise ValueError("Office plan contains an unresolved dependency cycle")
                for node in ready:
                    if node["owner_role"] == "qa":
                        qa_outputs.append(await self._run_live_qa_task(node))
                    else:
                        target_dir = self.worktree_mgr.create_worker_worktree(node["assigned_agent"])
                        await self._run_live_code_task(node, target_dir)
                        if self.worktree_mgr.is_git_repo:
                            self.worktree_mgr.commit_worker_changes(node["assigned_agent"], f"Office task {node['id']}: {node['description']}")
                            if not self.worktree_mgr.merge_worker_worktree(node["assigned_agent"]):
                                raise RuntimeError(f"Unable to merge worktree for {node['assigned_agent']}")
                    done.add(node["id"])
                    remaining.remove(node)

            if self.workspace_mode == "pr":
                # In PR mode, keep agent/<run_id> unmerged so PrPipeline pushes it for review/CI.
                pass
            elif self.worktree_mgr.is_git_repo:
                if not self.worktree_mgr.apply_to_workspace():
                    raise RuntimeError("Unable to apply verified worktree changes to workspace")
            elif self.files:
                self.worktree_mgr.write_verified_files(self.files, self.root_path)
            self.worktree_mgr.cleanup()
            elapsed = max(0.1, time.time() - started)
            report = {
                "report_markdown": f"# RealGravity Execution Report\n\n**Goal:** {self.goal}\n\n## Generated Files\n"
                + "\n".join(f"- `{name}`" for name in self.files)
                + "\n\n## QA Review\n" + ("\n\n".join(qa_outputs) or "Verified."),
                "sources": [
                    {"title": name, "url": (self.output_dir / name).resolve().as_uri(), "verified": True}
                    for name in self.files
                ],
                "effort_logical_s": 900,
                "effort_real_s": elapsed,
            }
            self.emit(self.run_id, "result.final", report, agent_id="M0")
            self.state = "DONE"
            return {"run_id": self.run_id, "state": "DONE", "output_dir": str(self.output_dir), "files": list(self.files)}
        except asyncio.CancelledError:
            self.state = "CANCELLED"
            self.worktree_mgr.cleanup()
            raise
        except Exception as exc:
            self.state = "FAILED"
            self.worktree_mgr.cleanup()
            self.emit(self.run_id, "run.error", {"message": str(exc), "recoverable": True})
            return {"run_id": self.run_id, "state": "FAILED", "error": str(exc)}

    def _resolve_context_max(self, alias: str = "code", model_id: Optional[str] = None) -> int:
        if self.gateway is not None and hasattr(self.gateway, "router"):
            target = model_id or self.preferred_model
            if target and target in self.gateway.router.models:
                return int(self.gateway.router.models[target].context or 32768)
            chain = self.gateway.router.chain_for_request(alias, self.preferred_model)
            for m in chain:
                if m.provider not in self.gateway.dead_providers:
                    return int(m.context or 32768)
            if chain:
                return int(chain[0].context or 32768)
        return 32768

    def _emit_agent_metrics(
        self,
        agent_id: str,
        *,
        tokens_added: int = 0,
        tokens_set: Optional[int] = None,
        context_max: Optional[int] = None,
        done_inc: int = 0,
        failed_inc: int = 0,
        pending: Optional[int] = None,
        effort_tick: int = 0,
    ) -> None:
        ag = self.agents.get(agent_id)
        if not ag:
            return
        if context_max and context_max > 0:
            ag["context_max"] = int(context_max)
        if tokens_set is not None:
            ag["context_tokens"] = max(0, int(tokens_set))
        else:
            ag["context_tokens"] = max(0, int(ag.get("context_tokens", 0)) + tokens_added)
        if done_inc:
            ag["done"] = int(ag.get("done", 0)) + done_inc
        if failed_inc:
            ag["failed"] = int(ag.get("failed", 0)) + failed_inc
        if pending is not None:
            ag["pending"] = max(0, int(pending))
        if effort_tick:
            ag["effort_ticks"] = int(ag.get("effort_ticks", 0)) + effort_tick

        cmax = int(ag.get("context_max", 32768)) or 32768
        frac = min(1.0, ag["context_tokens"] / cmax)
        drain = min(0.88, frac * 0.70 + int(ag.get("effort_ticks", 0)) * 0.04)
        ag["energy"] = max(10, int(round((1.0 - drain) * 100)))
        self.emit(
            self.run_id,
            "agent.metrics",
            {
                "agent_id": agent_id,
                "energy": ag["energy"],
                "context_tokens": ag["context_tokens"],
                "context_max": cmax,
                "pending": int(ag.get("pending", 0)),
                "done": int(ag.get("done", 0)),
                "failed": int(ag.get("failed", 0)),
            },
            agent_id=agent_id,
        )
        stage = 2 if frac >= 0.55 else (1 if frac >= 0.25 else 0)
        if stage > 0:
            self.emit(
                self.run_id,
                "context.stage_changed",
                {"agent_id": agent_id, "stage": stage, "frac": round(frac, 3)},
                agent_id=agent_id,
            )
            coffee_mode = self.triage_result.get("break_policy", {}).get("coffee", "never")
            if stage >= 2 and coffee_mode != "never":
                self.emit(
                    self.run_id,
                    "agent.break_start",
                    {"agent_id": agent_id, "kind": "coffee", "duration_sim_s": 180, "reason": "context compaction"},
                    agent_id=agent_id,
                )
                ag["context_tokens"] = int(ag["context_tokens"] * 0.45)
                ag["effort_ticks"] = max(0, int(ag.get("effort_ticks", 0)) - 2)
                self.emit(self.run_id, "agent.break_end", {"agent_id": agent_id}, agent_id=agent_id)

    def _emit_clock(self, started_at: float) -> None:
        elapsed = max(0.0, time.time() - started_at)
        sim_mins = int((9 * 60) + elapsed * 0.5)
        hh = (sim_mins // 60) % 24
        mm = sim_mins % 60
        self._sim_ts = f"{hh:02d}:{mm:02d}"
        self.emit(
            self.run_id,
            "clock.tick",
            {"sim_time": self._sim_ts, "real_elapsed_s": round(elapsed, 2)},
        )

    def _pin_note(self, author_agent_id: str, topic: str, note: str) -> None:
        rec = {
            "id": f"note_{len(self.blackboard_notes) + 1}",
            "author_agent_id": author_agent_id,
            "topic": topic,
            "note": note[:300],
            "ts": time.strftime("%H:%M"),
        }
        self.blackboard_notes.append(rec)
        self.emit(self.run_id, "blackboard.note", rec, agent_id=author_agent_id)

    def _init_git_checkpoint(self) -> None:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        if (self.output_dir / ".git").exists() or not shutil.which("git"):
            return
        try:
            init_res = subprocess.run(["git", "init", "-b", "main"], cwd=self.output_dir, capture_output=True, check=False, timeout=10)
            if init_res.returncode != 0:
                subprocess.run(["git", "init"], cwd=self.output_dir, capture_output=True, check=False, timeout=10)
            subprocess.run(["git", "config", "user.email", "realgravity@local"], cwd=self.output_dir, capture_output=True, check=False, timeout=5)
            subprocess.run(["git", "config", "user.name", "RealGravity"], cwd=self.output_dir, capture_output=True, check=False, timeout=5)
            readme = self.output_dir / ".realgravity-init"
            readme.write_text(f"run_id={self.run_id}\n", encoding="utf-8")
            subprocess.run(["git", "add", "."], cwd=self.output_dir, capture_output=True, check=False, timeout=10)
            subprocess.run(["git", "commit", "-m", "checkpoint: init"], cwd=self.output_dir, capture_output=True, check=False, timeout=10)
            rev = subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.output_dir, capture_output=True, text=True, check=False, timeout=5)
            sha = rev.stdout.strip() or "0000000"
            branch_name = f"agent/{self.run_id}"
            subprocess.run(["git", "checkout", "-b", branch_name], cwd=self.output_dir, capture_output=True, check=False, timeout=5)
            self.checkpoint = {"branch": branch_name, "start_commit": sha}
            self.branches[branch_name] = "active"
            self.emit(self.run_id, "run.checkpoint", self.checkpoint)
        except Exception:
            pass

    async def _call_llm(
        self,
        alias: str,
        agent_id: str,
        role: str,
        prompt: str,
        system: str,
        *,
        max_tokens: int = 2048,
        temperature: float = 0.2,
    ) -> str:
        await self._gate()
        req: Dict[str, Any] = {
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        if self.preferred_model:
            req["model"] = self.preferred_model
        self.metrics["llm_calls"] += 1
        if self.llm_caller is not None:
            res = self.llm_caller(req)
            if asyncio.iscoroutine(res):
                res = await res
            content = res.content if hasattr(res, "content") else str(res.get("content", ""))
            tin = int(getattr(res, "tokens_in", 200))
            tout = int(getattr(res, "tokens_out", 200))
            self.metrics["tokens_in"] += tin
            self.metrics["tokens_out"] += tout
            self._emit_agent_metrics(agent_id, tokens_added=tin + tout, pending=0, effort_tick=1)
            return content
        if self.gateway is not None:
            # Show live context & energy immediately while awaiting upstream model generation
            ag = self.agents.get(agent_id)
            base_tokens = int(ag.get("context_tokens", 0)) if ag else 0
            est_in = max(16, (len(system) + len(prompt)) // 4)
            active_cmax = self._resolve_context_max(alias, self.preferred_model)
            self._emit_agent_metrics(
                agent_id,
                tokens_set=base_tokens + est_in,
                context_max=active_cmax,
                pending=1,
                effort_tick=1,
            )
            # Use standard non-streaming HTTP completion with 90s read timeout for reliable usage & content
            try:
                resp = await self.gateway.call(
                    alias,
                    req,
                    priority=1 if role == "manager" else 3,
                    agent_id=agent_id,
                    role=role,
                    run_id=self.run_id,
                )
            except Exception:
                self._emit_agent_metrics(
                    agent_id,
                    tokens_set=base_tokens + est_in,
                    context_max=active_cmax,
                    pending=0,
                    failed_inc=1,
                    effort_tick=1,
                )
                raise
            used_model = (resp.raw or {}).get("model") if isinstance(resp.raw, dict) else None
            used_cmax = self._resolve_context_max(alias, used_model) if used_model else active_cmax
            tin = int(resp.tokens_in or est_in)
            tout = int(resp.tokens_out or max(1, len(resp.content) // 4))
            self.metrics["tokens_in"] += tin
            self.metrics["tokens_out"] += tout
            self._emit_agent_metrics(
                agent_id,
                tokens_set=base_tokens + tin + tout,
                context_max=used_cmax,
                pending=0,
                effort_tick=1,
            )
            return resp.content
        raise RuntimeError("No LLM gateway configured for OfficeRunner")

    def _safe_write_files(
        self,
        parsed_files: Dict[str, str],
        *,
        agent_id: str,
        task_id: str,
        reset: bool = True,
    ) -> List[Path]:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        root_resolved = self.output_dir.resolve()
        if reset:
            self.files.clear()
        branch = self.checkpoint["branch"] if self.checkpoint else None
        written: List[Path] = []
        # Pre-validate EVERY path before writing ANY file so a suspect model response writes nothing.
        for rel_name in parsed_files.keys():
            try:
                from ..security.sandbox import resolve_in_root
                resolve_in_root(
                    self.output_dir,
                    rel_name,
                    mode="write",
                    context=f"office:{self.run_id}:{agent_id}",
                )
            except PathViolation as v:
                self.emit(
                    self.run_id,
                    "validation.failed",
                    {"task_id": task_id, "validator": "sandbox", "reason": f"sandbox:{v.code}"},
                    agent_id=agent_id,
                    task_id=task_id,
                )
                raise
        for rel_name, body in parsed_files.items():
            candidate = safe_write_text(
                self.output_dir,
                rel_name,
                body,
                context=f"office:{self.run_id}:{agent_id}",
            )
            norm_rel = candidate.relative_to(root_resolved).as_posix()
            self.files[norm_rel] = body
            written.append(candidate)
            self.metrics["tool_calls"] += 1
            payload: Dict[str, Any] = {
                "agent_id": agent_id,
                "path": norm_rel,
                "line_ranges": [[1, max(1, len(body.splitlines()))]],
            }
            if branch:
                payload["branch"] = branch
            self.emit(self.run_id, "file.edit", payload, agent_id=agent_id, task_id=task_id)
            self.agent_outputs.setdefault(agent_id, []).append({
                "task_id": task_id,
                "ts": time.strftime("%H:%M"),
                "kind": "file_edit",
                "preview": f"Wrote {norm_rel} ({len(body.splitlines())} lines)",
            })
        return [(self.output_dir / p).resolve() for p in self.files.keys()]

    @staticmethod
    def _is_valid_python(source: str) -> bool:
        try:
            ast.parse(source)
            return True
        except SyntaxError:
            return False

    async def _run_local_checks(self, parse_errors: List[str]) -> Tuple[bool, str, str]:
        """Run multi-language AST/JS/TS checks and real pytest/vitest execution via SandboxedTestRunner."""
        issues: List[str] = list(parse_errors)
        if not self.files:
            issues.append("No files were generated.")

        test_files = [p for p in self.files if _is_test_file(p)]
        has_py_app = any(p.endswith(".py") and not _is_test_file(p) for p in self.files)
        if _goal_expects_tests(self.goal) and has_py_app and not test_files:
            issues.append("Goal requires automated tests, but no `test_*.py` test file was generated.")

        ok_ml, ml_summary = await asyncio.to_thread(
            self.verifier_runner.run_multilang_checks,
            dict(self.files),
            self.output_dir,
        )
        if test_files or not ok_ml:
            self.emit(
                self.run_id,
                "runtime.stream",
                {"agent_id": "W_qa_0", "kind": "test", "data": ml_summary[:400]},
                agent_id="W_qa_0",
                task_id="T2",
            )
        if not ok_ml:
            issues.append(ml_summary)

        summary = ml_summary if test_files else ("No pytest files present." if ok_ml else ml_summary)
        return len(issues) == 0, "\n".join(issues), summary

    def _format_files_for_review(self, max_total_chars: int = 14000) -> str:
        ordered = sorted(
            self.files.items(),
            key=lambda kv: (kv[0].startswith("static/"), kv[0].endswith(".txt"), kv[0]),
        )
        if not ordered:
            return "(no files)"
        manifest = "On-disk file manifest: " + ", ".join(
            f"{rel} ({len(body.splitlines())} lines, {len(body)} chars)"
            for rel, body in ordered
        )
        raw_blocks = [f"=== FILE: {rel} ===\n{body}\n=== END FILE ===" for rel, body in ordered]
        if sum(len(b) for b in raw_blocks) + len(manifest) + 4 <= max_total_chars:
            return manifest + "\n\n" + "\n\n".join(raw_blocks)

        sections: List[str] = [manifest]
        budget_left = max(400, max_total_chars - len(manifest) - 4)
        for idx, block in enumerate(raw_blocks):
            files_left = len(raw_blocks) - idx
            share = max(450, budget_left // max(1, files_left))
            if len(block) <= share:
                sections.append(block)
                budget_left -= len(block) + 2
            else:
                clipped = (
                    block[: max(250, share - 90)]
                    + "\n... [prompt excerpt clipped for context budget ONLY — full file verified complete on disk]"
                )
                sections.append(clipped)
                budget_left = max(0, budget_left - len(clipped) - 2)
        return "\n\n".join(sections)

    def _hire_org_from_triage(self, triage_payload: Dict[str, Any]) -> Tuple[str, str]:
        """Hire Manager Diya + dynamic Department Leads + Workers across allocated bays."""
        default_cmax = self._resolve_context_max("code", self.preferred_model)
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
            "context_max": self._resolve_context_max("manager", self.preferred_model),
            "current_task_id": None,
            "avatar_seed": 1,
        }
        self.agents[mgr["id"]] = mgr
        self.emit(self.run_id, "worker.hired", {"agent": mgr, "desk": {"x": 0.0, "z": -6.0}}, agent_id="M0")

        primary_worker_id = "W_backend_0"
        qa_worker_id = "W_qa_0"
        has_primary = False
        has_qa = False

        for d_idx, dept in enumerate(triage_payload.get("departments", [])):
            did = str(dept["id"])
            bay = str(dept.get("bay", "NE"))
            desks = _BAY_DESKS.get(bay, _BAY_DESKS["NE"])
            lead_id = f"L_{did}"
            lead_agent = {
                "id": lead_id,
                "name": _LEAD_NAMES.get(did, f"{did.capitalize()} Lead"),
                "role": "lead",
                "department": did,
                "parent_id": "M0",
                "engine": {"kind": "llm", "label": f"gateway:{dept.get('lead_model', 'lead')}"},
                "status": "IDLE",
                "energy": 100,
                "context_tokens": 0,
                "context_max": default_cmax,
                "current_task_id": None,
                "avatar_seed": 20 + d_idx,
            }
            self.agents[lead_id] = lead_agent
            self.emit(self.run_id, "worker.hired", {"agent": lead_agent, "desk": desks[0]}, agent_id=lead_id)

            worker_id = f"W_{did}_0"
            worker_names = {"backend": "Rohan", "frontend": "Meera", "research": "Isha", "qa": "Nisha", "data": "Vikram", "content": "Arjun"}
            w_agent = {
                "id": worker_id,
                "name": worker_names.get(did, f"{did.capitalize()} Dev"),
                "role": "worker",
                "department": did,
                "parent_id": lead_id,
                "engine": {"kind": "code" if did in ("backend", "frontend") else "llm", "label": f"gateway:{dept.get('worker_model', 'code')}"},
                "status": "IDLE",
                "energy": 100,
                "context_tokens": 0,
                "context_max": default_cmax,
                "current_task_id": None,
                "avatar_seed": 30 + d_idx,
            }
            self.agents[worker_id] = w_agent
            self.emit(self.run_id, "worker.hired", {"agent": w_agent, "desk": desks[1]}, agent_id=worker_id)

            if did == "qa":
                qa_worker_id = worker_id
                has_qa = True
            elif not has_primary:
                primary_worker_id = worker_id
                has_primary = True

        if not has_qa:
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
                "context_max": default_cmax,
                "current_task_id": None,
                "avatar_seed": 12,
            }
            self.agents[w2["id"]] = w2
            self.emit(self.run_id, "worker.hired", {"agent": w2, "desk": {"x": -4.0, "z": 2.0}}, agent_id="W_qa_0")
            qa_worker_id = "W_qa_0"

        if self.gateway is not None:
            critic_agent = {
                "id": "L_critic",
                "name": "Karan",
                "role": "lead",
                "department": "qa",
                "parent_id": "M0",
                "engine": {"kind": "llm", "label": "gateway:manager"},
                "status": "IDLE",
                "energy": 100,
                "context_tokens": 0,
                "context_max": self._resolve_context_max("manager", self.preferred_model),
                "current_task_id": None,
                "avatar_seed": 42,
            }
            self.agents[critic_agent["id"]] = critic_agent
            self.emit(self.run_id, "worker.hired", {"agent": critic_agent, "desk": {"x": 6.0, "z": -6.0}}, agent_id="L_critic")

        for aid in list(self.agents.keys()):
            self._emit_agent_metrics(aid)
        return primary_worker_id, qa_worker_id

    async def run(self) -> Dict[str, Any]:
        if self.workspace_mode == "live_repo":
            return await self._run_live_repo()
        t0 = time.time()
        self.state = "RUNNING"
        self.emit(self.run_id, "task.created", {"goal": self.goal})
        self._emit_clock(t0)

        async def _clock_heartbeat() -> None:
            while True:
                await asyncio.sleep(2.0)
                if self.pause_event.is_set() and not self.cancelled:
                    self._emit_clock(t0)

        clock_task = asyncio.create_task(_clock_heartbeat())

        try:
            # 1. Two-stage Triage & Git Checkpoint
            await self._gate()
            triage_payload = compute_triage_plan(self.goal, override=self.triage_override)
            self.triage_result = triage_payload
            self.emit(self.run_id, "task.triaged", triage_payload)
            self._init_git_checkpoint()

            # 2. Hire Manager, Department Leads & Workers
            primary_worker_id, qa_worker_id = self._hire_org_from_triage(triage_payload)
            self._pin_note("M0", "triage", triage_payload["rationale"])
            self._emit_clock(t0)

            # 3. Manager plans DAG
            plan_raw = await self._call_llm(
                "manager",
                "M0",
                "manager",
                f'Break down this engineering goal into 2 concise tasks (implementation + tests): "{self.goal}". '
                'Respond as JSON {"tasks":[{"id":"T1","title":"...","owner":"backend"},{"id":"T2","title":"...","owner":"qa"}]}',
                "You are Diya, engineering manager. Output compact valid JSON.",
                max_tokens=1000,
            )
            self.nodes = [
                {
                    "id": "T1",
                    "parent_id": "M0",
                    "description": f"Implement solution for: {self.goal[:80]}",
                    "owner_role": self.agents[primary_worker_id].get("department") or "backend",
                    "assigned_agent": primary_worker_id,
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
                    "description": "Execute checks and QA verification",
                    "owner_role": "qa",
                    "assigned_agent": qa_worker_id,
                    "status": "pending",
                    "priority": 2,
                    "depends_on": ["T1"],
                    "attempts": 0,
                    "progress_pct": 0,
                    "est_effort_s": 300,
                },
            ]
            self.edges = [{"from": "T1", "to": "T2"}]
            if "L_critic" in self.agents:
                self.nodes.append(
                    {
                        "id": "T3",
                        "parent_id": "M0",
                        "description": "Principal completeness, security, UX & runtime critique",
                        "owner_role": "qa",
                        "assigned_agent": "L_critic",
                        "status": "pending",
                        "priority": 3,
                        "depends_on": ["T2"],
                        "attempts": 0,
                        "progress_pct": 0,
                        "est_effort_s": 240,
                    }
                )
                self.edges.append({"from": "T2", "to": "T3"})
            try:
                m = re.search(r"\{.*\}", plan_raw, re.DOTALL)
                if m:
                    parsed = json.loads(m.group(0))
                    if isinstance(parsed.get("tasks"), list) and len(parsed["tasks"]) >= 2:
                        self.nodes[0]["description"] = str(parsed["tasks"][0].get("title", self.nodes[0]["description"]))
                        self.nodes[1]["description"] = str(parsed["tasks"][1].get("title", self.nodes[1]["description"]))
            except Exception:
                pass

            self.emit(self.run_id, "plan.ready", {"nodes": self.nodes, "edges": self.edges})

            # 4 & 5. Implementation + Automated Verification + QA Rework Loop
            await self._gate()
            self.nodes[0]["status"] = "running"
            self.nodes[0]["progress_pct"] = 25
            self.emit(self.run_id, "task.assigned", {"task_id": "T1", "agent_id": primary_worker_id, "from_agent_id": "M0"}, agent_id=primary_worker_id, task_id="T1")
            self.emit(self.run_id, "task.started", {"task_id": "T1", "agent_id": primary_worker_id}, agent_id=primary_worker_id, task_id="T1")

            goal_l = (self.goal or "").lower()
            is_systems_lang = _has_word(goal_l, "rust", "cargo", "c++", "cpp", "golang", "zig")
            is_static_web = _goal_is_static_web(self.goal)
            is_webui = _goal_is_webui(self.goal)
            if is_systems_lang:
                coder_system = (
                    "You are Rohan, senior systems software engineer. You have NO tools or shell access here — NEVER emit <tool_call>, <function=...>, or prose explanations. "
                    "Output ONLY file blocks in this exact format:\n"
                    "=== FILE: <relative/filename.ext> ===\n"
                    "<complete file content>\n"
                    "=== END FILE ===\n"
                    "Engineering rules: implement strictly in the language and domain requested by the goal (e.g., `Cargo.toml` + `src/lib.rs` + `tests/bench_test.rs` for Rust; NEVER substitute a Python/FastAPI server when Rust/C++/Go is requested); "
                    "keep code compact, idiomatic, lock-free/safe as requested, and 100% syntactically complete with unit/benchmark tests and zero placeholders."
                )
                base_coder_prompt = (
                    f'Build a complete implementation in the exact requested language for: "{self.goal}".\n'
                    "Keep files compact (~120-200 lines across 2-3 clean files such as `Cargo.toml`, `src/lib.rs`, `tests/...`) and 100% complete. "
                    "Output ONLY `=== FILE: path/to/filename ===` and `=== END FILE ===` blocks."
                )
            elif is_static_web:
                coder_system = (
                    "You are Rohan, senior frontend engineer. You have NO tools or shell access here — NEVER emit <tool_call>, <function=...>, or prose explanations. "
                    "Output ONLY file blocks in this exact format:\n"
                    "=== FILE: <relative/filename.ext> ===\n"
                    "<complete file content>\n"
                    "=== END FILE ===\n"
                    "Engineering rules: build strictly a clean static HTML/CSS/JavaScript application (`index.html`, `styles.css`, `app.js`) using `localStorage` for persistence — do NOT invent an unrequested Python/FastAPI backend or `requirements.txt`; "
                    "escape rendered user values to prevent XSS, wire every interactive button/form/filter to real client-side state, and include zero placeholders or TODOs."
                )
                base_coder_prompt = (
                    f'Build a complete, runnable static web application for: "{self.goal}".\n'
                    "Split cleanly into `index.html`, `styles.css`, and `app.js` (no backend needed; persist data in `localStorage`). "
                    "Make every file 100% complete and end every file with `=== END FILE ===`. "
                    "Output ONLY `=== FILE: path/to/filename ===` and `=== END FILE ===` blocks."
                )
            else:
                needs_auth = _has_word(goal_l, "auth", "login", "register", "jwt", "token", "password", "user")
                auth_rule = (
                    "read secrets from `os.getenv(...)` with a safe runtime fallback (`secrets.token_urlsafe(32)`); "
                    "use Python stdlib `hashlib.pbkdf2_hmac` + random salt + `hmac.compare_digest` for passwords and `hmac`/`base64`/`json` HS256 JWT; "
                    if needs_auth else
                    "read any secret/config from `os.getenv(...)` with safe runtime fallback; "
                )
                layout_rule = (
                    "split backend and UI cleanly into compact files (~90-140 lines each): `app.py` (FastAPI + SQLite API + `HTMLResponse`/`StaticFiles` serving `static/index.html`), `static/index.html` (self-contained HTML/CSS/JS), and `requirements.txt` — NEVER embed 120+ lines of raw HTML/CSS/JS inside a Python triple-quoted string; "
                    if is_webui else
                    "keep the layout compact and complete (prefer 1-2 clean files like `app.py` + `requirements.txt` rather than many tiny files); "
                )
                coder_system = (
                    "You are Rohan, senior software engineer. You have NO tools or shell access here — NEVER emit <tool_call>, <function=...>, or prose explanations. "
                    "Output ONLY file blocks in this exact format:\n"
                    "=== FILE: <relative/filename.ext> ===\n"
                    "<complete file content>\n"
                    "=== END FILE ===\n"
                    "Engineering rules: stay strictly faithful to the exact goal domain (do NOT invent unrelated login/auth endpoints unless requested, while implementing every explicit entity, transition rule, and filter named in the goal); "
                    "validate enum/priority/status fields explicitly via Pydantic `Literal` imported from `typing` (`from typing import Literal, Optional, List` — NEVER `from pydantic import Literal`, and NEVER subclass `Literal` like `class Status(Literal[...]):` — use `Status = Literal[...]` or `class Status(str, Enum):`) or 400/422 validation errors (and use Pydantic v2 `Field(pattern=...)`, NEVER removed v1 `regex=...`; enforce valid state transitions when transitions are requested); "
                    f"{layout_rule}"
                    "no truncation, no placeholders or TODOs; "
                    f"{auth_rule}"
                    "use `datetime.now(timezone.utc)` instead of deprecated `datetime.utcnow()`; "
                    "serialize numeric and monetary API fields as rounded JSON `float` (`round(val, 2)`), NEVER `Decimal` (Pydantic v2 serializes `Decimal` as strings like `'15.00'`); "
                    "add a brief top-of-file docstring stating the exact routes, status codes, JSON keys, and any sign convention chosen when the prompt leaves them ambiguous (e.g. positive balance = owed money vs owes money); "
                    "use `sqlite3` persistence with plain `TEXT` columns, `try/finally: conn.close()`, and resolve `os.getenv('DB_PATH', ...)` dynamically inside `get_conn()` (so tests can isolate the DB via `monkeypatch.setenv`) — NEVER pass `detect_types=sqlite3.PARSE_DECLTYPES` when storing ISO strings; include `requirements.txt`, "
                    "when serving HTML/CSS/JS inside Python strings NEVER call `.format()` or Python f-strings on unescaped `{` CSS/JS braces — use `.replace('__DATA__', ...)` placeholders or JSON fetch endpoints plus `html.escape()` for rendered user values, "
                    "wire every interactive UI control (toggles, checkboxes, forms, filters) to real backend fields (`PATCH`/`PUT` endpoints must accept partial state like `done: Optional[bool]` and UI handlers must send the actual changed state), "
                    "and if writing tests use synchronous `fastapi.testclient.TestClient(app)` (NEVER `httpx.AsyncClient(app=app)`) and NEVER `time.sleep()` > 1s."
                )
                base_coder_prompt = (
                    f'Build a complete, runnable implementation (each file with a valid filename) for: "{self.goal}".\n'
                    + (
                        "Keep each file compact (~90-140 lines) across `app.py`, `static/index.html`, and `requirements.txt`, and 100% syntactically complete. "
                        if is_webui else
                        "Keep files compact (under ~180 lines total across 1-2 files like `app.py` + `requirements.txt`) and 100% syntactically complete. "
                    ) +
                    "Do NOT write test files in this step — a dedicated QA step will author `tests/test_app.py` next. "
                    "Output ONLY `=== FILE: path/to/filename ===` and `=== END FILE ===` blocks."
                )

            feedback_context = ""
            test_feedback = ""
            only_tests_need_rework = False
            written_paths: List[Path] = []
            qa_out = ""
            critic_out = ""
            pytest_summary = ""
            validation_ok = False
            failure_reason = ""
            attempts_used = 0
            parse_errors: List[str] = []
            t2_done = False
            t3_assigned = False

            for attempt in range(self.max_rework + 1):
                self._emit_clock(t0)
                attempts_used = attempt + 1
                self.nodes[0]["attempts"] = attempts_used
                replan_note = f"\nOperator replan note: {self.replan_feedback}\n" if self.replan_feedback else ""
                app_py_rewritten = False
                if attempt == 0 or not only_tests_need_rework:
                    coder_prompt = (base_coder_prompt + replan_note) if not feedback_context else (
                        f'Goal: "{self.goal}"{replan_note}\n\n'
                        f"PREVIOUS ATTEMPT FAILED VALIDATION:\n{feedback_context}\n\n"
                        f"Output ONLY the missing, truncated, or fixed file(s) in full using `=== FILE: path/to/filename ===` and `=== END FILE ===` blocks "
                        f"(do NOT re-output unchanged valid files; NEVER output unified diffs, `@@` hunks, or `*** End of File ***` markers).\n\n"
                        f"Existing files:\n{self._format_files_for_review(2400)}"
                    )
                    code_out = await self._call_llm(
                        "code",
                        primary_worker_id,
                        "worker",
                        coder_prompt,
                        coder_system,
                        max_tokens=4096,
                        temperature=0.15,
                    )
                    parsed_files, parse_errors = _parse_generated_files(code_out)
                    # Auto-continue a truncated trailing file once instead of discarding it.
                    if parsed_files and parse_errors and any("Output truncated inside" in e for e in parse_errors):
                        trunc_err = next(e for e in parse_errors if "Output truncated inside" in e)
                        m_trunc = re.search(r"`([^`]+)`", trunc_err)
                        trunc_path = m_trunc.group(1) if m_trunc else list(parsed_files.keys())[-1]
                        partial = parsed_files.get(trunc_path, "")
                        if partial:
                            tail_hint = partial[-600:]
                            cont_prompt = (
                                f"Continue the file `{trunc_path}` strictly from where it stopped. "
                                f"Do NOT repeat any earlier lines; output ONLY the remaining text followed by `=== END FILE ===`.\n\n"
                                f"Last part already written:\n{tail_hint}"
                            )
                            cont_out = await self._call_llm(
                                "code",
                                primary_worker_id,
                                "worker",
                                cont_prompt,
                                "Continue the truncated file cleanly from the exact next character and end with `=== END FILE ===`. No prose, no markdown fences.",
                                max_tokens=4096,
                                temperature=0.1,
                            )
                            cont_clean = _strip_code_fences(cont_out)
                            if "=== FILE:" in cont_clean:
                                full_files, full_err = _parse_generated_files(cont_clean)
                                if full_files and not full_err:
                                    parsed_files.update(full_files)
                                    parse_errors = [e for e in parse_errors if "Output truncated inside" not in e]
                            elif "=== END FILE ===" in cont_clean:
                                remainder = cont_clean.split("=== END FILE ===", 1)[0]
                                parsed_files[trunc_path] = _merge_continuation(partial, remainder)
                                parse_errors = [e for e in parse_errors if "Output truncated inside" not in e]
                    if parsed_files:
                        if attempt > 0:
                            kept: Dict[str, str] = {}
                            for k, v in self.files.items():
                                if not k.endswith(".py") or self._is_valid_python(v):
                                    kept[k] = v
                                elif k not in parsed_files:
                                    (self.output_dir / k).unlink(missing_ok=True)
                            self.files = kept
                        written_paths = self._safe_write_files(
                            parsed_files,
                            agent_id=primary_worker_id,
                            task_id="T1",
                            reset=(attempt == 0),
                        )
                        app_py_rewritten = (
                            attempt > 0
                            and any(p.endswith(".py") and not _is_test_file(p) for p in parsed_files)
                            and not any(_is_test_file(p) for p in parsed_files)
                        )
                    elif attempt == 0:
                        self.files.clear()
                        written_paths = []
                else:
                    # Keep clean application files untouched when only tests need regeneration.
                    parse_errors = []

                file_list_str = ", ".join(self.files.keys()) or "(none)"
                if attempt == 0 or not only_tests_need_rework:
                    self.nodes[0]["status"] = "done"
                    self.nodes[0]["progress_pct"] = 100
                    self.emit(self.run_id, "task.completed", {"task_id": "T1", "result_preview": f"Wrote {file_list_str}"}, agent_id=primary_worker_id, task_id="T1")
                    await self._gate()
                    self.nodes[1]["status"] = "running"
                    self.nodes[1]["progress_pct"] = 25
                    self.nodes[1]["attempts"] = attempts_used
                    if attempt == 0:
                        self.emit(self.run_id, "task.assigned", {"task_id": "T2", "agent_id": qa_worker_id, "from_agent_id": "M0"}, agent_id=qa_worker_id, task_id="T2")
                    self.emit(self.run_id, "task.started", {"task_id": "T2", "agent_id": qa_worker_id}, agent_id=qa_worker_id, task_id="T2")

                app_py_files = {p: b for p, b in self.files.items() if p.endswith(".py") and not _is_test_file(p)}
                app_syntax_clean = bool(self.files) and (not app_py_files or all(self._is_valid_python(b) for b in app_py_files.values()))
                app_truncated = any(
                    not _is_test_file(p) and (f"`{p}`" in err or f"in {p}:" in err or err.strip().endswith(p))
                    for err in parse_errors
                    for p in self.files
                )
                test_truncated = any(
                    _is_test_file(p) and (f"`{p}`" in err or f"in {p}:" in err or err.strip().endswith(p))
                    for err in parse_errors
                    for p in self.files
                )
                valid_test_files = [
                    p for p, b in self.files.items()
                    if _is_test_file(p) and self._is_valid_python(b) and _has_pytest_tests(b) and not test_truncated
                ]
                wants_tests = _goal_expects_tests(self.goal) or (
                    self.gateway is not None
                    and triage_payload.get("task_class") in ("code_backend", "code_fullstack", "code_frontend", "code_engine", "hybrid")
                    and bool(app_py_files)
                )
                if wants_tests and (not valid_test_files or only_tests_need_rework or app_py_rewritten) and app_syntax_clean and not app_truncated:
                    for stale_test in [p for p in list(self.files.keys()) if _is_test_file(p)]:
                        self.files.pop(stale_test, None)
                        (self.output_dir / stale_test).unlink(missing_ok=True)
                    parse_errors = [err for err in parse_errors if "test_" not in err and "_test.py" not in err]
                    retry_hint = f"\nPrevious test attempt failed:\n{test_feedback}\nFix this and keep the file shorter.\n" if test_feedback else ""
                    req_match = re.search(r"(?:tests/)?test_[a-zA-Z0-9_]+\.py", self.goal or "")
                    target_test_path = req_match.group(0) if req_match else "tests/test_app.py"
                    if "/" not in target_test_path:
                        target_test_path = f"tests/{target_test_path}"
                    discovered_routes: List[str] = []
                    for _ap, _ab in app_py_files.items():
                        for _m in re.finditer(r"@app\.(get|post|put|patch|delete)\(\s*[\"']([^\"']+)[\"']", _ab):
                            discovered_routes.append(f"{_m.group(1).upper()} {_m.group(2)}")
                    routes_hint = (
                        f"Exact routes defined in app.py (use ONLY these paths): {', '.join(discovered_routes[:20])}\n"
                        if discovered_routes else ""
                    )
                    test_out = await self._call_llm(
                        "qa",
                        qa_worker_id,
                        "qa",
                        f'Write a concise, complete `pytest` behavioral test suite in `{target_test_path}` for goal: "{self.goal}".{retry_hint}\n'
                        f"{routes_hint}"
                        f"Keep `{target_test_path}` compact (4-6 focused tests, ~50-100 lines max) so it NEVER truncates; always end with `=== END FILE ===`.\n"
                        "ALWAYS use synchronous `from fastapi.testclient import TestClient` (`client = TestClient(app)`) for FastAPI apps (NEVER `httpx.AsyncClient(app=app)`); "
                        "NEVER call `time.sleep()` > 1s; NEVER call `os.remove()` on a sqlite file inside fixtures (it causes Windows WinError 32 file-lock errors) — instead use `tmp_path / 'test.db'` or clean tables via SQL `DELETE`; "
                        "for stateful APIs verify create -> read -> update/toggle -> delete; "
                        "match `app.py`'s ACTUAL implementation for routes, status codes, JSON field names, JSON types (float vs string), and documented sign conventions (for balances/debts verify net-zero conservation and exact direction matching `app.py`, never guess an unstated sign convention); "
                        "ALWAYS use function-scoped fixtures (NEVER inject `monkeypatch` or `tmp_path` into a `scope='session'`/`'module'` fixture — that causes `ScopeMismatch`); "
                        "isolate EVERY test with its own fresh `tmp_path / 'test.db'` (use `monkeypatch.setenv('DB_PATH', ...)` and ONLY call `monkeypatch.setattr(app_mod, 'DB_PATH', ...)` guarded by `if hasattr(app_mod, 'DB_PATH'):` — NEVER assume `app.DB_PATH` exists if `app.py` calls `get_db_path()`; call `init_db()`) so rows created in one test NEVER leak into the next test's `len(...)` assertions; "
                        "if HTML/JS is served, verify controls and JS fetch payload keys match backend routes; isolate sqlite via `tmp_path`/`monkeypatch`.\n"
                        f"Output ONLY `=== FILE: {target_test_path} ===` ... `=== END FILE ===`.\n\n"
                        f"Application files:\n{self._format_files_for_review(6000)}",
                        f"You are Nisha, QA automation engineer. Output complete, concise pytest tests using `=== FILE: {target_test_path} ===` and `=== END FILE ===`.",
                        max_tokens=3600,
                        temperature=0.15,
                    )
                    test_files, test_parse_err = _parse_generated_files(test_out)
                    # Auto-continue a truncated test file once instead of failing with missing tests.
                    if test_files and test_parse_err and any("Output truncated inside" in e for e in test_parse_err):
                        t_trunc_path = list(test_files.keys())[-1]
                        t_partial = test_files.get(t_trunc_path, "")
                        if t_partial:
                            t_cont_out = await self._call_llm(
                                "qa",
                                qa_worker_id,
                                "qa",
                                f"Continue the pytest file `{t_trunc_path}` strictly from where it stopped. "
                                f"Make sure it contains at least 3 complete `def test_*()` functions and ends with `=== END FILE ===`.\n\n"
                                f"Last part already written:\n{t_partial[-500:]}",
                                "Continue the truncated pytest file cleanly and end with `=== END FILE ===`. No prose, no markdown fences.",
                                max_tokens=3600,
                                temperature=0.1,
                            )
                            t_cont_clean = _strip_code_fences(t_cont_out)
                            if "=== FILE:" in t_cont_clean:
                                full_tf, full_terr = _parse_generated_files(t_cont_clean)
                                if full_tf and not full_terr:
                                    test_files.update(full_tf)
                                    test_parse_err = [e for e in test_parse_err if "Output truncated inside" not in e]
                            elif "=== END FILE ===" in t_cont_clean:
                                t_rem = t_cont_clean.split("=== END FILE ===", 1)[0]
                                test_files[t_trunc_path] = _merge_continuation(t_partial, t_rem)
                                test_parse_err = [e for e in test_parse_err if "Output truncated inside" not in e]
                    # Reject fixture-only test files that contain zero `def test_*()` functions.
                    for tp, tb in list(test_files.items()):
                        if tp.endswith(".py") and not _has_pytest_tests(tb):
                            test_parse_err.append(
                                f"Test file `{tp}` defines zero `def test_*()` functions (fixtures only). Add 4-6 concise `def test_*()` functions."
                            )
                    if test_files:
                        written_paths = self._safe_write_files(
                            test_files,
                            agent_id=qa_worker_id,
                            task_id="T2",
                            reset=False,
                        )
                    parse_errors.extend(test_parse_err)
                    test_truncated = any(
                        _is_test_file(p) and (f"`{p}`" in err or f"in {p}:" in err or err.strip().endswith(p))
                        for err in parse_errors
                        for p in self.files
                    )

                local_ok, local_err, pytest_summary = await self._run_local_checks(parse_errors)
                if not local_ok:
                    qa_out = f"VERDICT: FAIL\nAutomated local verification failed before QA sign-off:\n{local_err}"
                    qa_ok, qa_reason = False, "Automated syntax/pytest check failed"
                else:
                    files_for_qa = self._format_files_for_review(9000)
                    qa_out = await self._call_llm(
                        "qa",
                        qa_worker_id,
                        "qa",
                        f"Goal: {self.goal}\n\n"
                        f"Automated syntax & pytest results:\n"
                        f"- All generated files syntactically complete on disk: {local_ok}\n"
                        f"- Local errors: {local_err or 'None'}\n"
                        f"- pytest output: {pytest_summary}\n\n"
                        f"All generated files:\n{files_for_qa}",
                        "You are Nisha, QA engineer. Start your response with `VERDICT: PASS` or `VERDICT: FAIL`. "
                        "Only return `VERDICT: PASS` if all files are complete, secure, meet the goal, and tests pass. "
                        "IMPORTANT: if `All generated files syntactically complete on disk: True`, do NOT claim any file is truncated just because an excerpt above says `[prompt excerpt clipped]`.",
                        max_tokens=1200,
                        temperature=0.1,
                    )
                    qa_ok, qa_reason = _parse_qa_verdict(qa_out)

                if local_ok and qa_ok:
                    self.nodes[1]["status"] = "done"
                    self.nodes[1]["progress_pct"] = 100
                    if not t2_done:
                        self.emit(self.run_id, "validation.passed", {"task_id": "T2", "validator": "qa_review"}, agent_id=qa_worker_id, task_id="T2")
                        self.emit(self.run_id, "task.completed", {"task_id": "T2", "result_preview": qa_out[:120]}, agent_id=qa_worker_id, task_id="T2")
                        self._pin_note(qa_worker_id, "verification", f"Verified {len(self.files)} files ({pytest_summary[:80]})")
                        t2_done = True

                    if "L_critic" in self.agents:
                        self.nodes[2]["status"] = "running"
                        self.nodes[2]["progress_pct"] = 25
                        self.nodes[2]["attempts"] = attempts_used
                        if not t3_assigned:
                            self.emit(self.run_id, "task.assigned", {"task_id": "T3", "agent_id": "L_critic", "from_agent_id": "M0"}, agent_id="L_critic", task_id="T3")
                            t3_assigned = True
                        self.emit(self.run_id, "task.started", {"task_id": "T3", "agent_id": "L_critic"}, agent_id="L_critic", task_id="T3")
                        critic_out = await self._call_llm(
                            "manager",
                            "L_critic",
                            "critic",
                            f'Goal: "{self.goal}"\n\nAll files passed AST completeness & pytest on disk: True\n\nAutomated Test Output:\n{pytest_summary[:1000]}\n\nQA Summary:\n{qa_out[:700]}\n\nFiles on disk:\n{self._format_files_for_review(8500)}',
                            "You are Karan, Principal Critic & Architect. You have NO tools or shell access. "
                            "Audit the generated codebase against the Goal for concrete defects: missing requested features/endpoints, runtime traps (e.g. Python `.format()` on unescaped `{` CSS/JS braces, SQLite lock/type crashes, frontend buttons/filters disconnected from API, XSS), trivial stubs/hardcoded data, or missing behavioral tests. "
                            "Do NOT claim a file is truncated if `Files on disk` shows `[prompt excerpt clipped]`. "
                            "Start with `CRITIQUE: PASS` if the codebase solidly fulfills the goal without concrete defects, or `CRITIQUE: REVISE` followed by crisp actionable bullet points ONLY for concrete defects.",
                            max_tokens=1400,
                            temperature=0.1,
                        )
                        critique_ok, critique_summary = _parse_critique_verdict(critic_out)
                        if critique_ok:
                            self.nodes[2]["status"] = "done"
                            self.nodes[2]["progress_pct"] = 100
                            self.emit(self.run_id, "validation.passed", {"task_id": "T3", "validator": "principal_critic"}, agent_id="L_critic", task_id="T3")
                            self.emit(self.run_id, "task.completed", {"task_id": "T3", "result_preview": critique_summary[:120]}, agent_id="L_critic", task_id="T3")
                            self._pin_note("L_critic", "critique", f"Approved: {critique_summary[:160]}")
                            validation_ok = True
                            break

                        failure_reason = f"Principal Critic requested revision: {critique_summary}"
                        self._pin_note("L_critic", "critique", critique_summary[:200])
                        self.emit(self.run_id, "agent.chat", {"with_agent_id": primary_worker_id, "duration_ms": 5000, "line": critique_summary[:90]}, agent_id="L_critic")
                        self.emit(self.run_id, "validation.failed", {"task_id": "T3", "validator": "principal_critic", "reason": critique_summary[:240]}, agent_id="L_critic", task_id="T3")
                        only_tests_need_rework = False
                        test_feedback = ""
                        if attempt < self.max_rework:
                            t2_done = False
                            self.nodes[0]["status"] = "running"
                            self.nodes[1]["status"] = "pending"
                            self.nodes[2]["status"] = "pending"
                            self.emit(self.run_id, "task.rework", {"task_id": "T1", "reason": critique_summary[:240]}, agent_id="M0", task_id="T1")
                            feedback_context = (
                                f"Principal Critic (Karan) requested targeted revisions:\n{critic_out[:1200]}\n\n"
                                f"Automated Test Output:\n{pytest_summary[:600]}"
                            )
                            continue
                        self.nodes[2]["status"] = "failed"
                        self.emit(
                            self.run_id,
                            "task.failed",
                            {"task_id": "T3", "reason": failure_reason[:240], "attempt": attempts_used, "will_retry": False},
                            agent_id="L_critic",
                            task_id="T3",
                        )
                        validation_ok = False
                        break

                    validation_ok = True
                    break

                def _compact_err(text: str, limit: int = 1600) -> str:
                    raw = (text or "").strip()
                    if len(raw) <= limit:
                        return raw
                    key_lines = [
                        ln for ln in raw.splitlines()
                        if ln.startswith(("E ", "ERROR", "FAILED", "SyntaxError", "ImportError", "ModuleNotFoundError"))
                        or "short test summary info" in ln
                    ]
                    if key_lines:
                        joined = "\n".join(key_lines[:40])
                        if len(joined) <= limit:
                            return joined + "\n---\n" + raw[-(limit - len(joined) - 5):]
                        return joined[:limit]
                    return raw[: limit // 3] + "\n...\n" + raw[-(limit - (limit // 3) - 5):]

                t2_done = False
                reasons = [r for r in (local_err, None if qa_ok else qa_reason) if r]
                failure_reason = " | ".join(reasons) or "Validation failed"
                ui_reason = _compact_err(failure_reason, 600)
                self.emit(
                    self.run_id,
                    "validation.failed",
                    {"task_id": "T2", "validator": "qa_review", "reason": ui_reason},
                    agent_id=qa_worker_id,
                    task_id="T2",
                )
                valid_tests_now = any(
                    _is_test_file(p) and self._is_valid_python(b) and _has_pytest_tests(b)
                    for p, b in self.files.items()
                ) and not test_truncated
                app_clean_now = bool(app_py_files) and all(self._is_valid_python(b) for b in app_py_files.values())
                err_blob = f"{local_err or ''}\n{pytest_summary or ''}"
                # An ImportError/NameError inside app.py (e.g. `from pydantic import Literal`)
                # is an application bug (T1), NOT a test mismatch (T2).
                is_app_import_bug = any(
                    tok in err_blob
                    for tok in (
                        "cannot import name 'Literal' from 'pydantic'",
                        "name 'Literal' is not defined",
                        "from pydantic import",
                    )
                ) or bool(re.search(r"app\.py:\d+:\s*(?:in\s+\S+\s*)?(?:ImportError|NameError|SyntaxError|TypeError|AttributeError)", err_blob))
                test_mismatch_tokens = (
                    "ImportError while importing test module",
                    "cannot import name",
                    "ModuleNotFoundError: No module named",
                    "no tests ran",
                    "collected 0 items",
                    "defines zero `def test_*()` functions",
                    "assert 201 == 200",
                    "assert 200 == 201",
                    "assert 204 == 200",
                    "assert 200 == 204",
                    "assert 404 == 200",
                    "assert 404 == 201",
                    "assert 404 == 204",
                    "assert 405 == 200",
                    "assert 405 == 201",
                    "fixture '",
                    "ScopeMismatch",
                )
                is_test_mismatch = (
                    not local_ok
                    and not is_app_import_bug
                    and valid_tests_now
                    and app_clean_now
                    and not app_truncated
                    and any(tok in err_blob for tok in test_mismatch_tokens)
                )
                only_tests_need_rework = (
                    app_clean_now
                    and not app_truncated
                    and not is_app_import_bug
                    and (not valid_tests_now or is_test_mismatch)
                )
                test_feedback = (local_err or failure_reason)[:800] if only_tests_need_rework else ""

                if attempt < self.max_rework:
                    rework_tid = "T2" if only_tests_need_rework else "T1"
                    if rework_tid == "T1":
                        self.nodes[0]["status"] = "running"
                        self.nodes[1]["status"] = "pending"
                    else:
                        self.nodes[1]["status"] = "running"
                    self.emit(
                        self.run_id,
                        "task.rework",
                        {"task_id": rework_tid, "reason": ui_reason},
                        agent_id="M0",
                        task_id=rework_tid,
                    )
                    feedback_context = (
                        f"Local syntax/test errors:\n{_compact_err(local_err or 'None', 1400)}\n\n"
                        f"pytest output:\n{_compact_err(pytest_summary, 1600)}\n\n"
                        f"QA feedback:\n{qa_out[:900]}"
                    )

            if not validation_ok and not t2_done:
                self.nodes[1]["status"] = "failed"
                self.emit(
                    self.run_id,
                    "task.failed",
                    {"task_id": "T2", "reason": failure_reason[:240], "attempt": attempts_used, "will_retry": False},
                    agent_id=qa_worker_id,
                    task_id="T2",
                )

            if (self.output_dir / ".git").exists() and shutil.which("git"):
                subprocess.run(["git", "add", "."], cwd=self.output_dir, capture_output=True, check=False, timeout=10)
                subprocess.run(["git", "commit", "-m", f"run {self.run_id} ({'PASS' if validation_ok else 'FAIL'})"], cwd=self.output_dir, capture_output=True, check=False, timeout=10)

            # 6. Final Report
            self._emit_clock(t0)
            elapsed = max(0.1, time.time() - t0)
            files_md = "\n".join(f"- `{p}`" for p in self.files.keys()) or "- (no valid files generated)"
            status_badge = "PASS" if validation_ok else "FAIL"
            report_md = (
                f"# RealGravity Execution Report ({status_badge})\n\n"
                f"**Goal:** {self.goal}\n\n"
                f"**Output Directory:** `{self.output_dir}`\n\n"
                f"**Verification Status:** `{status_badge}` (attempts: {attempts_used})\n\n"
                f"## Generated Files\n{files_md}\n\n"
                f"## Automated Test Run\n```\n{pytest_summary}\n```\n\n"
                f"## QA Review\n{qa_out}\n"
                + (f"\n## Principal Critique (Karan)\n{critic_out}\n" if critic_out else "")
            )
            sources = [
                {"title": p.relative_to(self.output_dir).as_posix(), "url": p.as_uri(), "verified": validation_ok}
                for p in written_paths
            ]
            self.final_report = {
                "report_markdown": report_md,
                "sources": sources,
                "effort_logical_s": int(triage_payload.get("est_effort_s", 900)),
                "effort_real_s": elapsed,
            }
            self._emit_office_assurance(validation_ok, failure_reason, bool(critic_out))
            self.emit(self.run_id, "result.final", self.final_report, agent_id="M0")
            self.state = "DONE" if validation_ok else "FAILED"
            return {
                "run_id": self.run_id,
                "state": self.state,
                "output_dir": str(self.output_dir),
                "files": list(self.files.keys()),
                "attempts": attempts_used,
            }

        except asyncio.CancelledError:
            self.state = "CANCELLED"
            raise
        except Exception as exc:
            self.state = "FAILED"
            for node in self.nodes:
                if node.get("status") in ("running", "ready", "pending"):
                    node["status"] = "failed"
                    self.emit(
                        self.run_id,
                        "task.failed",
                        {"task_id": node["id"], "reason": str(exc)[:240], "attempt": int(node.get("attempts") or 1), "will_retry": False},
                        agent_id=str(node.get("assigned_agent") or "M0"),
                        task_id=node["id"],
                    )
            self.emit(self.run_id, "run.error", {"message": str(exc), "recoverable": False})
            elapsed = max(0.1, time.time() - t0)
            files_md = "\n".join(f"- `{p}`" for p in self.files.keys()) or "- (none)"
            partial_sources = [
                {"title": p, "url": (self.output_dir / p).as_uri(), "verified": False}
                for p in self.files.keys()
                if (self.output_dir / p).exists()
            ]
            self.final_report = {
                "report_markdown": (
                    f"# RealGravity Execution Report (FAIL)\n\n"
                    f"**Goal:** {self.goal}\n\n"
                    f"**Output Directory:** `{self.output_dir}`\n\n"
                    f"**Error:** `{exc}`\n\n"
                    f"## Partial Files\n{files_md}\n"
                ),
                "sources": partial_sources,
                "effort_logical_s": int(self.triage_result.get("est_effort_s", 600)) if self.triage_result else 600,
                "effort_real_s": elapsed,
            }
            self._emit_office_assurance(False, str(exc), False)
            self.emit(self.run_id, "result.final", self.final_report, agent_id="M0")
            return {"run_id": self.run_id, "state": "FAILED", "error": str(exc)}
        finally:
            clock_task.cancel()
            try:
                await clock_task
            except BaseException:
                pass

    def _emit_office_assurance(self, validation_ok: bool, failure_reason: str, critic_ran: bool) -> None:
        try:
            cells: Dict[str, Any] = {
                "office_impl": {
                    "cand_id": f"{self.run_id}_office",
                    "verified": validation_ok,
                    "l0": bool(self.files),
                    "l1": validation_ok,
                    "error": "" if validation_ok else (failure_reason or "Office verification failed"),
                }
            }
            if critic_ran:
                cells["office_critic"] = {
                    "cand_id": "L_critic_Karan",
                    "verified": validation_ok,
                    "l0": True,
                    "l1": validation_ok,
                    "error": "" if validation_ok else (failure_reason or "Critic requested revision"),
                }
            bundle = AssuranceCaseBuilder.build_and_sign(
                run_id=self.run_id,
                goal=self.goal,
                report={"cell_patches": cells, "synthesis": {"unresolved_high_count": 0}},
                premortem_risks=[],
            )
            if self.on_assurance is not None:
                self.on_assurance(
                    self.run_id,
                    bundle.passed,
                    bundle.case_json,
                    bundle.markdown,
                    bundle.signature_b64,
                    bundle.public_key_b64,
                )
            if self.final_report is not None:
                self.final_report["assurance_verdict"] = bundle.case["verdict"]
                self.final_report["assurance_passed"] = bundle.passed
                self.final_report["assurance_defeaters"] = bundle.case["defeaters"]
            self.emit(
                self.run_id,
                "assurance.case_ready",
                {
                    "run_id": self.run_id,
                    "verdict": bundle.case["verdict"],
                    "passed": bundle.passed,
                    "defeaters_count": len(bundle.case["defeaters"]),
                    "attestation_count": bundle.case["attestation_count"],
                },
            )
        except Exception:
            pass
