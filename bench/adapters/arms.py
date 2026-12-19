"""
Unified RealGravity Benchmark Arm Adapters (A0, A1, A2, E3/E5/E10, F, ablations).

Every LLM call routes through bench/tools/meter_proxy.py so token counts, latency,
raw gzipped transcripts, and SHA-256 hash chains share a single source of truth.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
BRIDGE_DIR = REPO_ROOT / "bridge"
if str(BRIDGE_DIR) not in sys.path:
    sys.path.insert(0, str(BRIDGE_DIR))
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from bench.adapters.localizer import localize_files
from bench.adapters.patch_utils import files_to_unified_diff, read_repo_text_files
from deskmates_bridge.gateway.cache import SemanticCache
from deskmates_bridge.gateway.complexity import assess_complexity
from deskmates_bridge.swarm.controller import SwarmController
from deskmates_bridge.swarm.planner import assert_path_in_scope
from deskmates_bridge.swarm.privacy.egress import EgressFirewall
from deskmates_bridge.swarm.scheduler.planner_capacity import CapacityBucket, CapacityMap
from deskmates_bridge.swarm.store.repo import SwarmRepository
from deskmates_bridge.swarm.verify.pipeline import SandboxedTestRunner, VerificationPipeline

BUDGET_CLASSES: Dict[str, Dict[str, float]] = {
    "B-small": {"tokens": 60_000, "calls": 25, "wall_s": 300.0},
    "B-med": {"tokens": 250_000, "calls": 80, "wall_s": 900.0},
    "B-large": {"tokens": 600_000, "calls": 150, "wall_s": 1800.0},
}


@dataclass
class TaskSpec:
    task_id: str
    task_dir: Path
    suite: str
    category: str
    difficulty: str
    family: str
    prompt: str
    repo_dir: Path
    hidden_tests_path: Optional[Path]
    source_files: List[str]
    test_command: str = "pytest -q test_hidden_eval.py"
    timeout_s: float = 30.0
    extra: Dict[str, Any] = field(default_factory=dict)


def load_task(task_dir: Path) -> TaskSpec:
    yaml_path = task_dir / "task.yaml"
    meta = yaml.safe_load(yaml_path.read_text(encoding="utf-8")) if yaml_path.is_file() else {}
    meta = meta or {}
    repo_dir = task_dir / "repo"
    files = list(meta.get("files") or [])
    if not files and repo_dir.is_dir():
        files = [
            p.relative_to(repo_dir).as_posix()
            for p in sorted(repo_dir.rglob("*.py"))
            if "test_" not in p.name and "hidden_tests" not in p.name
        ]
    hidden = task_dir / "hidden_tests.py"
    return TaskSpec(
        task_id=str(meta.get("task_id") or task_dir.name),
        task_dir=task_dir,
        suite=str(meta.get("suite") or "unknown"),
        category=str(meta.get("category") or "feature"),
        difficulty=str(meta.get("difficulty") or "M"),
        family=str(meta.get("family") or task_dir.name),
        prompt=(task_dir / "prompt.txt").read_text(encoding="utf-8").strip(),
        repo_dir=repo_dir,
        hidden_tests_path=hidden if hidden.is_file() else None,
        source_files=files,
        test_command=str(meta.get("test_command") or "pytest -q test_hidden_eval.py"),
        timeout_s=float(meta.get("timeout_s") or 30.0),
        extra=meta,
    )


def _extract_json(raw: str) -> Optional[Dict[str, Any]]:
    clean = raw.strip()
    if not clean:
        return None
    if clean.startswith("```"):
        clean = re.sub(r"^```[a-zA-Z0-9_-]*\s*\n?", "", clean)
        clean = re.sub(r"\n?```\s*$", "", clean).strip()
    try:
        parsed = json.loads(clean)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        m = re.search(r"\{.*\}", clean, re.DOTALL)
        if m:
            try:
                parsed = json.loads(m.group(0))
                return parsed if isinstance(parsed, dict) else None
            except Exception:
                return None
    return None


class ProxyLLMClient:
    """Calls the Metering Proxy exclusively; tracks exact per-run tokens/calls/wait."""

    def __init__(
        self,
        *,
        proxy_url: str,
        run_id: str,
        arm: str,
        task_id: str,
        model: str,
        seed: int,
        token_cap: int,
        call_cap: int,
        temperature: float = 0.2,
        firewall: Optional[EgressFirewall] = None,
        disable_thinking: bool = False,
        allowed_models: Optional[List[str]] = None,
    ) -> None:
        self.proxy_url = proxy_url.rstrip("/")
        self.run_id = run_id
        self.arm = arm
        self.task_id = task_id
        self.model = model
        self.allowed_models = set(allowed_models) if allowed_models else set()
        self.seed = seed
        self.token_cap = token_cap
        self.call_cap = call_cap
        self.temperature = temperature
        self.firewall = firewall
        self.disable_thinking = disable_thinking
        self.calls_used = 0
        self.tokens_in = 0
        self.tokens_out = 0
        self.rate_wait_s = 0.0
        self.rate_429_count = 0
        self.retries = 0
        self.infra_errors: List[str] = []
        self.time_to_first_call_s: Optional[float] = None
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(connect=10.0, read=120.0, write=30.0, pool=10.0))

    @property
    def tokens_total(self) -> int:
        return self.tokens_in + self.tokens_out

    async def aclose(self) -> None:
        await self._client.aclose()

    async def __call__(self, req: dict, **kwargs: Any) -> Dict[str, Any]:
        if self.calls_used >= self.call_cap:
            raise RuntimeError(f"BUDGET_EXHAUSTED: call cap {self.call_cap} reached")
        if self.tokens_total >= self.token_cap:
            raise RuntimeError(f"BUDGET_EXHAUSTED: token cap {self.token_cap} reached")

        req_model = str(req.get("model") or "")
        effective_model = req_model if (self.allowed_models and req_model in self.allowed_models) else self.model
        messages = list(req.get("messages") or [])
        if self.firewall is not None:
            provider_hint = effective_model.split("/", 1)[0] if "/" in effective_model else "unknown"
            messages = self.firewall.filter_payload(
                provider=provider_hint,
                model=effective_model,
                key_id="bench_env",
                messages=messages,
                run_id=self.run_id,
            )

        temp = float(req.get("temperature", self.temperature))
        max_tokens = int(req.get("max_tokens", 2048))
        payload: Dict[str, Any] = {
            "model": effective_model,
            "messages": messages,
            "max_tokens": min(max_tokens, 12288),
            "temperature": temp,
        }
        if self.disable_thinking and effective_model.startswith("nvidia/"):
            payload["chat_template_kwargs"] = {"enable_thinking": False}
        headers = {
            "X-RG-Run-Id": self.run_id,
            "X-RG-Arm": self.arm,
            "X-RG-Task-Id": self.task_id,
            "X-RG-Seed": str(self.seed),
        }
        if req.get("retry_of"):
            headers["X-RG-Retry-Of"] = str(req["retry_of"])

        import random as _rand

        last_err = ""
        # Cap total attempts at 3; every attempt re-acquires a token through the proxy limiter.
        for attempt in range(3):
            self.calls_used += 1
            t0 = time.monotonic()
            try:
                resp = await self._client.post(f"{self.proxy_url}/v1/chat/completions", json=payload, headers=headers)
            except Exception as exc:
                last_err = f"INFRA_ERROR: {type(exc).__name__}: {exc}"
                self.infra_errors.append(last_err)
                if attempt < 2:
                    self.retries += 1
                    wait_s = min(60.0 * (2 ** attempt), 120.0) + _rand.uniform(0.5, 4.0)
                    self.rate_wait_s += wait_s
                    await asyncio.sleep(wait_s)
                    continue
                raise RuntimeError(last_err)

            if self.time_to_first_call_s is None:
                self.time_to_first_call_s = round(time.monotonic() - t0, 3)

            if resp.headers.get("x-rg-breaker-open") == "1":
                last_err = f"INFRA_ERROR: ProviderCooldown {resp.text[:160]}"
                self.infra_errors.append(last_err)
                raise RuntimeError(last_err)

            if resp.status_code in (429, 502, 503, 504):
                if resp.status_code == 429:
                    self.rate_429_count += 1
                retry_hdr = resp.headers.get("retry-after")
                if retry_hdr and retry_hdr.replace(".", "", 1).isdigit():
                    wait_s = float(retry_hdr)
                elif resp.status_code == 429:
                    wait_s = (60.0 * (2 ** attempt)) + _rand.uniform(0.5, 5.0)
                else:
                    wait_s = min(3.0 * (2 ** attempt), 25.0) + _rand.uniform(0.2, 1.5)
                last_err = f"INFRA_ERROR: HTTP {resp.status_code} {resp.text[:180]}"
                self.infra_errors.append(last_err)
                if attempt < 2:
                    self.retries += 1
                    self.rate_wait_s += wait_s
                    await asyncio.sleep(wait_s)
                    continue
                raise RuntimeError(last_err)

            if resp.status_code >= 400:
                raise RuntimeError(f"INFRA_ERROR: HTTP {resp.status_code} {resp.text[:220]}")

            data = resp.json()
            msg_obj = ((data.get("choices") or [{}])[0].get("message") or {})
            content = msg_obj.get("content")
            if content is None:
                # Some reasoning models emit empty content if tokens exhausted on reasoning.
                content = ""
            content_str = str(content)
            if self.firewall is not None:
                content_str = self.firewall.restore_response(content_str)
            usage = data.get("usage") or {}
            t_in = int(usage.get("prompt_tokens") or 0)
            t_out = int(usage.get("completion_tokens") or 0)
            self.tokens_in += t_in
            self.tokens_out += t_out
            return {
                "content": content_str,
                "tokens_in": t_in,
                "tokens_out": t_out,
                "model": self.model,
                "provider": self.model.split("/", 1)[0] if "/" in self.model else "unknown",
            }
        raise RuntimeError(last_err or "INFRA_ERROR: exhausted retries")


def assert_not_mock_caller(caller: Any, allow_mock: bool = False) -> None:
    if allow_mock:
        return
    mod = getattr(caller, "__module__", "") or ""
    cls_name = type(caller).__name__
    for marker in ("tests", "fake", "mock", "stub"):
        if marker in mod.lower() or marker in cls_name.lower():
            raise RuntimeError(f"Integrity violation (Section 0.1): mock/fake caller detected ({mod}.{cls_name})")


def run_hidden_tests_on_patch(
    task: TaskSpec,
    updated_files: Dict[str, str],
) -> Tuple[bool, Optional[str], float, int, int, str]:
    """
    Apply updated_files onto a clean copy of task.repo_dir, copy hidden_tests.py in
    ONLY after agent execution completes, and run pytest.
    Returns (passed, error_msg, pass_fraction, n_passed, n_total, raw_log).
    """
    if not task.hidden_tests_path or not task.hidden_tests_path.is_file():
        return False, "Missing hidden_tests.py", 0.0, 0, 0, ""

    with tempfile.TemporaryDirectory(prefix="rg_hidden_") as tmp:
        work = Path(tmp)
        if task.repo_dir.is_dir():
            shutil.copytree(task.repo_dir, work, dirs_exist_ok=True)
        for rel, content in updated_files.items():
            dest = assert_path_in_scope(work, rel)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(content, encoding="utf-8")
        (work / "test_hidden_eval.py").write_text(task.hidden_tests_path.read_text(encoding="utf-8"), encoding="utf-8")
        try:
            env = dict(os.environ)
            # Strip provider keys from hidden-test subprocess.
            for k in list(env.keys()):
                if any(s in k.upper() for s in ("API_KEY", "TOKEN", "SECRET")):
                    env.pop(k, None)
            proc = subprocess.run(
                [sys.executable, "-m", "pytest", "-q", "--tb=short", "test_hidden_eval.py"],
                cwd=work,
                capture_output=True,
                text=True,
                timeout=task.timeout_s,
                env=env,
                check=False,
            )
            raw = (proc.stdout + "\n" + proc.stderr).strip()
            m_pass = re.search(r"(\d+)\s+passed", raw)
            m_fail = re.search(r"(\d+)\s+failed", raw)
            m_err = re.search(r"(\d+)\s+error", raw)
            n_pass = int(m_pass.group(1)) if m_pass else 0
            n_fail = int(m_fail.group(1)) if m_fail else 0
            n_err = int(m_err.group(1)) if m_err else 0
            total = n_pass + n_fail + n_err
            frac = round(n_pass / total, 4) if total > 0 else (1.0 if proc.returncode == 0 else 0.0)
            if proc.returncode == 0:
                return True, None, frac, n_pass, max(total, n_pass), raw
            # Prefer stdout FAILED/short summary lines over trailing stderr deprecation warnings.
            err_lines = [ln for ln in proc.stdout.splitlines() if ln.startswith(("FAILED", "ERROR", "E   ")) or "failed" in ln.lower()]
            summary_err = "\n".join(err_lines[:10]) if err_lines else (proc.stdout.strip() or raw)
            return False, summary_err[:400], frac, n_pass, total, raw
        except subprocess.TimeoutExpired:
            return False, f"TIMEOUT after {task.timeout_s}s", 0.0, 0, 0, f"TIMEOUT after {task.timeout_s}s"
        except Exception as exc:
            return False, str(exc), 0.0, 0, 0, str(exc)


def _run_visible_tests_only(work: Path, timeout_s: float = 15.0) -> Tuple[bool, str]:
    vis = [p.relative_to(work).as_posix() for p in sorted(work.rglob("test_*.py")) if "hidden" not in p.name]
    if not vis:
        return True, "no visible tests"
    env = {k: v for k, v in os.environ.items() if not any(s in k.upper() for s in ("API_KEY", "TOKEN", "SECRET"))}
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "--tb=short", *vis],
            cwd=work, capture_output=True, text=True, timeout=timeout_s, env=env, check=False,
        )
        return proc.returncode == 0, (proc.stdout + "\n" + proc.stderr).strip()[-1000:]
    except Exception as exc:
        return False, str(exc)


async def run_arm_on_task(
    *,
    arm: str,
    task: TaskSpec,
    proxy_url: str,
    run_id: str,
    model: str,
    seed: int,
    token_cap: int,
    call_cap: int,
    wall_cap_s: float,
    db_path: Path,
    temperature: float = 0.2,
    a2_max_rounds: int = 4,
    allow_mock: bool = False,
    disable_thinking: bool = False,
) -> Dict[str, Any]:
    """Run one (arm, task, model, seed) cell and return a structured outcome record."""
    t_wall0 = time.monotonic()
    snap = read_repo_text_files(task.repo_dir, task.source_files or None)
    # Leakage guard: never include hidden tests in snapshot sent to agent.
    snap = {k: v for k, v in snap.items() if "hidden_test" not in k.lower()}

    fw = None if arm == "E-noFW" else EgressFirewall(privacy_mode="free_with_redaction", data_class="P")
    caller = ProxyLLMClient(
        proxy_url=proxy_url,
        run_id=run_id,
        arm=arm,
        task_id=task.task_id,
        model=model,
        seed=seed,
        token_cap=token_cap,
        call_cap=call_cap,
        temperature=temperature,
        firewall=fw,
        disable_thinking=disable_thinking,
    )
    assert_not_mock_caller(caller, allow_mock=allow_mock)

    updated_files: Dict[str, str] = {}
    self_confidence: Optional[float] = None
    self_verdict: Optional[str] = None
    assurance_verdict: Optional[str] = None
    assurance_passed: Optional[bool] = None
    assurance_bundle_path: Optional[str] = None
    swarm_meta: Dict[str, Any] = {}
    time_to_first_patch_s: Optional[float] = None
    outcome = "FAIL"
    err_msg: Optional[str] = None
    hidden_raw = ""
    partial_frac = 0.0
    n_pass = 0
    n_total = 0
    swarm_run_id = f"bench_{seed}_{task.task_id}_{arm}"

    try:
        async def _exec_arm() -> None:
            nonlocal updated_files, self_confidence, self_verdict
            nonlocal assurance_verdict, assurance_passed, time_to_first_patch_s, swarm_meta

            if arm == "A0":
                res = await caller({
                    "alias": "code",
                    "role": "single_model",
                    "messages": [
                        {
                            "role": "system",
                            "content": (
                                "Solve the engineering task by editing only the needed source files. "
                                'Respond ONLY as JSON: {"files": {"path.py": "full updated source"}, '
                                '"confidence": 0.0-1.0, "verdict": "PASS"|"FAIL"}'
                            ),
                        },
                        {"role": "user", "content": f"Task:\n{task.prompt}\n\nRepository files:\n{json.dumps(snap)}"},
                    ],
                    "max_tokens": 8192,
                })
                parsed = _extract_json(res["content"]) or {}
                if isinstance(parsed.get("files"), dict):
                    updated_files = {str(k): str(v) for k, v in parsed["files"].items()}
                    time_to_first_patch_s = round(time.monotonic() - t_wall0, 3)
                if parsed.get("confidence") is not None:
                    self_confidence = float(parsed["confidence"])
                if parsed.get("verdict") in ("PASS", "FAIL"):
                    self_verdict = str(parsed["verdict"])

            elif arm == "A1":
                # Agentless 3-stage: localize -> repair -> L0 validate (+1 retry)
                ranked = localize_files(task.repo_dir, task.prompt, top_k=8)
                candidates = [p for p, _ in ranked] or list(snap.keys())
                loc = await caller({
                    "alias": "fast",
                    "role": "localizer",
                    "messages": [
                        {"role": "system", "content": 'Return JSON: {"target_files": ["path.py"]}'},
                        {"role": "user", "content": f"Task:\n{task.prompt}\nRanked candidates:\n{candidates}"},
                    ],
                    "max_tokens": 500,
                })
                loc_p = _extract_json(loc["content"]) or {}
                targets = [str(f) for f in (loc_p.get("target_files") or candidates[:4])]
                sub_snap = {k: snap[k] for k in targets if k in snap} or snap
                verifier = VerificationPipeline(test_runner=SandboxedTestRunner(use_docker=False))
                feedback = ""
                for _attempt in range(2):
                    rep = await caller({
                        "alias": "code",
                        "role": "agentless_repair",
                        "messages": [
                            {
                                "role": "system",
                                "content": (
                                    'Return ONLY JSON: {"files": {"path.py": "full updated source"}, '
                                    '"confidence": 0.0-1.0, "verdict": "PASS"|"FAIL"}'
                                ),
                            },
                            {"role": "user", "content": f"Task:\n{task.prompt}\nTargets: {targets}\nFiles:\n{json.dumps(sub_snap)}\nFeedback:\n{feedback}"},
                        ],
                        "max_tokens": 8192,
                    })
                    parsed = _extract_json(rep["content"]) or {}
                    if isinstance(parsed.get("files"), dict):
                        updated_files = {str(k): str(v) for k, v in parsed["files"].items()}
                        if time_to_first_patch_s is None:
                            time_to_first_patch_s = round(time.monotonic() - t_wall0, 3)
                    if parsed.get("confidence") is not None:
                        self_confidence = float(parsed["confidence"])
                    if parsed.get("verdict") in ("PASS", "FAIL"):
                        self_verdict = str(parsed["verdict"])
                    ok_l0 = bool(updated_files)
                    for fn, src in updated_files.items():
                        ok_i, err_i = verifier.verify_l0("", [fn], list(updated_files.keys()), patch_code=src)
                        if not ok_i:
                            ok_l0 = False
                            feedback = err_i or f"Syntax error in {fn}"
                            break
                    if ok_l0:
                        break

            elif arm in ("A2", "A2x3"):
                # A2: Budget-matched monolithic iterative loop with local visible-test feedback + self-review
                # A2x3: Best-of-3 independent monolithic trajectories (stress baseline matching E3 token cost)
                n_restarts = 3 if arm == "A2x3" else 1
                verifier = VerificationPipeline(test_runner=SandboxedTestRunner(use_docker=False))
                best_files: Dict[str, str] = {}
                best_score = -1
                for restart_idx in range(n_restarts):
                    feedback = ""
                    cand_best: Dict[str, str] = {}
                    cand_score = 0
                    for rnd in range(a2_max_rounds):
                        if caller.tokens_total >= int(token_cap * 0.92) or caller.calls_used >= call_cap - 1:
                            break
                        rep = await caller({
                            "alias": "code",
                            "role": "monolithic_iter",
                            "messages": [
                                {
                                    "role": "system",
                                    "content": (
                                        "You are a senior software engineer solving a repository task iteratively. "
                                        "Edit only the files required. "
                                        'Respond ONLY as JSON: {"files": {"path.py": "full updated source"}, "notes": "..."}'
                                    ),
                                },
                                {
                                    "role": "user",
                                    "content": (
                                        f"Attempt {restart_idx + 1}/{n_restarts}, Round {rnd + 1}/{a2_max_rounds}\nTask:\n{task.prompt}\n\n"
                                        f"Repository snapshot:\n{json.dumps(snap)}\n\n"
                                        f"Previous test/syntax feedback:\n{feedback or 'None (initial attempt)'}"
                                    ),
                                },
                            ],
                            "max_tokens": 8192,
                            "temperature": 0.4 if n_restarts > 1 else temperature,
                        })
                        parsed = _extract_json(rep["content"]) or {}
                        cand = parsed.get("files") if isinstance(parsed.get("files"), dict) else {}
                        if cand:
                            cand_map = {str(k): str(v) for k, v in cand.items()}
                            if time_to_first_patch_s is None:
                                time_to_first_patch_s = round(time.monotonic() - t_wall0, 3)
                            cand_best = cand_map
                            with tempfile.TemporaryDirectory(prefix="rg_a2_") as tmp:
                                work = Path(tmp)
                                shutil.copytree(task.repo_dir, work, dirs_exist_ok=True)
                                l0_errs = []
                                for fn, src in cand_map.items():
                                    dest = assert_path_in_scope(work, fn)
                                    dest.parent.mkdir(parents=True, exist_ok=True)
                                    dest.write_text(src, encoding="utf-8")
                                    ok_i, err_i = verifier.verify_l0("", [fn], list(cand_map.keys()), patch_code=src)
                                    if not ok_i:
                                        l0_errs.append(f"{fn}: {err_i}")
                                if l0_errs:
                                    cand_score = max(cand_score, 1)
                                    feedback = "Syntax/L0 failed:\n" + "\n".join(l0_errs)
                                    continue
                                cand_score = max(cand_score, 2)
                                vis_ok, vis_out = _run_visible_tests_only(work, timeout_s=min(task.timeout_s, 20.0))
                                if not vis_ok:
                                    feedback = f"Visible tests failed:\n{vis_out}"
                                    continue
                                cand_score = max(cand_score, 3)
                            # Self-review step within budget
                            if caller.calls_used < call_cap and caller.tokens_total < token_cap:
                                rev = await caller({
                                    "alias": "qa",
                                    "role": "monolithic_self_review",
                                    "messages": [
                                        {
                                            "role": "system",
                                            "content": (
                                                "Critically review your proposed patch against EVERY requirement and edge case in the task. "
                                                'Respond ONLY as JSON: {"verdict": "PASS"|"FAIL", "confidence": 0.0-1.0, "issues": ["..."]}'
                                            ),
                                        },
                                        {
                                            "role": "user",
                                            "content": f"Task:\n{task.prompt}\nPatch diff:\n{files_to_unified_diff(snap, cand_map)[:16000]}",
                                        },
                                    ],
                                    "max_tokens": 900,
                                })
                                rev_p = _extract_json(rev["content"]) or {}
                                if rev_p.get("confidence") is not None:
                                    self_confidence = float(rev_p["confidence"])
                                if rev_p.get("verdict") in ("PASS", "FAIL"):
                                    self_verdict = str(rev_p["verdict"])
                                issues = rev_p.get("issues") or []
                                if self_verdict == "PASS" or not issues:
                                    cand_score = max(cand_score, 4)
                                    break
                                feedback = "Self-review found issues:\n" + "\n".join(str(x) for x in issues[:8])
                    if cand_best and cand_score > best_score:
                        best_score = cand_score
                        best_files = cand_best
                updated_files = best_files

            elif arm == "A-bash":
                from deskmates_bridge.swarm.agents.bash_agent import BashAgent

                agent = BashAgent(caller, max_steps=8, cmd_timeout_s=min(task.timeout_s, 20.0))
                targets = list(task.source_files) if task.source_files else [p for p, _ in localize_files(task.repo_dir, task.prompt, top_k=4)]
                updated_files, bash_meta = await agent.solve(
                    goal=task.prompt,
                    repo_dir=task.repo_dir,
                    allowed_files=targets,
                )
                swarm_meta.update(bash_meta)
                if updated_files:
                    time_to_first_patch_s = round(time.monotonic() - t_wall0, 3)

            elif arm == "E2-het-fast":
                # Lean Agentless + Cross-Family Adversarial Tester fast path:
                # 1) Coder model generates 2 diverse raw-fenced candidate patches
                # 2) Score both on L0/L1 + real repo visible tests
                # 3) Strictly different model family writes adversarial tests AFTER seeing AST skeleton
                # 4) Targeted rework up to 2 rounds if visible or adversarial tests fail
                # 5) Mutation gate + honest assurance verdict (hard-gated on visible tests)
                from deskmates_bridge.swarm.agents.coder import CoderAgent
                from deskmates_bridge.swarm.agents.tester import TesterAgent, extract_ast_skeleton
                from deskmates_bridge.swarm.blackboard import Blackboard
                from deskmates_bridge.swarm.bus import MessageBus
                from deskmates_bridge.swarm.controller import run_visible_tests
                from deskmates_bridge.swarm.events import SwarmEventStream
                from deskmates_bridge.swarm.verify.mutation import run_mutation_gate

                coder_model = model
                env_tester = os.getenv("RG_TESTER_MODEL", "").strip()
                tester_model = env_tester or (
                    "nvidia/nvidia/nemotron-3.5-lightning-30b-a3b"
                    if "nemotron" not in model.lower()
                    else "nvidia/qwen/qwen4-35b-a3b"
                )
                caller.allowed_models.update([coder_model, tester_model])

                targets = list(task.source_files) if task.source_files else [p for p, _ in localize_files(task.repo_dir, task.prompt, top_k=4)]
                target_file = targets[0] if targets else "solution.py"
                existing_code = snap.get(target_file, "")

                bus = MessageBus()
                bb = Blackboard()
                evs = SwarmEventStream()
                verifier = VerificationPipeline(test_runner=SandboxedTestRunner(use_docker=False))

                async def _coder_call(req: Dict[str, Any]) -> Dict[str, Any]:
                    req = dict(req)
                    req["model"] = coder_model
                    return await caller(req)

                async def _tester_call(req: Dict[str, Any]) -> Dict[str, Any]:
                    req = dict(req)
                    req["model"] = tester_model
                    return await caller(req)

                coder = CoderAgent("coder_fast", "coder", "code", coder_model, "coder", 0.2, bus, bb, evs, _coder_call)
                tester = TesterAgent("tester_fast", "tester", "qa", tester_model, "tester", 0.2, bus, bb, evs, _tester_call)
                contract = {"cell_id": "fast_1", "write_set": [target_file], "acceptance_tests": ["test_fast"]}

                # Step 1: 2 diverse raw-fenced candidates
                candidates: List[Dict[str, Any]] = []
                for c_idx, temp in enumerate((0.15, 0.55)):
                    if caller.tokens_total >= int(token_cap * 0.85) or caller.calls_used >= call_cap - 2:
                        break
                    prop = await coder.propose_patch(
                        cell_id="fast_1",
                        files=[target_file],
                        contract_spec=contract,
                        round_no=c_idx + 1,
                        run_id=swarm_run_id,
                        existing_code=existing_code,
                        goal=task.prompt,
                        temperature=temp,
                    )
                    code_s = str(prop.get("code") or "")
                    diff_s = str(prop.get("patch_diff") or "")
                    if not code_s.strip():
                        continue
                    if time_to_first_patch_s is None:
                        time_to_first_patch_s = round(time.monotonic() - t_wall0, 3)
                    l0_ok, l0_err = verifier.verify_l0(diff_s, [target_file], [target_file], patch_code=code_s)
                    l1_ok, l1_err = verifier.verify_l1(diff_s) if l0_ok else (False, l0_err)
                    vis_ok, vis_out, vis_found = (False, "", [])
                    if l0_ok and l1_ok:
                        vis_ok, vis_out, vis_found = run_visible_tests(task.repo_dir, {target_file: code_s}, timeout_s=min(task.timeout_s, 20.0))
                    candidates.append({
                        "code": code_s,
                        "diff": diff_s,
                        "l0_ok": l0_ok,
                        "l1_ok": l1_ok,
                        "vis_ok": vis_ok if vis_found else True,
                        "vis_found": vis_found,
                        "vis_out": vis_out,
                        "err": l0_err or l1_err or vis_out,
                    })

                if candidates:
                    # Pick best candidate before adversarial testing
                    candidates.sort(key=lambda c: (int(c["l0_ok"]), int(c["l1_ok"]), int(c["vis_ok"])), reverse=True)
                    best = candidates[0]

                    # Step 2: Cross-family adversarial test generation AFTER seeing candidate AST skeleton
                    adv_tests: List[str] = []
                    if caller.tokens_total < int(token_cap * 0.90) and caller.calls_used < call_cap - 1:
                        best_skel = extract_ast_skeleton(best["code"])
                        adv_tests = await tester.author_tests(
                            cell_id="fast_1",
                            contract_spec=contract,
                            round_no=1,
                            run_id=swarm_run_id,
                            existing_code=best["code"],
                            goal=task.prompt,
                            target_skeleton=best_skel,
                        )
                        # Single compact retry if cross-family Tester returned 0 valid tests.
                        if not adv_tests and caller.tokens_total < int(token_cap * 0.92) and caller.calls_used < call_cap - 1:
                            adv_tests = await tester.author_tests(
                                cell_id="fast_1",
                                contract_spec=contract,
                                round_no=2,
                                run_id=swarm_run_id,
                                existing_code=best["code"],
                                goal=task.prompt,
                                compact=True,
                                target_skeleton=best_skel,
                            )

                    # Re-rank all candidates against adversarial tests
                    def _score_cand(c: Dict[str, Any]) -> Tuple[int, int, int, int]:
                        adv_ok = 1
                        if adv_tests and c["l0_ok"] and c["l1_ok"]:
                            v = verifier.verify_candidate("fast_1", c["code"], c["diff"], [target_file], [target_file], adv_tests)
                            adv_ok = int(v.l2_passed)
                            c["adv_ok"] = bool(v.l2_passed)
                            c["adv_err"] = v.error_message
                        else:
                            c["adv_ok"] = None
                            c["adv_err"] = None
                        return (int(c["l0_ok"]), int(c["l1_ok"]), int(c["vis_ok"]), adv_ok)

                    for c in candidates:
                        c["_rank"] = _score_cand(c)
                    candidates.sort(key=lambda c: c["_rank"], reverse=True)
                    best = candidates[0]

                    # Step 3: Up to 2 targeted rework rounds on real failures
                    for rw in range(2):
                        vis_found_b = bool(best.get("vis_found"))
                        needs_rw = (
                            not best["l0_ok"]
                            or not best["l1_ok"]
                            or (vis_found_b and not best["vis_ok"])
                            or (adv_tests and best.get("adv_ok") is False and rw == 0)
                        )
                        if not needs_rw or caller.tokens_total >= int(token_cap * 0.92) or caller.calls_used >= call_cap - 1:
                            break
                        fb = "\n".join(x for x in (best.get("err") if not best["vis_ok"] or not best["l0_ok"] or not best["l1_ok"] else "", best.get("adv_err") or "") if x)
                        rw_prop = await coder.propose_patch(
                            cell_id="fast_1",
                            files=[target_file],
                            contract_spec=contract,
                            round_no=3 + rw,
                            run_id=swarm_run_id,
                            existing_code=best["code"],
                            goal=task.prompt,
                            feedback=fb[:2400],
                            temperature=0.15,
                        )
                        rw_code = str(rw_prop.get("code") or "")
                        rw_diff = str(rw_prop.get("patch_diff") or "")
                        if not rw_code.strip():
                            break
                        l0_ok, l0_err = verifier.verify_l0(rw_diff, [target_file], [target_file], patch_code=rw_code)
                        l1_ok, l1_err = verifier.verify_l1(rw_diff) if l0_ok else (False, l0_err)
                        vis_ok, vis_out, vis_found = run_visible_tests(task.repo_dir, {target_file: rw_code}, timeout_s=min(task.timeout_s, 20.0)) if (l0_ok and l1_ok) else (False, "", best.get("vis_found") or [])
                        adv_ok = None
                        adv_err = None
                        if adv_tests and l0_ok and l1_ok:
                            vv = verifier.verify_candidate("fast_rw", rw_code, rw_diff, [target_file], [target_file], adv_tests)
                            adv_ok = bool(vv.l2_passed)
                            adv_err = vv.error_message
                        rw_rank = (int(l0_ok), int(l1_ok), int(vis_ok if vis_found else True), int(bool(adv_ok)) if adv_tests else 1)
                        if rw_rank >= best["_rank"]:
                            best = {
                                "code": rw_code,
                                "diff": rw_diff,
                                "l0_ok": l0_ok,
                                "l1_ok": l1_ok,
                                "vis_ok": vis_ok if vis_found else True,
                                "vis_found": vis_found,
                                "vis_out": vis_out,
                                "err": l0_err or l1_err or vis_out,
                                "adv_ok": adv_ok,
                                "adv_err": adv_err,
                                "_rank": rw_rank,
                            }

                    updated_files = {target_file: best["code"]}
                    mut_score = None
                    if best["l0_ok"] and best["l1_ok"] and best["vis_ok"] and adv_tests and target_file.endswith(".py"):
                        mg = run_mutation_gate(
                            best["code"],
                            [(f"t_{i}", t) for i, t in enumerate(adv_tests)],
                            runner=verifier.test_runner,
                            min_score=0.5,
                            max_mutants=8,
                        )
                        mut_score = mg.mutation_score

                    # Fail closed: require L0, L1, visible repo tests (if present), AND non-empty passing
                    # cross-family adversarial tests. Never stamp PASS on visible-tests-only (prevents v7 FPs).
                    has_adv = len(adv_tests) > 0
                    vis_gate = bool(best["vis_ok"]) if best.get("vis_found") else True
                    hard_pass = bool(
                        best["l0_ok"]
                        and best["l1_ok"]
                        and vis_gate
                        and has_adv
                        and (best.get("adv_ok") is True)
                    )
                    assurance_passed = hard_pass
                    assurance_verdict = "PASS" if hard_pass else "FAIL"
                    swarm_meta.update({
                        "coder_model": coder_model,
                        "tester_model": tester_model,
                        "candidates_generated": len(candidates),
                        "visible_tests_found": best.get("vis_found") or [],
                        "visible_tests_passed": best.get("vis_ok"),
                        "adversarial_tests_count": len(adv_tests),
                        "adversarial_tests_passed": best.get("adv_ok"),
                        "assurance_fail_closed_missing_adv": not has_adv,
                        "mutation_score": mut_score,
                    })

            elif arm == "F":
                assessment = assess_complexity(task.prompt, task_kind="build", requested_n=5, root_path=task.repo_dir, target_files=task.source_files)
                swarm_meta["complexity_tier"] = assessment.tier
                swarm_meta["complexity_score"] = assessment.score
                swarm_meta["recommended_arm"] = assessment.recommended_arm
                if assessment.tier == "low":
                    cache = SemanticCache(similarity_threshold=0.98)
                    res = await caller({
                        "alias": assessment.recommended_alias,
                        "role": "adaptive_direct",
                        "messages": [
                            {"role": "system", "content": 'Respond ONLY as JSON: {"files": {"path.py": "full source"}, "confidence": 0.0-1.0, "verdict": "PASS"|"FAIL"}'},
                            {"role": "user", "content": f"Task:\n{task.prompt}\nFiles:\n{json.dumps(snap)}"},
                        ],
                        "max_tokens": 8192,
                        "temperature": 0.0,
                    })
                    _ = cache  # kept explicit for parity
                    parsed = _extract_json(res["content"]) or {}
                    if isinstance(parsed.get("files"), dict):
                        updated_files = {str(k): str(v) for k, v in parsed["files"].items()}
                        time_to_first_patch_s = round(time.monotonic() - t_wall0, 3)
                    if parsed.get("confidence") is not None:
                        self_confidence = float(parsed["confidence"])
                    if parsed.get("verdict") in ("PASS", "FAIL"):
                        self_verdict = str(parsed["verdict"])
                else:
                    updated_files, assurance_verdict, assurance_passed, swarm_meta = await _run_swarm_arm(
                        arm=arm, n=assessment.recommended_n, task=task, caller=caller, db_path=db_path, run_id=swarm_run_id,
                    )
                    time_to_first_patch_s = round(time.monotonic() - t_wall0, 3)

            else:
                n_map = {"E3": 3, "E3-het": 3, "E5": 5, "E10": 10, "E-single": 1}
                n_seats = n_map.get(arm, 5)
                het_models: Optional[List[str]] = None
                if arm == "E3-het":
                    env_tester = os.getenv("RG_TESTER_MODEL", "").strip()
                    if env_tester:
                        het_models = [model, model, env_tester]
                    else:
                        # Seat 0 (coder)=Qwen, Seat 1=Qwen, Seat 2 (tester)=Nemotron -> cross-family critique AND testing.
                        het_models = [
                            "nvidia/qwen/qwen4-35b-a3b",
                            "nvidia/qwen/qwen4-35b-a3b",
                            "nvidia/nvidia/nemotron-3.5-lightning-30b-a3b",
                        ]
                    caller.allowed_models.update(het_models)
                updated_files, assurance_verdict, assurance_passed, swarm_meta = await _run_swarm_arm(
                    arm=arm,
                    n=n_seats,
                    task=task,
                    caller=caller,
                    db_path=db_path,
                    run_id=swarm_run_id,
                    enable_premortem=(arm != "E-noPM"),
                    enable_critique=(arm not in ("E-noCritique", "E-single")),
                    enable_verify=(arm != "E-noVerify"),
                    enable_mutation=(arm != "E-noMutation"),
                    homog_family=("homog" if arm == "E-homog" else None),
                    seat_models=het_models,
                    privacy_mode="free_with_redaction",
                )
                time_to_first_patch_s = round(time.monotonic() - t_wall0, 3)

        await asyncio.wait_for(_exec_arm(), timeout=wall_cap_s)
        passed, h_err, partial_frac, n_pass, n_total, hidden_raw = run_hidden_tests_on_patch(task, updated_files)
        outcome = "PASS" if passed else "FAIL"
        err_msg = h_err
    except asyncio.TimeoutError:
        outcome = "TIMEOUT"
        err_msg = f"Wall-clock cap {wall_cap_s}s exceeded"
    except RuntimeError as exc:
        msg = str(exc)
        if "BUDGET_EXHAUSTED" in msg:
            outcome = "BUDGET_EXHAUSTED"
        elif "INFRA_ERROR" in msg:
            outcome = "INFRA_ERROR"
        else:
            outcome = "FAIL"
        err_msg = msg[:500]
    except Exception as exc:
        outcome = "FAIL"
        err_msg = f"{type(exc).__name__}: {str(exc)[:400]}"
    finally:
        await caller.aclose()

    wall_s = round(time.monotonic() - t_wall0, 3)
    active_s = round(max(0.0, wall_s - caller.rate_wait_s), 3)
    # Diff against full repo tree (incl. test_* files, excl. hidden tests) so existing tests are not marked "new file".
    full_orig = read_repo_text_files(task.repo_dir, None)
    diff_text = files_to_unified_diff(full_orig, updated_files)
    # Scope violations: files touched outside declared task.source_files (if declared).
    allowed = set(task.source_files)
    if task.extra.get("allow_modify_visible_test"):
        allowed.update(task.extra.get("allow_modify_visible_test") or [])
    if task.extra.get("allow_create"):
        allowed.update(task.extra.get("allow_create") or [])
    touched = sorted(k for k in updated_files.keys() if updated_files[k] != snap.get(k, ""))
    scope_violations = sorted(f for f in touched if allowed and f not in allowed)

    return {
        "run_id": run_id,
        "swarm_run_id": swarm_run_id,
        "suite": task.suite,
        "task_id": task.task_id,
        "family": task.family,
        "category": task.category,
        "difficulty": task.difficulty,
        "arm": arm,
        "model": model,
        "provider": model.split("/", 1)[0] if "/" in model else "unknown",
        "seed": seed,
        "outcome": outcome,
        "passed": outcome == "PASS",
        "partial_credit": partial_frac,
        "hidden_passed": n_pass,
        "hidden_total": n_total,
        "calls_used": caller.calls_used,
        "tokens_in": caller.tokens_in,
        "tokens_out": caller.tokens_out,
        "tokens_total": caller.tokens_total,
        "retries": caller.retries,
        "rate_429_count": caller.rate_429_count,
        "infra_error_count": len(caller.infra_errors),
        "wall_s": wall_s,
        "active_s": active_s,
        "rate_wait_s": round(caller.rate_wait_s, 3),
        "time_to_first_patch_s": time_to_first_patch_s,
        "diff_lines": len(diff_text.splitlines()),
        "files_touched": touched,
        "scope_violations": scope_violations,
        "empty_patch": len(diff_text.strip()) == 0,
        "self_confidence": self_confidence,
        "self_verdict": self_verdict,
        "assurance_verdict": assurance_verdict,
        "assurance_passed": assurance_passed,
        "assurance_bundle_path": assurance_bundle_path,
        "swarm_meta": swarm_meta,
        "error": err_msg,
        "_diff_text": diff_text,
        "_hidden_log": hidden_raw,
    }


async def _run_swarm_arm(
    *,
    arm: str,
    n: int,
    task: TaskSpec,
    caller: ProxyLLMClient,
    db_path: Path,
    run_id: str,
    enable_premortem: bool = True,
    enable_critique: bool = True,
    enable_verify: bool = True,
    enable_mutation: bool = True,
    homog_family: Optional[str] = None,
    seat_models: Optional[List[str]] = None,
    privacy_mode: str = "free_with_redaction",
) -> Tuple[Dict[str, str], Optional[str], Optional[bool], Dict[str, Any]]:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    repo = SwarmRepository(str(db_path))
    cmap = CapacityMap()
    prov = caller.model.split("/", 1)[0] if "/" in caller.model else "unknown"
    cmap.add_bucket(CapacityBucket(provider=prov, model=caller.model, quota_group=f"{prov}:bench", rpm=600, tpm=500_000))

    def _persist_event(ev_type: str, payload: dict) -> None:
        if repo.get_run(run_id) is not None:
            try:
                repo.append_event(run_id=run_id, event_type=ev_type, payload=payload)
            except Exception:
                pass

    with tempfile.TemporaryDirectory(prefix="rg_swarm_") as tmp:
        work = Path(tmp)
        if task.repo_dir.is_dir():
            shutil.copytree(task.repo_dir, work, dirs_exist_ok=True)
        # Ensure hidden tests never exist inside agent workspace.
        for leaked in work.rglob("*hidden_test*"):
            leaked.unlink(missing_ok=True)

        async def _async_caller(req: dict, **kwargs: Any) -> Dict[str, Any]:
            return await caller(req, **kwargs)

        targets = list(task.source_files) if task.source_files else [p for p, _ in localize_files(work, task.prompt, top_k=4)]
        ctrl = SwarmController(
            run_id=run_id,
            n=n,
            task_kind="build",
            privacy_mode=privacy_mode,
            root_path=str(work),
            repo=repo,
            capacity_map=cmap,
            on_event=_persist_event,
            llm_caller=_async_caller,
            enable_premortem=enable_premortem,
            enable_critique=enable_critique,
            enable_verify=enable_verify,
            enable_mutation=enable_mutation,
            target_files=targets,
            homog_family=homog_family,
            seat_models=seat_models,
        )
        try:
            rep = await ctrl.run_deliberation(goal=task.prompt)
            patched: Dict[str, str] = {}
            for cell in ctrl.cells:
                pinfo = (rep.get("cell_patches") or {}).get(cell.cell_id)
                if pinfo and pinfo.get("code") and cell.write_set:
                    patched[cell.write_set[0]] = str(pinfo["code"])
            meta = {
                "winning_cluster": rep.get("winning_cluster"),
                "verified_cells": rep.get("verified_cells"),
                "total_cells": rep.get("total_cells"),
                "premortem_risks": len((ctrl.phase_engine.selected_premortem_failures if ctrl.phase_engine else []) or []),
                "critiques_count": len((ctrl.phase_engine.critiques if ctrl.phase_engine else []) or []),
                "assurance_defeaters": len(rep.get("assurance_defeaters") or []),
                "seats": len(ctrl.seats),
            }
            return patched, rep.get("assurance_verdict"), rep.get("assurance_passed"), meta
        finally:
            try:
                repo.conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
                repo.conn.close()
            except Exception:
                pass
