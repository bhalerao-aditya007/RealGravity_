"""
Staged 10-Task Evaluation Harness (WP-16 / Gate G1).
Evaluates three experimental arms on isolated copies of backend/evals/tasks/*:
  - Arm A: Single-model direct repair
  - Arm B: Agentless 3-stage pipeline (localize -> repair -> validate)
  - Arm E: RealGravity Swarm + Pre-Mortem + L0..L2 + Mutation Gate

Supports resumable JSON checkpoints, strict call budgets, CPVC, and 95% bootstrap CIs.
"""
from __future__ import annotations

import asyncio
import json
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from ..gateway.cache import SemanticCache
from ..gateway.complexity import assess_complexity
from ..swarm.controller import SwarmController
from ..swarm.planner import assert_path_in_scope
from ..swarm.scheduler.planner_capacity import CapacityBucket, CapacityMap
from ..swarm.store.repo import SwarmRepository
from ..swarm.verify.pipeline import SandboxedTestRunner, VerificationPipeline


@dataclass
class EvalTask:
    task_id: str
    task_dir: Path
    prompt: str
    repo_dir: Optional[Path]
    hidden_tests_path: Optional[Path]
    source_files: List[str] = field(default_factory=list)


@dataclass
class TaskOutcome:
    task_id: str
    arm: str
    passed: bool
    calls_used: int
    tokens_used: int
    duration_s: float
    error: Optional[str] = None


@dataclass
class EvalArmResult:
    arm: str
    tasks_run: int
    tasks_passed: int
    pass_at_1: float
    ci_low: float
    ci_high: float
    tokens_total: int
    calls_total: int
    cpvc: Optional[float]
    outcomes: List[TaskOutcome] = field(default_factory=list)


@dataclass
class EvalReport:
    arms: Dict[str, EvalArmResult]
    generated_at: float
    budget_exhausted: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "generated_at": self.generated_at,
            "budget_exhausted": self.budget_exhausted,
            "arms": {
                k: {
                    "arm": v.arm,
                    "tasks_run": v.tasks_run,
                    "tasks_passed": v.tasks_passed,
                    "pass_at_1": v.pass_at_1,
                    "ci_low": v.ci_low,
                    "ci_high": v.ci_high,
                    "tokens_total": v.tokens_total,
                    "calls_total": v.calls_total,
                    "cpvc": v.cpvc,
                    "outcomes": [asdict(o) for o in v.outcomes],
                }
                for k, v in self.arms.items()
            },
        }


def bootstrap_ci(outcomes: List[bool], n_boot: int = 300, seed: int = 42) -> Tuple[float, float]:
    """95% percentile bootstrap confidence interval over binary task pass outcomes."""
    if not outcomes:
        return 0.0, 0.0
    if len(outcomes) == 1:
        val = 1.0 if outcomes[0] else 0.0
        return val, val
    rng = random.Random(seed)
    n = len(outcomes)
    means: List[float] = []
    for _ in range(n_boot):
        sample = [outcomes[rng.randrange(n)] for _ in range(n)]
        means.append(sum(1 for x in sample if x) / n)
    means.sort()
    low = means[int(0.025 * len(means))]
    high = means[min(len(means) - 1, int(0.975 * len(means)))]
    return round(low, 4), round(high, 4)


def discover_eval_tasks(tasks_root: Path | str, limit: Optional[int] = None) -> List[EvalTask]:
    root = Path(tasks_root)
    if not root.is_dir():
        return []
    tasks: List[EvalTask] = []
    for d in sorted(root.iterdir()):
        if not d.is_dir() or not d.name.startswith("task-"):
            continue
        prompt_file = d / "prompt.txt"
        if not prompt_file.is_file():
            continue
        repo_dir = d / "repo" if (d / "repo").is_dir() else None
        hidden = d / "hidden_tests.py" if (d / "hidden_tests.py").is_file() else None
        src_files: List[str] = []
        if repo_dir:
            for p in sorted(repo_dir.rglob("*.py")):
                if "test_" not in p.name:
                    src_files.append(p.relative_to(repo_dir).as_posix())
        if not src_files:
            src_files = ["math_utils.py"]
        tasks.append(EvalTask(
            task_id=d.name,
            task_dir=d,
            prompt=prompt_file.read_text(encoding="utf-8").strip(),
            repo_dir=repo_dir,
            hidden_tests_path=hidden,
            source_files=src_files,
        ))
        if limit and len(tasks) >= limit:
            break
    return tasks


def _extract_json(raw: str) -> Optional[Dict[str, Any]]:
    clean = raw.strip()
    if clean.startswith("```"):
        clean = re.sub(r"^```[a-zA-Z0-9_-]*\s*\n?", "", clean)
        clean = re.sub(r"\n?```\s*$", "", clean).strip()
    try:
        return json.loads(clean)
    except Exception:
        m = re.search(r"\{.*\}", clean, re.DOTALL)
        if m:
            try:
                return json.loads(m.group(0))
            except Exception:
                return None
    return None


def _run_hidden_verification(task: EvalTask, patched_files: Dict[str, str], timeout_s: float = 15.0) -> Tuple[bool, Optional[str]]:
    if not task.hidden_tests_path or not task.hidden_tests_path.is_file():
        return False, "Missing hidden_tests.py (fail closed)"
    with tempfile.TemporaryDirectory(prefix="rg_eval_") as tmp:
        work = Path(tmp)
        if task.repo_dir and task.repo_dir.is_dir():
            shutil.copytree(task.repo_dir, work, dirs_exist_ok=True)
        for rel_path, content in patched_files.items():
            dest = assert_path_in_scope(work, rel_path)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(content, encoding="utf-8")
        hidden_dest = work / "test_hidden_eval.py"
        hidden_dest.write_text(task.hidden_tests_path.read_text(encoding="utf-8"), encoding="utf-8")
        try:
            proc = subprocess.run(
                [sys.executable, "-m", "pytest", "-q", "test_hidden_eval.py"],
                cwd=work,
                capture_output=True,
                text=True,
                timeout=timeout_s,
                check=False,
            )
            if proc.returncode == 0:
                return True, None
            return False, (proc.stdout + proc.stderr).strip()[:400]
        except Exception as exc:
            return False, str(exc)


def _fast_eval_capacity() -> CapacityMap:
    cmap = CapacityMap()
    for p in ("groq", "nvidia", "openrouter", "go"):
        cmap.add_bucket(CapacityBucket(provider=p, model=f"{p}/eval", quota_group=f"{p}:eval", rpm=600, tpm=500_000))
    return cmap


class StagedEvalHarness:
    def __init__(
        self,
        llm_caller: Callable[[dict], Any],
        tasks_root: Path | str = "backend/evals/tasks",
        checkpoint_path: Optional[Path | str] = None,
        max_total_calls: int = 400,
        swarm_n: int = 10,
        capacity_map: Optional[CapacityMap] = None,
    ) -> None:
        if llm_caller is None:
            raise ValueError("StagedEvalHarness requires an llm_caller.")
        self.llm_caller = llm_caller
        self.tasks_root = Path(tasks_root)
        self.checkpoint_path = Path(checkpoint_path) if checkpoint_path else None
        self.max_total_calls = max_total_calls
        self.swarm_n = swarm_n
        self.capacity_map = capacity_map or _fast_eval_capacity()
        self.calls_used = 0

    async def _call_llm(self, req: dict) -> Tuple[str, int]:
        if self.calls_used >= self.max_total_calls:
            raise RuntimeError("Eval call budget exhausted")
        self.calls_used += 1
        res = self.llm_caller(req)
        if asyncio.iscoroutine(res):
            res = await res
        if not isinstance(res, dict):
            content = getattr(res, "content", str(res))
            tokens = int(getattr(res, "tokens_in", 0)) + int(getattr(res, "tokens_out", 0))
            return str(content), tokens
        return str(res.get("content", "")), int(res.get("tokens_in", 0)) + int(res.get("tokens_out", 0))

    def _read_repo_snapshot(self, task: EvalTask) -> Dict[str, str]:
        snap: Dict[str, str] = {}
        if task.repo_dir and task.repo_dir.is_dir():
            for rel in task.source_files:
                f = task.repo_dir / rel
                if f.is_file():
                    snap[rel] = f.read_text(encoding="utf-8", errors="replace")
        return snap

    async def _run_arm_a(self, task: EvalTask) -> TaskOutcome:
        t0 = time.monotonic()
        snap = self._read_repo_snapshot(task)
        calls_before = self.calls_used
        req = {
            "alias": "code",
            "role": "single_model",
            "task_id": task.task_id,
            "messages": [
                {"role": "system", "content": 'Respond ONLY as JSON: {"files": {"path.py": "full source"}}'},
                {"role": "user", "content": f"Task: {task.prompt}\nFiles: {json.dumps(snap)}"},
            ],
            "max_tokens": 1800,
        }
        try:
            raw, toks = await self._call_llm(req)
            parsed = _extract_json(raw) or {}
            files = parsed.get("files") if isinstance(parsed.get("files"), dict) else {}
            passed, err = _run_hidden_verification(task, {str(k): str(v) for k, v in files.items()})
            return TaskOutcome(task.task_id, "A", passed, self.calls_used - calls_before, toks, round(time.monotonic() - t0, 3), err)
        except Exception as exc:
            return TaskOutcome(task.task_id, "A", False, self.calls_used - calls_before, 0, round(time.monotonic() - t0, 3), str(exc))

    async def _run_arm_b(self, task: EvalTask) -> TaskOutcome:
        """Agentless 3-step: localize -> repair -> validate (+1 repair retry)."""
        t0 = time.monotonic()
        snap = self._read_repo_snapshot(task)
        calls_before = self.calls_used
        tokens_sum = 0
        try:
            # 1. Localize
            loc_raw, t1 = await self._call_llm({
                "alias": "fast",
                "role": "localizer",
                "task_id": task.task_id,
                "messages": [
                    {"role": "system", "content": 'Return JSON: {"target_files": ["path.py"]}'},
                    {"role": "user", "content": f"Task: {task.prompt}\nCandidate files: {list(snap.keys()) or task.source_files}"},
                ],
                "max_tokens": 300,
            })
            tokens_sum += t1
            loc_parsed = _extract_json(loc_raw) or {}
            targets = loc_parsed.get("target_files") or list(snap.keys()) or task.source_files

            # 2. Repair + 3. Validate (up to 2 attempts with local L0 check)
            verifier = VerificationPipeline(test_runner=SandboxedTestRunner(use_docker=False))
            files: Dict[str, str] = {}
            feedback = ""
            for attempt in range(2):
                rep_raw, t2 = await self._call_llm({
                    "alias": "code",
                    "role": "agentless_repair",
                    "task_id": task.task_id,
                    "messages": [
                        {"role": "system", "content": 'Return JSON: {"files": {"path.py": "full source"}}'},
                        {"role": "user", "content": f"Task: {task.prompt}\nTargets: {targets}\nSnapshot: {json.dumps(snap)}\nFeedback: {feedback}"},
                    ],
                    "max_tokens": 1800,
                })
                tokens_sum += t2
                rep_parsed = _extract_json(rep_raw) or {}
                if isinstance(rep_parsed.get("files"), dict):
                    files = {str(k): str(v) for k, v in rep_parsed["files"].items()}
                # Validate L0 syntax before final check
                ok_syntax = True
                for fname, src in files.items():
                    ok_l0, err_l0 = verifier.verify_l0("", [fname], list(files.keys()), patch_code=src)
                    if not ok_l0:
                        ok_syntax = False
                        feedback = err_l0 or "Syntax error"
                        break
                if ok_syntax and files:
                    break

            passed, err = _run_hidden_verification(task, files)
            return TaskOutcome(task.task_id, "B", passed, self.calls_used - calls_before, tokens_sum, round(time.monotonic() - t0, 3), err)
        except Exception as exc:
            return TaskOutcome(task.task_id, "B", False, self.calls_used - calls_before, tokens_sum, round(time.monotonic() - t0, 3), str(exc))

    async def _run_arm_e(self, task: EvalTask) -> TaskOutcome:
        """Swarm + Pre-Mortem + L0..L2 + Mutation Gate."""
        t0 = time.monotonic()
        calls_before = self.calls_used
        tokens_sum = 0

        async def _counted_caller(req: dict, **kwargs):
            nonlocal tokens_sum
            if self.calls_used >= self.max_total_calls:
                raise RuntimeError("Eval call budget exhausted")
            self.calls_used += 1
            enriched = dict(req)
            enriched.setdefault("task_id", task.task_id)
            res = self.llm_caller(enriched)
            if asyncio.iscoroutine(res):
                res = await res
            if isinstance(res, dict):
                tokens_sum += int(res.get("tokens_in", 0)) + int(res.get("tokens_out", 0))
                return res
            tokens_sum += int(getattr(res, "tokens_in", 0)) + int(getattr(res, "tokens_out", 0))
            return res

        with tempfile.TemporaryDirectory(prefix="rg_arm_e_") as tmp:
            work = Path(tmp)
            if task.repo_dir and task.repo_dir.is_dir():
                shutil.copytree(task.repo_dir, work, dirs_exist_ok=True)
            else:
                for rel in task.source_files:
                    dest = assert_path_in_scope(work, rel)
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_text("", encoding="utf-8")
            repo = SwarmRepository(":memory:")
            ctrl = SwarmController(
                run_id=f"eval_e_{task.task_id}",
                n=self.swarm_n,
                task_kind="build",
                root_path=str(work),
                repo=repo,
                capacity_map=self.capacity_map,
                llm_caller=_counted_caller,
            )
            try:
                rep = await ctrl.run_deliberation(goal=task.prompt)
                patched_files: Dict[str, str] = {}
                for cell in ctrl.cells:
                    patch_info = (rep.get("cell_patches") or {}).get(cell.cell_id)
                    if patch_info and patch_info.get("code") and cell.write_set:
                        patched_files[cell.write_set[0]] = str(patch_info["code"])
                passed, err = _run_hidden_verification(task, patched_files)
                return TaskOutcome(task.task_id, "E", passed, self.calls_used - calls_before, tokens_sum, round(time.monotonic() - t0, 3), err)
            except Exception as exc:
                return TaskOutcome(task.task_id, "E", False, self.calls_used - calls_before, tokens_sum, round(time.monotonic() - t0, 3), str(exc))

    async def _run_arm_f(self, task: EvalTask) -> TaskOutcome:
        """Arm F: Complexity Router (#10) + Semantic Cache (#9) + Adaptive Verification."""
        t0 = time.monotonic()
        calls_before = self.calls_used
        tokens_sum = 0
        assessment = assess_complexity(
            task.prompt,
            task_kind="build",
            requested_n=self.swarm_n,
            root_path=task.repo_dir,
            target_files=task.source_files,
        )
        if not hasattr(self, "_eval_cache"):
            self._eval_cache = SemanticCache(similarity_threshold=0.98)

        if assessment.tier == "low":
            snap = self._read_repo_snapshot(task)
            messages = [
                {"role": "system", "content": 'Respond ONLY as JSON: {"files": {"<path>": "<updated source>"}}'},
                {"role": "user", "content": f"Task: {task.prompt}\nRepo files:\n{json.dumps(snap)}"},
            ]
            hit = self._eval_cache.lookup(
                messages=messages,
                data_class="P",
                privacy_mode="free_with_redaction",
                repo_state_hash=str(hash(json.dumps(snap, sort_keys=True))),
                model_alias=assessment.recommended_alias,
            )
            if hit is not None:
                parsed = _extract_json(hit.content) or {}
                files = parsed.get("files") if isinstance(parsed.get("files"), dict) else {}
                passed, err = _run_hidden_verification(task, {str(k): str(v) for k, v in files.items()})
                return TaskOutcome(task.task_id, "F", passed, 0, 0, round(time.monotonic() - t0, 3), err)

            try:
                raw, tok = await self._call_llm({
                    "alias": assessment.recommended_alias,
                    "role": "adaptive_direct",
                    "task_id": task.task_id,
                    "complexity_tier": assessment.tier,
                    "messages": messages,
                    "max_tokens": 1400,
                    "temperature": 0.0,
                })
                tokens_sum += tok
                self._eval_cache.store(
                    messages=messages,
                    data_class="P",
                    privacy_mode="free_with_redaction",
                    repo_state_hash=str(hash(json.dumps(snap, sort_keys=True))),
                    model_alias=assessment.recommended_alias,
                    content=raw,
                    tokens_in=tok // 2,
                    tokens_out=tok - tok // 2,
                )
                parsed = _extract_json(raw) or {}
                files = parsed.get("files") if isinstance(parsed.get("files"), dict) else {}
                passed, err = _run_hidden_verification(task, {str(k): str(v) for k, v in files.items()})
                return TaskOutcome(task.task_id, "F", passed, self.calls_used - calls_before, tokens_sum, round(time.monotonic() - t0, 3), err)
            except Exception as exc:
                return TaskOutcome(task.task_id, "F", False, self.calls_used - calls_before, tokens_sum, round(time.monotonic() - t0, 3), str(exc))

        # Medium/high complexity escalates to adaptive SwarmController with recommended_n
        async def _counted_caller(req: dict, **kwargs):
            nonlocal tokens_sum
            if self.calls_used >= self.max_total_calls:
                raise RuntimeError("Eval call budget exhausted")
            self.calls_used += 1
            enriched = dict(req)
            enriched.setdefault("task_id", task.task_id)
            enriched.setdefault("complexity_tier", assessment.tier)
            res = self.llm_caller(enriched)
            if asyncio.iscoroutine(res):
                res = await res
            if isinstance(res, dict):
                tokens_sum += int(res.get("tokens_in", 0)) + int(res.get("tokens_out", 0))
                return res
            tokens_sum += int(getattr(res, "tokens_in", 0)) + int(getattr(res, "tokens_out", 0))
            return res

        with tempfile.TemporaryDirectory(prefix="rg_arm_f_") as tmp:
            work = Path(tmp)
            if task.repo_dir and task.repo_dir.is_dir():
                shutil.copytree(task.repo_dir, work, dirs_exist_ok=True)
            else:
                for rel in task.source_files:
                    dest = assert_path_in_scope(work, rel)
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_text("", encoding="utf-8")
            ctrl = SwarmController(
                run_id=f"eval_f_{task.task_id}",
                n=assessment.recommended_n,
                task_kind="build",
                root_path=str(work),
                repo=SwarmRepository(":memory:"),
                capacity_map=self.capacity_map,
                llm_caller=_counted_caller,
                adaptive_sizing=True,
            )
            try:
                rep = await ctrl.run_deliberation(goal=task.prompt)
                patched_files: Dict[str, str] = {}
                for cell in ctrl.cells:
                    patch_info = (rep.get("cell_patches") or {}).get(cell.cell_id)
                    if patch_info and patch_info.get("code") and cell.write_set:
                        patched_files[cell.write_set[0]] = str(patch_info["code"])
                passed, err = _run_hidden_verification(task, patched_files)
                return TaskOutcome(task.task_id, "F", passed, self.calls_used - calls_before, tokens_sum, round(time.monotonic() - t0, 3), err)
            except Exception as exc:
                return TaskOutcome(task.task_id, "F", False, self.calls_used - calls_before, tokens_sum, round(time.monotonic() - t0, 3), str(exc))

    def _load_checkpoint(self) -> Dict[str, Dict[str, dict]]:
        if not self.checkpoint_path or not self.checkpoint_path.is_file():
            return {}
        try:
            data = json.loads(self.checkpoint_path.read_text(encoding="utf-8"))
            restored: Dict[str, Dict[str, dict]] = {}
            for arm_k, arm_v in (data.get("arms") or {}).items():
                restored[arm_k] = {o["task_id"]: o for o in (arm_v.get("outcomes") or [])}
            return restored
        except Exception:
            return {}

    def _save_checkpoint(self, report: EvalReport) -> None:
        if not self.checkpoint_path:
            return
        self.checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
        self.checkpoint_path.write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")

    async def run(self, arms: Tuple[str, ...] = ("A", "B", "E"), task_limit: Optional[int] = 10) -> EvalReport:
        tasks = discover_eval_tasks(self.tasks_root, limit=task_limit)
        ckpt = self._load_checkpoint()
        arm_results: Dict[str, EvalArmResult] = {
            a_k: self._summarize_arm(a_k, [TaskOutcome(**o) for o in task_map.values()])
            for a_k, task_map in ckpt.items()
            if task_map
        }
        budget_exhausted = False

        runners = {"A": self._run_arm_a, "B": self._run_arm_b, "E": self._run_arm_e, "F": self._run_arm_f}

        for arm in arms:
            outcomes: List[TaskOutcome] = []
            prior = ckpt.get(arm, {})
            for task in tasks:
                if task.task_id in prior:
                    outcomes.append(TaskOutcome(**prior[task.task_id]))
                    continue
                if self.calls_used >= self.max_total_calls:
                    budget_exhausted = True
                    break
                print(f"[eval] starting arm={arm} task={task.task_id} (calls_used={self.calls_used}/{self.max_total_calls})", flush=True)
                out = await runners[arm](task)
                print(
                    f"[eval] finished arm={arm} task={task.task_id} passed={out.passed} "
                    f"calls={out.calls_used} tokens={out.tokens_used} duration={out.duration_s}s"
                    + (f" err={out.error[:120]}" if out.error else ""),
                    flush=True,
                )
                outcomes.append(out)
                if "budget exhausted" in (out.error or "").lower():
                    budget_exhausted = True

                arm_results[arm] = self._summarize_arm(arm, outcomes)
                self._save_checkpoint(EvalReport(arms=dict(arm_results), generated_at=time.time(), budget_exhausted=budget_exhausted))
                if budget_exhausted:
                    break

            arm_results[arm] = self._summarize_arm(arm, outcomes)
            if budget_exhausted:
                break

        report = EvalReport(arms=arm_results, generated_at=time.time(), budget_exhausted=budget_exhausted)
        self._save_checkpoint(report)
        return report

    @staticmethod
    def _summarize_arm(arm: str, outcomes: List[TaskOutcome]) -> EvalArmResult:
        passed_cnt = sum(1 for o in outcomes if o.passed)
        total = len(outcomes)
        p1 = round(passed_cnt / total, 4) if total else 0.0
        lo, hi = bootstrap_ci([o.passed for o in outcomes])
        tokens_tot = sum(o.tokens_used for o in outcomes)
        calls_tot = sum(o.calls_used for o in outcomes)
        cpvc = round(tokens_tot / passed_cnt, 2) if passed_cnt > 0 else None
        return EvalArmResult(
            arm=arm,
            tasks_run=total,
            tasks_passed=passed_cnt,
            pass_at_1=p1,
            ci_low=lo,
            ci_high=hi,
            tokens_total=tokens_tot,
            calls_total=calls_tot,
            cpvc=cpvc,
            outcomes=outcomes,
        )


async def _run_stage1_cli(
    tasks_root: str,
    checkpoint: str,
    arms: Tuple[str, ...],
    task_limit: int,
    swarm_n: int,
    max_calls: int,
) -> EvalReport:
    from ..gateway.upstream import build_default_gateway
    from ..settings import Settings
    from ..swarm.scheduler.planner_capacity import CapacityMap

    cfg = Settings.from_env()
    gw = build_default_gateway(
        settings=cfg,
        on_event=lambda ev, p: print(f"  [gw:{ev}] {p}", flush=True) if ev in ("run.error",) else None,
    )
    cmap = CapacityMap.from_gateway(gw)

    async def _live_caller(req: dict, **kwargs):
        alias = str(req.get("alias") or "lead")
        role = str(req.get("role") or kwargs.get("role") or "worker")
        t_c = time.monotonic()
        res = await gw.call(
            alias,
            req,
            priority=2,
            agent_id=str(req.get("agent_id") or kwargs.get("agent_id") or "eval"),
            role=role,
            run_id="stage1_live",
            data_class="P",
        )
        dt_c = round(time.monotonic() - t_c, 2)
        if dt_c > 5.0:
            print(f"  [slow-llm] role={role} alias={alias} took {dt_c}s", flush=True)
        return res

    harness = StagedEvalHarness(
        llm_caller=_live_caller,
        tasks_root=tasks_root,
        checkpoint_path=checkpoint,
        max_total_calls=max_calls,
        swarm_n=swarm_n,
        capacity_map=cmap,
    )
    return await harness.run(arms=arms, task_limit=task_limit)


def main(argv: Optional[List[str]] = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="RealGravity Staged Evaluation Harness")
    parser.add_argument("--stage", type=int, default=1)
    parser.add_argument("--tasks-root", default="backend/evals/tasks")
    parser.add_argument("--checkpoint", default="bridge/data/eval_stage1_live.json")
    parser.add_argument("--arms", nargs="+", default=["A", "B", "E", "F"], choices=["A", "B", "E", "F"])
    parser.add_argument("--task-limit", type=int, default=10)
    parser.add_argument("--swarm-n", type=int, default=3)
    parser.add_argument("--max-calls", type=int, default=200)
    args = parser.parse_args(argv)

    rep = asyncio.run(_run_stage1_cli(
        tasks_root=args.tasks_root,
        checkpoint=args.checkpoint,
        arms=tuple(args.arms),
        task_limit=args.task_limit,
        swarm_n=args.swarm_n,
        max_calls=args.max_calls,
    ))
    print(json.dumps({
        "budget_exhausted": rep.budget_exhausted,
        "arms": {
            k: {
                "tasks_run": v.tasks_run,
                "tasks_passed": v.tasks_passed,
                "pass_at_1": v.pass_at_1,
                "ci_low": v.ci_low,
                "ci_high": v.ci_high,
                "tokens_total": v.tokens_total,
                "calls_total": v.calls_total,
                "cpvc": v.cpvc,
            }
            for k, v in rep.arms.items()
        },
    }, indent=2))
    return 0


def generate_pareto_report(
    report: EvalReport,
    out_md: Optional[Path | str] = None,
    out_svg: Optional[Path | str] = None,
) -> Dict[str, Any]:
    """
    Compute Pareto-optimal arms across (Cost/Tokens vs Latency vs Pass@1) (#12)
    and optionally write Markdown summary + SVG Pareto frontier plot.
    """
    points: List[Dict[str, Any]] = []
    for arm_name, arm in sorted(report.arms.items()):
        avg_lat = round(
            sum(o.duration_s for o in arm.outcomes) / max(len(arm.outcomes), 1),
            3,
        )
        points.append({
            "arm": arm_name,
            "pass_at_1": arm.pass_at_1,
            "tokens_total": arm.tokens_total,
            "avg_latency_s": avg_lat,
            "cpvc": arm.cpvc,
        })

    # A point is Pareto-optimal if no other point dominates it on (higher pass@1, lower tokens, lower latency)
    frontier: List[Dict[str, Any]] = []
    for p in points:
        dominated = False
        for q in points:
            if q["arm"] == p["arm"]:
                continue
            no_worse = (
                q["pass_at_1"] >= p["pass_at_1"]
                and q["tokens_total"] <= p["tokens_total"]
                and q["avg_latency_s"] <= p["avg_latency_s"]
            )
            strictly_better = (
                q["pass_at_1"] > p["pass_at_1"]
                or q["tokens_total"] < p["tokens_total"]
                or q["avg_latency_s"] < p["avg_latency_s"]
            )
            if no_worse and strictly_better:
                dominated = True
                break
        p["pareto_optimal"] = not dominated
        if p["pareto_optimal"]:
            frontier.append(p)

    lines = [
        "# RealGravity Pareto Benchmark Report",
        "",
        "| Arm | Pass@1 | Total Tokens | Avg Latency (s) | CPVC | Pareto Optimal |",
        "| --- | ---: | ---: | ---: | ---: | :---: |",
    ]
    for p in points:
        cpvc_s = f"{p['cpvc']:.2f}" if p["cpvc"] is not None else "N/A"
        mark = "YES" if p["pareto_optimal"] else "no"
        lines.append(f"| Arm {p['arm']} | {p['pass_at_1']:.2f} | {p['tokens_total']} | {p['avg_latency_s']:.3f} | {cpvc_s} | {mark} |")
    md_text = "\n".join(lines) + "\n"

    max_tok = max([p["tokens_total"] for p in points] + [1])
    svg_circles: List[str] = []
    colors = {"A": "#2563eb", "B": "#d97706", "E": "#dc2626", "F": "#10b981"}
    for p in points:
        cx = 60 + int((p["tokens_total"] / max_tok) * 400)
        cy = 240 - int(p["pass_at_1"] * 180)
        col = colors.get(p["arm"], "#64748b")
        ring = ' stroke="#111827" stroke-width="2.5"' if p["pareto_optimal"] else ""
        svg_circles.append(
            f'<circle cx="{cx}" cy="{cy}" r="8" fill="{col}"{ring} />'
            f'<text x="{cx + 11}" y="{cy + 4}" font-size="11" font-family="monospace" fill="#1e293b">Arm {p["arm"]} ({p["pass_at_1"]:.2f})</text>'
        )
    svg_text = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="540" height="280" viewBox="0 0 540 280">\n'
        '  <rect width="540" height="280" fill="#faf7f2" />\n'
        '  <line x1="60" y1="240" x2="490" y2="240" stroke="#94a3b8" stroke-width="1.5" />\n'
        '  <line x1="60" y1="40" x2="60" y2="240" stroke="#94a3b8" stroke-width="1.5" />\n'
        '  <text x="275" y="268" text-anchor="middle" font-size="12" font-family="sans-serif" fill="#334155">Total Tokens (Lower = Cheaper)</text>\n'
        '  <text x="20" y="140" text-anchor="middle" font-size="12" font-family="sans-serif" fill="#334155" transform="rotate(-90 20 140)">Pass@1</text>\n'
        + "\n".join(f"  {c}" for c in svg_circles)
        + "\n</svg>\n"
    )

    if out_md:
        p_md = Path(out_md)
        p_md.parent.mkdir(parents=True, exist_ok=True)
        p_md.write_text(md_text, encoding="utf-8")
    if out_svg:
        p_svg = Path(out_svg)
        p_svg.parent.mkdir(parents=True, exist_ok=True)
        p_svg.write_text(svg_text, encoding="utf-8")

    return {"points": points, "frontier": frontier, "markdown": md_text, "svg": svg_text}


if __name__ == "__main__":
    raise SystemExit(main())
