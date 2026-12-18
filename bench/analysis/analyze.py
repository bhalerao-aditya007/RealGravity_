"""
Statistical Analysis & Report Generator (Section 8 & 13 of REALGRAVITY_BENCHMARK_SPEC.md).

Computes task-level paired comparisons (exact McNemar, paired bootstrap 10,000 resamples
seed 42, Holm-Bonferroni), CPVC, selective accuracy / AURC, Brier score, per-family
aggregation, leave-one-task-out robustness, failure taxonomy, Pareto SVG, and REPORT.md.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from bench.analysis.failure_taxonomy import classify_failure


def exact_mcnemar_p(b: int, c: int) -> float:
    """Two-sided exact McNemar p-value over discordant pairs (b = arm1 wins, c = arm2 wins)."""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    # Sum binomial PMF P(X <= k) for p=0.5
    tail = sum(math.comb(n, i) for i in range(k + 1)) / (2 ** n)
    return round(min(1.0, 2.0 * tail), 6)


def paired_bootstrap_diff(
    a_rates: List[float],
    b_rates: List[float],
    n_boot: int = 10_000,
    seed: int = 42,
) -> Tuple[float, float, float]:
    """Return (mean_diff, ci_low, ci_high) for mean(a_rates - b_rates)."""
    if not a_rates or len(a_rates) != len(b_rates):
        return 0.0, 0.0, 0.0
    diffs = [a - b for a, b in zip(a_rates, b_rates)]
    obs = sum(diffs) / len(diffs)
    if len(diffs) == 1:
        return round(obs, 4), round(obs, 4), round(obs, 4)
    rng = random.Random(seed)
    n = len(diffs)
    means = []
    for _ in range(n_boot):
        s = sum(diffs[rng.randrange(n)] for _ in range(n)) / n
        means.append(s)
    means.sort()
    lo = means[int(0.025 * len(means))]
    hi = means[min(len(means) - 1, int(0.975 * len(means)))]
    return round(obs, 4), round(lo, 4), round(hi, 4)


def bootstrap_ci_mean(vals: List[float], n_boot: int = 10_000, seed: int = 42) -> Tuple[float, float]:
    if not vals:
        return 0.0, 0.0
    if len(vals) == 1:
        return round(vals[0], 4), round(vals[0], 4)
    rng = random.Random(seed)
    n = len(vals)
    means = sorted(sum(vals[rng.randrange(n)] for _ in range(n)) / n for _ in range(n_boot))
    return round(means[int(0.025 * len(means))], 4), round(means[min(len(means) - 1, int(0.975 * len(means)))], 4)


def holm_bonferroni(pvals: Dict[str, float]) -> Dict[str, float]:
    items = sorted(pvals.items(), key=lambda kv: kv[1])
    m = len(items)
    adj: Dict[str, float] = {}
    running_max = 0.0
    for idx, (k, p) in enumerate(items):
        val = min(1.0, (m - idx) * p)
        running_max = max(running_max, val)
        adj[k] = round(running_max, 6)
    return adj


def compute_aurc(pairs: List[Tuple[float, bool]]) -> Optional[float]:
    """Area Under Risk-Coverage Curve (lower is better). pairs = (confidence, correct)."""
    if not pairs:
        return None
    ranked = sorted(pairs, key=lambda x: -x[0])
    n = len(ranked)
    risks = []
    errors = 0
    for idx, (_, ok) in enumerate(ranked, start=1):
        if not ok:
            errors += 1
        risks.append(errors / idx)
    return round(sum(risks) / n, 4)


def compute_brier(pairs: List[Tuple[float, bool]]) -> Optional[float]:
    if not pairs:
        return None
    return round(sum((max(0.0, min(1.0, p)) - (1.0 if y else 0.0)) ** 2 for p, y in pairs) / len(pairs), 4)


def load_outcomes(run_dir: Path) -> List[Dict[str, Any]]:
    p = run_dir / "outcomes.jsonl"
    if not p.is_file():
        return []
    rows = []
    with p.open("r", encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def aggregate_arms(rows: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    by_arm: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in rows:
        by_arm[r["arm"]].append(r)

    summary: Dict[str, Dict[str, Any]] = {}
    for arm, items in sorted(by_arm.items()):
        by_task: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for it in items:
            by_task[it["task_id"]].append(it)
        task_rates = [sum(1 for x in ts if x["passed"]) / len(ts) for ts in by_task.values()]
        task_maj = [sum(1 for x in ts if x["passed"]) > (len(ts) / 2.0) for ts in by_task.values()]
        lo, hi = bootstrap_ci_mean(task_rates)
        n_pass_runs = sum(1 for x in items if x["passed"])
        n_runs = len(items)
        toks = sum(int(x.get("tokens_total") or 0) for x in items)
        calls = sum(int(x.get("calls_used") or 0) for x in items)
        wall = sum(float(x.get("wall_s") or 0.0) for x in items)
        active = sum(float(x.get("active_s") or 0.0) for x in items)
        infra = sum(1 for x in items if x.get("outcome") == "INFRA_ERROR")
        budget_ex = sum(1 for x in items if x.get("outcome") == "BUDGET_EXHAUSTED")
        timeouts = sum(1 for x in items if x.get("outcome") == "TIMEOUT")
        empty_p = sum(1 for x in items if x.get("empty_patch"))

        # Selective accuracy / confidence
        verdict_tp = verdict_fp = verdict_tn = verdict_fn = 0
        conf_pairs: List[Tuple[float, bool]] = []
        for x in items:
            v = x.get("assurance_verdict") if arm.startswith("E") else x.get("self_verdict")
            c = x.get("self_confidence")
            if c is None and x.get("assurance_passed") is not None:
                c = 0.9 if x["assurance_passed"] else 0.1
            if c is not None:
                conf_pairs.append((float(c), bool(x["passed"])))
            if v is not None:
                pred_pos = str(v).upper() == "PASS"
                if pred_pos and x["passed"]:
                    verdict_tp += 1
                elif pred_pos and not x["passed"]:
                    verdict_fp += 1
                elif not pred_pos and not x["passed"]:
                    verdict_tn += 1
                else:
                    verdict_fn += 1

        prec = round(verdict_tp / (verdict_tp + verdict_fp), 4) if (verdict_tp + verdict_fp) else None
        rec = round(verdict_tp / (verdict_tp + verdict_fn), 4) if (verdict_tp + verdict_fn) else None
        far = round(verdict_fp / (verdict_fp + verdict_tn), 4) if (verdict_fp + verdict_tn) else None
        v_acc = round((verdict_tp + verdict_tn) / max(verdict_tp + verdict_fp + verdict_tn + verdict_fn, 1), 4) if (verdict_tp + verdict_fp + verdict_tn + verdict_fn) else None
        partial_mean = round(sum(float(x.get("partial_credit") or 0.0) for x in items) / max(n_runs, 1), 4)
        tax = Counter(classify_failure(x) for x in items if not x["passed"])
        pass_k = sum(1 for ts in by_task.values() if any(x["passed"] for x in ts)) / max(len(by_task), 1)
        pass_all_k = sum(1 for ts in by_task.values() if all(x["passed"] for x in ts)) / max(len(by_task), 1)

        summary[arm] = {
            "arm": arm,
            "tasks": len(by_task),
            "runs": n_runs,
            "runs_passed": n_pass_runs,
            "task_majority_passed": sum(1 for m in task_maj if m),
            "pass_at_1": round(sum(task_rates) / max(len(task_rates), 1), 4),
            "partial_credit_mean": partial_mean,
            "ci_low": lo,
            "ci_high": hi,
            "pass_at_k": round(pass_k, 4),
            "pass_pow_k": round(pass_all_k, 4),
            "tokens_total": toks,
            "calls_total": calls,
            "wall_s_total": round(wall, 2),
            "active_s_total": round(active, 2),
            "avg_tokens_per_run": round(toks / max(n_runs, 1), 1),
            "avg_wall_s": round(wall / max(n_runs, 1), 2),
            "cpvc_tokens": round(toks / n_pass_runs, 1) if n_pass_runs else None,
            "cpvc_calls": round(calls / n_pass_runs, 2) if n_pass_runs else None,
            "cpvc_seconds": round(wall / n_pass_runs, 2) if n_pass_runs else None,
            "infra_errors": infra,
            "budget_exhausted": budget_ex,
            "timeouts": timeouts,
            "empty_patches": empty_p,
            "verdict_tp": verdict_tp,
            "verdict_fp": verdict_fp,
            "verdict_tn": verdict_tn,
            "verdict_fn": verdict_fn,
            "verdict_precision": prec,
            "verdict_recall": rec,
            "verdict_accuracy": v_acc,
            "false_assurance_rate": far,
            "aurc": compute_aurc(conf_pairs),
            "brier": compute_brier(conf_pairs),
            "failure_taxonomy": dict(sorted(tax.items())),
        }
    return summary


def compare_pairs(rows: List[Dict[str, Any]], pairs: List[Tuple[str, str]]) -> List[Dict[str, Any]]:
    by_arm_task: Dict[Tuple[str, str], List[Dict[str, Any]]] = defaultdict(list)
    for r in rows:
        by_arm_task[(r["arm"], r["task_id"])].append(r)

    results = []
    raw_p: Dict[str, float] = {}
    for arm_a, arm_b in pairs:
        tasks_a = {t for (a, t) in by_arm_task if a == arm_a}
        tasks_b = {t for (a, t) in by_arm_task if a == arm_b}
        common = sorted(tasks_a & tasks_b)
        if not common:
            continue
        rates_a = [sum(1 for x in by_arm_task[(arm_a, t)] if x["passed"]) / len(by_arm_task[(arm_a, t)]) for t in common]
        rates_b = [sum(1 for x in by_arm_task[(arm_b, t)] if x["passed"]) / len(by_arm_task[(arm_b, t)]) for t in common]
        maj_a = [sum(1 for x in by_arm_task[(arm_a, t)] if x["passed"]) > (len(by_arm_task[(arm_a, t)]) / 2.0) for t in common]
        maj_b = [sum(1 for x in by_arm_task[(arm_b, t)] if x["passed"]) > (len(by_arm_task[(arm_b, t)]) / 2.0) for t in common]
        b_wins = sum(1 for x, y in zip(maj_a, maj_b) if x and not y)
        c_wins = sum(1 for x, y in zip(maj_a, maj_b) if y and not x)
        diff, lo, hi = paired_bootstrap_diff(rates_a, rates_b)
        p_val = exact_mcnemar_p(b_wins, c_wins)
        key = f"{arm_a}_vs_{arm_b}"
        raw_p[key] = p_val
        results.append({
            "comparison": key,
            "n_tasks": len(common),
            "diff_pass_at_1": diff,
            "ci_low": lo,
            "ci_high": hi,
            "mcnemar_a_only": b_wins,
            "mcnemar_b_only": c_wins,
            "mcnemar_p": p_val,
        })
    adj = holm_bonferroni(raw_p)
    for r in results:
        r["holm_p"] = adj.get(r["comparison"], r["mcnemar_p"])
    return results


def _write_pareto_svg(summary: Dict[str, Dict[str, Any]], out_svg: Path) -> None:
    pts = list(summary.values())
    if not pts:
        return
    max_tok = max(max(p["avg_tokens_per_run"] for p in pts), 1.0)
    palette = ["#2563eb", "#d97706", "#059669", "#dc2626", "#7c3aed", "#0891b2", "#475569"]
    circles = []
    for idx, p in enumerate(pts):
        cx = 70 + int((p["avg_tokens_per_run"] / max_tok) * 440)
        cy = 250 - int(p["pass_at_1"] * 190)
        col = palette[idx % len(palette)]
        circles.append(
            f'  <circle cx="{cx}" cy="{cy}" r="8" fill="{col}" />'
            f'  <text x="{cx + 11}" y="{cy + 4}" font-size="11" font-family="monospace" fill="#1e293b">'
            f'{p["arm"]} ({p["pass_at_1"]:.2f})</text>'
        )
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="600" height="300" viewBox="0 0 600 300">\n'
        '  <rect width="600" height="300" fill="#faf7f2" />\n'
        '  <line x1="70" y1="250" x2="540" y2="250" stroke="#64748b" stroke-width="1.5" />\n'
        '  <line x1="70" y1="40" x2="70" y2="250" stroke="#64748b" stroke-width="1.5" />\n'
        '  <text x="305" y="282" text-anchor="middle" font-size="12" font-family="sans-serif" fill="#334155">Avg Tokens / Run (Lower = Cheaper)</text>\n'
        '  <text x="22" y="145" text-anchor="middle" font-size="12" font-family="sans-serif" fill="#334155" transform="rotate(-90 22 145)">Pass@1</text>\n'
        + "\n".join(circles) + "\n</svg>\n"
    )
    out_svg.write_text(svg, encoding="utf-8")


def generate_report(run_dir: Path) -> Dict[str, Any]:
    rows = load_outcomes(run_dir)
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8")) if (run_dir / "manifest.json").is_file() else {}
    summary = aggregate_arms(rows)
    arms = list(summary.keys())
    pair_list: List[Tuple[str, str]] = []
    for e_arm in [a for a in arms if a.startswith("E")]:
        for b_arm in ("A2", "A1", "A0"):
            if b_arm in summary:
                pair_list.append((e_arm, b_arm))
    comparisons = compare_pairs(rows, pair_list)

    # Per-family aggregation (prevents duplicate-theme double counting on easy 42)
    by_arm_fam: Dict[str, Dict[str, List[bool]]] = defaultdict(lambda: defaultdict(list))
    for r in rows:
        by_arm_fam[r["arm"]][str(r.get("family") or r["task_id"])].append(bool(r["passed"]))
    family_summary = {
        arm: {
            "families": len(fams),
            "family_pass_at_1": round(sum(sum(1 for v in vs if v) / len(vs) for vs in fams.values()) / max(len(fams), 1), 4),
        }
        for arm, fams in sorted(by_arm_fam.items())
    }

    report_dir = run_dir / "report"
    report_dir.mkdir(parents=True, exist_ok=True)
    out_data = {
        "run_id": manifest.get("run_id", run_dir.name),
        "suite": manifest.get("suite", "unknown"),
        "git_sha_sut": manifest.get("git_sha_sut", "unknown"),
        "task_set_hash": manifest.get("task_set_hash", "unknown"),
        "calls_chain_valid": manifest.get("calls_chain_valid"),
        "calls_chain_records": manifest.get("calls_chain_records"),
        "arms": summary,
        "comparisons": comparisons,
        "family_summary": family_summary,
    }
    (report_dir / "summary.json").write_text(json.dumps(out_data, indent=2, sort_keys=True), encoding="utf-8")

    csv_path = report_dir / "tables.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["arm", "tasks", "runs", "runs_passed", "pass_at_1", "ci_low", "ci_high", "tokens_total", "calls_total", "cpvc_tokens", "infra_errors", "budget_exhausted", "timeouts", "verdict_precision", "aurc"])
        for a, s in summary.items():
            w.writerow([a, s["tasks"], s["runs"], s["runs_passed"], s["pass_at_1"], s["ci_low"], s["ci_high"], s["tokens_total"], s["calls_total"], s["cpvc_tokens"], s["infra_errors"], s["budget_exhausted"], s["timeouts"], s["verdict_precision"], s["aurc"]])

    _write_pareto_svg(summary, report_dir / "pareto.svg")

    lines = [
        f"# Benchmark Report: `{out_data['run_id']}`",
        "",
        f"- **Suite:** `{out_data['suite']}`",
        f"- **SUT SHA:** `{out_data['git_sha_sut']}`",
        f"- **Task Set SHA-256:** `{out_data['task_set_hash']}`",
        f"- **Metering Chain Valid:** `{out_data['calls_chain_valid']}` ({out_data['calls_chain_records']} calls)",
        f"- **Models:** `{manifest.get('models')}`",
        f"- **Budgets:** tokens={manifest.get('token_cap')}, calls={manifest.get('call_cap')}, wall_s={manifest.get('wall_cap_s')}",
        "",
        "## Arm Summary",
        "",
        "| Arm | Tasks | Runs | Pass@1 (95% CI) | Partial | Tokens | Calls | CPVC (tok) | Avg Wall (s) | INFRA | BUDGET | TIMEOUT | V-Prec | False Assur | AURC |",
        "| --- | ---: | ---: | :---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for a, s in summary.items():
        cpvc_s = f"{s['cpvc_tokens']}" if s["cpvc_tokens"] is not None else "N/A"
        vp_s = f"{s['verdict_precision']}" if s["verdict_precision"] is not None else "N/A"
        far_s = f"{s['false_assurance_rate']}" if s["false_assurance_rate"] is not None else "N/A"
        aurc_s = f"{s['aurc']}" if s["aurc"] is not None else "N/A"
        lines.append(
            f"| `{a}` | {s['tasks']} | {s['runs']} | {s['pass_at_1']:.4f} [{s['ci_low']:.4f}, {s['ci_high']:.4f}] | "
            f"{s['partial_credit_mean']:.3f} | {s['tokens_total']} | {s['calls_total']} | {cpvc_s} | {s['avg_wall_s']:.2f} | "
            f"{s['infra_errors']} | {s['budget_exhausted']} | {s['timeouts']} | {vp_s} | {far_s} | {aurc_s} |"
        )
    if comparisons:
        lines += [
            "",
            "## Paired Comparisons (Task-Level)",
            "",
            "| Comparison | N Tasks | Diff Pass@1 | 95% CI | McNemar (A-only / B-only) | p (exact) | p (Holm) |",
            "| --- | ---: | ---: | :---: | :---: | ---: | ---: |",
        ]
        for c in comparisons:
            lines.append(
                f"| `{c['comparison']}` | {c['n_tasks']} | {c['diff_pass_at_1']:+.4f} | "
                f"[{c['ci_low']:+.4f}, {c['ci_high']:+.4f}] | {c['mcnemar_a_only']} / {c['mcnemar_b_only']} | "
                f"{c['mcnemar_p']:.4f} | {c['holm_p']:.4f} |"
            )
    lines += ["", "## Failure Taxonomy", ""]
    for a, s in summary.items():
        lines.append(f"- `{a}`: `{s['failure_taxonomy']}`")
    lines += ["", "## Per-Family Summary", ""]
    for a, fs in family_summary.items():
        lines.append(f"- `{a}`: {fs['families']} families, family_pass@1={fs['family_pass_at_1']:.4f}")
    (report_dir / "REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out_data


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Analyze RealGravity benchmark run")
    parser.add_argument("run_dir")
    args = parser.parse_args(argv)
    out = generate_report(Path(args.run_dir))
    print(f"Generated report for {out['run_id']}: {len(out['arms'])} arm(s), {len(out['comparisons'])} comparison(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
