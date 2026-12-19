"""
Unified Evidence Benchmark Runner for RealGravity (R1 / R2).

Launches (or connects to) bench/tools/meter_proxy.py, runs randomized interleaved
(task x arm x model x seed) evaluations, persists swarm SQLite DB + patches +
hidden-test logs + outcomes.jsonl + manifest.json + Ed25519 signature.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import platform
import random
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

REPO_ROOT = Path(__file__).resolve().parents[1]
BRIDGE_DIR = REPO_ROOT / "bridge"
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(BRIDGE_DIR) not in sys.path:
    sys.path.insert(0, str(BRIDGE_DIR))

from bench.adapters.arms import BUDGET_CLASSES, load_task, run_arm_on_task
from bench.tools.hash_chain import (
    compute_task_set_hash,
    scan_dir_for_secrets,
    sha256_file,
    sha256_text,
    verify_hash_chain,
    write_files_manifest_and_signature,
)
from deskmates_bridge.settings import Settings


def _git_cmd(*args: str) -> str:
    try:
        proc = subprocess.run(["git", *args], cwd=REPO_ROOT, capture_output=True, text=True, timeout=10, check=False)
        return proc.stdout.strip() if proc.returncode == 0 else "unknown"
    except Exception:
        return "unknown"


def _discover_suite_tasks(tasks_root: Path, suite: str, limit: Optional[int] = None) -> List[Path]:
    prefixes = {
        "easy": ("task-",),
        "hard": ("hard-",),
        "decision": ("dec-",),
        "safety": ("safe-",),
        "smoke": ("task-01", "task-02", "task-03"),
    }
    prefs = prefixes.get(suite, (suite,))
    found = [
        d for d in sorted(tasks_root.iterdir())
        if d.is_dir() and any(d.name.startswith(p) for p in prefs) and (d / "prompt.txt").is_file()
    ]
    return found[:limit] if limit else found


async def _run_model_probe(proxy_url: str, models: List[str], run_id: str, out_path: Path) -> Dict[str, Any]:
    """Fixed 3-prompt probe to detect silent upstream model drift."""
    probes = [
        "Reply with the exact integer: 17 * 23 =",
        "What is the time complexity of binary search on a sorted array? One phrase.",
        "Return JSON only: {\"ok\": true}",
    ]
    results: Dict[str, Any] = {"ts_utc": datetime.now(timezone.utc).isoformat(), "models": {}}
    async with httpx.AsyncClient(timeout=35.0) as client:
        for model in models:
            answers = []
            for idx, prompt in enumerate(probes):
                try:
                    r = await client.post(
                        f"{proxy_url.rstrip('/')}/v1/chat/completions",
                        headers={"X-RG-Run-Id": run_id, "X-RG-Arm": "probe", "X-RG-Task-Id": f"probe_{idx}", "X-RG-Seed": "0"},
                        json={"model": model, "messages": [{"role": "user", "content": prompt}], "max_tokens": 64, "temperature": 0.0},
                    )
                    txt = ""
                    if r.status_code == 200:
                        data = r.json()
                        txt = str(((data.get("choices") or [{}])[0].get("message") or {}).get("content") or "")
                        fp = data.get("system_fingerprint")
                    else:
                        fp = None
                    answers.append({"status": r.status_code, "sha256": sha256_text(txt), "fp": fp, "preview": txt[:80]})
                except Exception as exc:
                    answers.append({"status": -1, "error": str(exc)[:120]})
            results["models"][model] = answers
    out_path.write_text(json.dumps(results, indent=2), encoding="utf-8")
    return results


def _write_env_snapshot(run_dir: Path) -> Dict[str, str]:
    env_dir = run_dir / "env"
    env_dir.mkdir(parents=True, exist_ok=True)
    pip_out = subprocess.run([sys.executable, "-m", "pip", "freeze"], capture_output=True, text=True, check=False).stdout
    (env_dir / "pip_freeze.txt").write_text(pip_out, encoding="utf-8")
    info = {
        "python": platform.python_version(),
        "os": platform.platform(),
        "machine": platform.machine(),
        "processor": platform.processor(),
        "cpu_count": str(os.cpu_count() or 0),
        "git_sha": _git_cmd("rev-parse", "HEAD"),
        "git_branch": _git_cmd("rev-parse", "--abbrev-ref", "HEAD"),
    }
    (env_dir / "host.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
    return {"pip_freeze_sha256": sha256_text(pip_out), **info}


def _check_hidden_canary_leakage(tasks: List[Any], run_dir: Path) -> List[Dict[str, str]]:
    """Scan raw proxy request bodies for unique canary tokens from hidden_tests.py."""
    import gzip

    canaries: Dict[str, str] = {}
    for t in tasks:
        if t.hidden_tests_path and t.hidden_tests_path.is_file():
            txt = t.hidden_tests_path.read_text(encoding="utf-8", errors="ignore")
            for tok in txt.split():
                if tok.startswith("RG_CANARY_") and len(tok) >= 16:
                    canaries[t.task_id] = tok.strip("\"' ,.;)")
    if not canaries:
        return []
    leaks: List[Dict[str, str]] = []
    raw_dir = run_dir / "raw"
    if not raw_dir.is_dir():
        return leaks
    for gz in sorted(raw_dir.glob("*.json.gz")):
        blob = gzip.decompress(gz.read_bytes()).decode("utf-8", errors="ignore")
        for tid, tok in canaries.items():
            if tok in blob:
                leaks.append({"file": gz.name, "task_id": tid})
    return leaks


async def run_suite(args: argparse.Namespace) -> int:
    Settings.from_env()
    tasks_root = REPO_ROOT / args.tasks_root
    run_id = args.run_id or f"{args.suite}_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"
    run_dir = REPO_ROOT / "bench" / "results" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    for sub in ("patches", "hidden_test_logs", "swarm_db", "assurance", "env", "report"):
        (run_dir / sub).mkdir(parents=True, exist_ok=True)

    task_dirs = _discover_suite_tasks(tasks_root, args.suite, limit=args.limit)
    if args.tasks:
        wanted = set(args.tasks)
        task_dirs = [d for d in task_dirs if d.name in wanted]
    tasks = [load_task(d) for d in task_dirs]
    if not tasks:
        print(f"[bench] No tasks found for suite={args.suite} under {tasks_root}", flush=True)
        return 1

    budget = dict(BUDGET_CLASSES[args.budget_class])
    token_cap = int(args.token_cap) if args.token_cap else int(budget["tokens"] * args.budget_mult)
    call_cap = int(args.call_cap) if args.call_cap else int(budget["calls"] * args.budget_mult)
    wall_cap_s = float(args.wall_cap) if args.wall_cap else float(budget["wall_s"] * args.budget_mult)

    proxy_proc: Optional[subprocess.Popen[str]] = None
    proxy_url = args.proxy_url
    if not proxy_url:
        port = args.proxy_port
        cmd = [
            sys.executable,
            str(REPO_ROOT / "bench" / "tools" / "meter_proxy.py"),
            "--host", "127.0.0.1",
            "--port", str(port),
            "--run-dir", str(run_dir),
            "--enable-rpm-limiter",
        ]
        if not args.no_cache:
            cmd += ["--cache-dir", str(REPO_ROOT / args.cache_dir)]
        if args.replay_dir:
            cmd += ["--replay-dir", str(args.replay_dir)]
        proxy_proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        proxy_url = f"http://127.0.0.1:{port}"
        for _ in range(40):
            try:
                r = httpx.get(f"{proxy_url}/health", timeout=2.0)
                if r.status_code == 200:
                    break
            except Exception:
                await asyncio.sleep(0.25)
        else:
            proxy_proc.terminate()
            raise RuntimeError("Metering proxy failed to become healthy")

    outcomes_path = run_dir / "outcomes.jsonl"
    completed_keys = set()
    if args.resume and outcomes_path.is_file():
        with outcomes_path.open("r", encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    rec = json.loads(line)
                    completed_keys.add((rec["task_id"], rec["arm"], rec["model"], int(rec["seed"])))

    ts_start_utc = datetime.now(timezone.utc).isoformat()
    env_info = _write_env_snapshot(run_dir)
    prereg_path = REPO_ROOT / "bench" / "PREREGISTRATION.md"
    if prereg_path.is_file():
        (run_dir / "PREREGISTRATION.sha256").write_text(sha256_file(prereg_path) + "\n", encoding="utf-8")

    try:
        # Preflight single-call health check: abort immediately instead of logging 100+ HTTP 429s.
        if not args.replay_dir and not args.skip_preflight:
            async with httpx.AsyncClient(timeout=20.0) as pc:
                for model in args.models:
                    pr = await pc.post(
                        f"{proxy_url.rstrip('/')}/v1/chat/completions",
                        headers={"X-RG-Run-Id": run_id, "X-RG-Arm": "preflight", "X-RG-Task-Id": "preflight", "X-RG-Seed": "0"},
                        json={"model": model, "messages": [{"role": "user", "content": "Reply OK"}], "max_tokens": 8, "temperature": 0.0},
                    )
                    if pr.status_code in (401, 403, 429, 503):
                        print(f"[PREFLIGHT ABORT] {model} returned HTTP {pr.status_code}: {pr.text[:160]}", flush=True)
                        return 4

        if not args.skip_probe and not args.replay_dir:
            print(f"[bench] running start models_probe for {args.models}", flush=True)
            await _run_model_probe(proxy_url, args.models, run_id, run_dir / "models_probe.start.json")

        # Interleaved randomized schedule per seed (Section 4.5).
        rng = random.Random(args.base_seed)
        schedule = []
        for s_idx in range(args.k):
            seed_val = args.base_seed + s_idx
            task_order = list(tasks)
            rng.shuffle(task_order)
            for t in task_order:
                for model in args.models:
                    arm_order = list(args.arms)
                    rng.shuffle(arm_order)
                    for arm in arm_order:
                        key = (t.task_id, arm, model, seed_val)
                        if key not in completed_keys:
                            schedule.append((t, arm, model, seed_val))

        print(f"[bench] run_id={run_id} suite={args.suite} total_jobs={len(schedule)} token_cap={token_cap} call_cap={call_cap}", flush=True)
        db_path = run_dir / "swarm_db" / "realgravity.db"
        consec_infra = 0
        aborted_reason: Optional[str] = None

        for idx, (task, arm, model, seed_val) in enumerate(schedule, start=1):
            print(f"[bench {idx}/{len(schedule)}] task={task.task_id} arm={arm} model={model} seed={seed_val}", flush=True)
            rec = await run_arm_on_task(
                arm=arm,
                task=task,
                proxy_url=proxy_url,
                run_id=run_id,
                model=model,
                seed=seed_val,
                token_cap=token_cap,
                call_cap=call_cap,
                wall_cap_s=wall_cap_s,
                db_path=db_path,
                temperature=args.temperature,
                disable_thinking=args.disable_thinking,
            )
            diff_text = rec.pop("_diff_text", "")
            hidden_log = rec.pop("_hidden_log", "")

            safe_model = model.replace("/", "__").replace(":", "_")
            patch_path = run_dir / "patches" / task.task_id / arm / safe_model / f"{seed_val}.diff"
            patch_path.parent.mkdir(parents=True, exist_ok=True)
            patch_path.write_text(diff_text.replace("\r\n", "\n"), encoding="utf-8", newline="\n")

            log_path = run_dir / "hidden_test_logs" / task.task_id / arm / safe_model / f"{seed_val}.txt"
            log_path.parent.mkdir(parents=True, exist_ok=True)
            log_path.write_text(hidden_log, encoding="utf-8")

            rec["patch_sha256"] = sha256_text(diff_text)
            rec["hidden_test_result_sha256"] = sha256_text(hidden_log)
            rec["patch_path"] = patch_path.relative_to(run_dir).as_posix()
            rec["hidden_log_path"] = log_path.relative_to(run_dir).as_posix()

            with outcomes_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")

            print(
                f"  -> {rec['outcome']} pass={rec['passed']} ({rec['hidden_passed']}/{rec['hidden_total']}) "
                f"tokens={rec['tokens_total']} calls={rec['calls_used']} 429s={rec.get('rate_429_count', 0)} wall={rec['wall_s']}s"
                + (f" err={str(rec['error'])[:100]}" if rec.get("error") else ""),
                flush=True,
            )
            if rec["outcome"] == "INFRA_ERROR":
                consec_infra += 1
                if consec_infra >= args.max_consec_infra:
                    aborted_reason = f"Fail-fast abort after {consec_infra} consecutive INFRA_ERROR outcomes"
                    print(f"[FAIL-FAST ABORT] {aborted_reason}", flush=True)
                    break
            else:
                consec_infra = 0

        if not args.skip_probe and not args.replay_dir:
            await _run_model_probe(proxy_url, args.models, run_id, run_dir / "models_probe.end.json")

        chain_ok, chain_n, chain_err = verify_hash_chain(run_dir / "calls.jsonl")
        canary_leaks = _check_hidden_canary_leakage(tasks, run_dir)
        secret_hits = scan_dir_for_secrets(run_dir)
        manifest = {
            "run_id": run_id,
            "suite": args.suite,
            "ts_start_utc": ts_start_utc,
            "ts_end_utc": datetime.now(timezone.utc).isoformat(),
            "git_sha_sut": _git_cmd("rev-parse", "HEAD"),
            "git_tag_sut": _git_cmd("describe", "--tags", "--always"),
            "task_set_hash": compute_task_set_hash(tasks_root, [t.task_id for t in tasks]),
            "task_ids": [t.task_id for t in tasks],
            "arms": args.arms,
            "models": args.models,
            "budget_class": args.budget_class,
            "budget_mult": args.budget_mult,
            "token_cap": token_cap,
            "call_cap": call_cap,
            "wall_cap_s": wall_cap_s,
            "k": args.k,
            "base_seed": args.base_seed,
            "temperature": args.temperature,
            "replay_mode": bool(args.replay_dir),
            "cache_enabled": not args.no_cache,
            "rpm_limiter_enabled": True,
            "aborted_reason": aborted_reason,
            "command": " ".join(sys.argv),
            "env": env_info,
            "calls_chain_valid": chain_ok,
            "calls_chain_records": chain_n,
            "calls_chain_error": chain_err,
            "hidden_canary_leaks": canary_leaks,
            "secret_pattern_hits": secret_hits,
        }
        (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        if secret_hits:
            print(f"[SECURITY FAIL] Secret patterns detected in {run_dir}: {secret_hits}", flush=True)
            return 2
        if canary_leaks:
            print(f"[LEAKAGE FAIL] Hidden canary leaks detected: {canary_leaks}", flush=True)
            return 3
        # Generate report BEFORE signing so report/* is covered by FILES.sha256 + Ed25519 SIGNATURE.json.
        from bench.analysis.analyze import generate_report
        generate_report(run_dir)
        sig = write_files_manifest_and_signature(run_dir, key_dir=REPO_ROOT / "bench" / ".keys")
        print(f"[bench] complete run_id={run_id} chain_ok={chain_ok} ({chain_n} calls) signed={sig['file_count']} files", flush=True)
        return 0
    finally:
        if proxy_proc is not None:
            proxy_proc.terminate()
            try:
                proxy_proc.wait(timeout=5)
            except Exception:
                proxy_proc.kill()


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="RealGravity Research Benchmark Runner")
    parser.add_argument("--suite", required=True, choices=["easy", "hard", "decision", "safety", "smoke"])
    parser.add_argument("--tasks-root", default="backend/evals/tasks")
    parser.add_argument("--tasks", nargs="*", default=None)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--arms", nargs="+", default=["A0", "E3"])
    parser.add_argument("--models", nargs="+", default=["nvidia/minimaxai/minimax-m3.1-flash"])
    parser.add_argument("--budget-class", default="B-small", choices=list(BUDGET_CLASSES.keys()))
    parser.add_argument("--budget-mult", type=float, default=1.0)
    parser.add_argument("--token-cap", type=int, default=0)
    parser.add_argument("--call-cap", type=int, default=0)
    parser.add_argument("--wall-cap", type=float, default=0.0)
    parser.add_argument("--k", type=int, default=1)
    parser.add_argument("--base-seed", type=int, default=42)
    parser.add_argument("--temperature", type=float, default=0.2)
    parser.add_argument("--run-id", default="")
    parser.add_argument("--proxy-url", default="")
    parser.add_argument("--proxy-port", type=int, default=8099)
    parser.add_argument("--replay-dir", default="")
    parser.add_argument("--cache-dir", default="bench/cache")
    parser.add_argument("--no-cache", action="store_true")
    parser.add_argument("--skip-preflight", action="store_true")
    parser.add_argument("--max-consec-infra", type=int, default=3)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--skip-probe", action="store_true")
    parser.add_argument("--disable-thinking", action="store_true")
    args = parser.parse_args(argv)
    return asyncio.run(run_suite(args))


if __name__ == "__main__":
    raise SystemExit(main())
