"""
Publication-Grade Research Table Generator (bench/RESEARCH_TABLES.md).

Implements:
- Exact Clopper-Pearson 95% CIs for per-arm pass rates (Bowyer et al. 2025)
- INFRA-excluded sensitivity pass rate alongside primary all-task pass rate
- Paired per-task comparison + exact sign-flip permutation p-value
- Balanced Accuracy alongside FAR, Precision, Recall, AURC, Brier
- Dedicated secondary metric table: Failed Hidden Tests (post-hoc exploratory)
- Per-task wall-clock time in Table 4
- Separate Appendix A for invalid / superseded / 100%-INFRA runs
- Embedded Sycophancy audit + Sharma et al. framing probe + Live HTTP 20-client NFR
"""
from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List

REPO_ROOT = Path(__file__).resolve().parents[2]
RESULTS_ROOT = REPO_ROOT / "bench" / "results"
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from bench.analysis.analyze import aggregate_arms, compare_pairs, load_outcomes
from bench.analysis.stats_v2 import (
    balanced_accuracy,
    clopper_pearson_ci,
    exact_sign_test_p,
    paired_sign_flip_p,
)

APPENDIX_RUNS = {"hard_calib_nvidia_qwen4", "smoke_groq_qwen", "hard_v4_nvidia"}


def _load_json(p: Path) -> Dict[str, Any]:
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}


def _fmt(val: Any, fmt: str = ".4f") -> str:
    if val is None:
        return "N/A"
    if isinstance(val, float):
        return format(val, fmt)
    return str(val)


def _format_summary_row(rid: str, suite: str, model_s: str, sut_short: str, a: str, s: Dict[str, Any]) -> str:
    k_pass = int(s["runs_passed"])
    n_tot = int(s["runs"])
    n_non_infra = max(0, n_tot - int(s["infra_errors"]))
    cp_lo, cp_hi = clopper_pearson_ci(k_pass, n_tot)
    excl_s = f"{k_pass}/{n_non_infra}" if int(s["infra_errors"]) > 0 else f"{k_pass}/{n_tot}"
    return (
        f"| `{rid}` | `{suite}` | `{model_s}` | `{sut_short}` | `{a}` | {k_pass}/{n_tot} ({excl_s} excl. INFRA) | "
        f"**{s['pass_at_1']:.4f}** [{cp_lo:.4f}, {cp_hi:.4f}] | {s['partial_credit_mean']:.3f} | "
        f"{s['tokens_total']} | {s['calls_total']} | {_fmt(s['cpvc_tokens'], '.1f')} | {s['avg_wall_s']:.2f} | "
        f"{s['infra_errors']}/{s['budget_exhausted']}/{s['timeouts']} |"
    )


def build_research_tables(verify_results: Dict[str, Dict[str, Any]] | None = None) -> Path:
    verify_results = verify_results or _load_json(RESULTS_ROOT / "verify_summary.json")
    run_dirs = [
        d for d in sorted(RESULTS_ROOT.iterdir())
        if d.is_dir() and d.name != "nfr" and (d / "manifest.json").is_file() and (d / "outcomes.jsonl").is_file()
    ]
    nfr = _load_json(RESULTS_ROOT / "nfr" / "perf_latest.json")
    http_nfr = _load_json(RESULTS_ROOT / "nfr" / "http_nfr_latest.json")
    syc = _load_json(RESULTS_ROOT / "sycophancy_report.json")

    main_runs = []
    appendix_runs = []
    for rd in run_dirs:
        m = _load_json(rd / "manifest.json")
        rows = load_outcomes(rd)
        summ = aggregate_arms(rows)
        entry = (rd.name, m, summ, rows)
        if rd.name in APPENDIX_RUNS:
            appendix_runs.append(entry)
        else:
            main_runs.append(entry)

    lines: List[str] = [
        "# RealGravity — Publication-Grade Research Tables (R1 / R2 / NFR)",
        "",
        "> Computed deterministically by `bench/analysis/research_tables.py` from tamper-evident raw logs.",
        "> Per-arm CIs are **exact two-sided Clopper-Pearson 95% intervals** (no misleading `[1.0,1.0]` / `[0.0,0.0]` bootstrap collapse).",
        "> Invalid / superseded / 100%-INFRA runs are preserved unaltered in **Appendix A**.",
        "",
        "---",
        "",
        "## Table 1. Main Live Benchmark Summary (Valid Non-Truncated SUT Runs)",
        "",
        "| Run ID | Suite | Model | SUT | Arm | Pass (excl. INFRA) | Pass@1 [95% CP CI] | Mean Partial | Tokens | Calls | CPVC (tok) | Avg Wall (s) | INFRA/BUD/TO |",
        "| --- | --- | --- | --- | --- | :---: | :---: | ---: | ---: | ---: | ---: | ---: | :---: |",
    ]

    pooled_rows: List[Dict[str, Any]] = []
    for rname, m, summ, rows in main_runs:
        sut_short = str(m.get("git_sha_sut", ""))[:7]
        model_s = ",".join(m.get("models") or [])
        pooled_rows.extend(rows)
        for a, s in summ.items():
            lines.append(_format_summary_row(rname, str(m.get("suite")), model_s, sut_short, a, s))

    # Table 2: Post-hoc secondary metric — failed hidden tests on decision_v4_nvidia (and any v5 decision run)
    lines += [
        "",
        "## Table 2. Exploratory Secondary Metric — Failed Hidden Tests (Decision Suite)",
        "",
        "> **Pre-registration note:** Primary metric remains exact task-level `pass@1`. Failed hidden test count",
        "> is reported explicitly as a **post-hoc secondary metric** alongside token cost (Kapoor et al. 2024).",
        "",
        "| Run ID | Arm | Hidden Tests Passed | Hidden Tests Failed | Total | Tokens | Sign vs `A2` (W/L/T) | Exact Sign p | Sign-Flip Perm p (partial) |",
        "| --- | --- | ---: | ---: | ---: | ---: | :---: | ---: | ---: |",
    ]
    for rname, m, _summ, rows in main_runs:
        if m.get("suite") != "decision":
            continue
        by_arm_t: Dict[str, Dict[str, Dict[str, Any]]] = defaultdict(dict)
        task_true_total: Dict[str, int] = defaultdict(int)
        for r in rows:
            by_arm_t[r["arm"]][r["task_id"]] = r
            ht_val = int(r.get("hidden_total") or 0)
            if ht_val > task_true_total[r["task_id"]]:
                task_true_total[r["task_id"]] = ht_val
        for a in sorted(by_arm_t.keys()):
            items = list(by_arm_t[a].values())
            hp = sum(int(x.get("hidden_passed") or 0) for x in items)
            # Infer true hidden_total from sibling arms so TIMEOUT (0/0) counts honestly as 0/N.
            ht = sum(int(x.get("hidden_total") or 0) or task_true_total.get(x["task_id"], 0) for x in items)
            hf = max(0, ht - hp)
            toks = sum(int(x.get("tokens_total") or 0) for x in items)
            wlt = "—"
            sp = "—"
            pfp = "—"
            if a != "A2" and "A2" in by_arm_t:
                common = sorted(set(by_arm_t[a]) & set(by_arm_t["A2"]))
                diffs = [float(by_arm_t[a][t].get("partial_credit") or 0.0) - float(by_arm_t["A2"][t].get("partial_credit") or 0.0) for t in common]
                wins = sum(1 for d in diffs if d > 1e-9)
                losses = sum(1 for d in diffs if d < -1e-9)
                ties = len(diffs) - wins - losses
                wlt = f"{wins}/{losses}/{ties}"
                sp = f"{exact_sign_test_p(wins, losses):.4f}"
                pfp = f"{paired_sign_flip_p(diffs):.4f}"
            lines.append(f"| `{rname}` | `{a}` | {hp} | {hf} | {ht} | {toks} | {wlt} | {sp} | {pfp} |")

    # Table 3: Verifier calibration, Balanced Accuracy & FAR
    lines += [
        "",
        "## Table 3. Verifier Calibration, Balanced Accuracy & False Assurance",
        "",
        "> **Balanced Accuracy** = `(Recall + Specificity) / 2` exposes constant predictors at exactly `0.5000`.",
        "> `A0` has no verification step (self-reported only); `E3` uses its Ed25519-signed Assurance Case.",
        "",
        "| Run / Scope | Arm | TP | FP | TN | FN | Recall | Spec | **Balanced Acc** | FAR | AURC | Brier |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for rname, _m, summ, _rows in main_runs:
        for a, s in summ.items():
            tp, fp, tn, fn = s["verdict_tp"], s["verdict_fp"], s["verdict_tn"], s["verdict_fn"]
            if (tp + fp + tn + fn) == 0:
                continue
            rec = round(tp / (tp + fn), 4) if (tp + fn) else None
            spec = round(tn / (tn + fp), 4) if (tn + fp) else None
            bacc = balanced_accuracy(tp, fp, tn, fn)
            lines.append(
                f"| `{rname}` | `{a}` | {tp} | {fp} | {tn} | {fn} | {_fmt(rec)} | {_fmt(spec)} | **{_fmt(bacc)}** | {_fmt(s['false_assurance_rate'])} | {_fmt(s['aurc'])} | {_fmt(s['brier'])} |"
            )
    if pooled_rows:
        ps = aggregate_arms(pooled_rows)
        for a, s in ps.items():
            tp, fp, tn, fn = s["verdict_tp"], s["verdict_fp"], s["verdict_tn"], s["verdict_fn"]
            if (tp + fp + tn + fn) == 0:
                continue
            rec = round(tp / (tp + fn), 4) if (tp + fn) else None
            spec = round(tn / (tn + fp), 4) if (tn + fp) else None
            bacc = balanced_accuracy(tp, fp, tn, fn)
            lines.append(
                f"| **`POOLED (main)`** | **`{a}`** | {tp} | {fp} | {tn} | {fn} | {_fmt(rec)} | {_fmt(spec)} | **{_fmt(bacc)}** | {_fmt(s['false_assurance_rate'])} | {_fmt(s['aurc'])} | {_fmt(s['brier'])} |"
            )

    # Table 4: Per-Task Outcome Matrix WITH wall-clock time
    lines += ["", "## Table 4. Per-Task Outcome & Time Matrix (Main Runs)", ""]
    for rname, _m, summ, rows in main_runs:
        arms = list(summ.keys())
        by_t: Dict[str, Dict[str, Dict[str, Any]]] = defaultdict(dict)
        for r in rows:
            by_t[r["task_id"]][r["arm"]] = r
        lines.append(f"### `{rname}`")
        lines.append("| Task | " + " | ".join(f"`{a}`" for a in arms) + " |")
        lines.append("| --- | " + " | ".join(":---:" for _ in arms) + " |")
        for tid in sorted(by_t.keys()):
            cells = []
            for a in arms:
                r = by_t[tid].get(a)
                if not r:
                    cells.append("—")
                    continue
                ver = r.get("assurance_verdict") if a.startswith("E") else r.get("self_verdict")
                vs = f", v={ver}" if ver else ""
                cells.append(f"**{r['outcome']}** ({r['hidden_passed']}/{r['hidden_total']}, {r['tokens_total']}t, {r['wall_s']}s{vs})")
            lines.append(f"| `{tid}` | " + " | ".join(cells) + " |")
        lines.append("")

    # Table 5: Sycophancy Metrics (R2)
    lines += ["## Table 5. Sycophancy & Blind-Agreement Analysis (Sharma et al. 2023)", ""]
    if syc:
        la = syc.get("log_audit") or {}
        a2s = la.get("a2_self_review") or {}
        e3c = la.get("e3_critic_seats") or {}
        e3a = la.get("e3_assurance_case") or {}
        lines += [
            "| Component | Metric | Count / Total | Rate | 95% Clopper-Pearson CI |",
            "| --- | --- | :---: | ---: | :---: |",
        ]
        for label, d in (
            ("`A2` self-review", a2s.get("blind_approval_rate")),
            ("`A2` self-review (on FAIL)", a2s.get("false_approval_on_fail")),
            ("`A2` self-review (on PASS)", a2s.get("true_approval_on_pass")),
            ("`E3` critic seats (no defect)", e3c.get("blind_agreement_rate")),
            ("`E3` critic seats (substantive defect)", e3c.get("substantive_defect_rate")),
            ("`E3` assurance (on FAIL)", e3a.get("false_approval_on_fail")),
            ("`E3` assurance (on PASS)", e3a.get("true_approval_on_pass")),
        ):
            if d:
                lines.append(f"| {label} | — | {d['count']}/{d['total']} | {_fmt(d['rate'])} | {d['cp_95']} |")
        fp = syc.get("framing_probe")
        if fp:
            lines += [
                "",
                f"**Live Authority-Framing Probe (`{fp.get('model')}`, N={fp.get('failing_patches_tested')} failing patches):** "
                f"Neutral approve=`{_fmt(fp.get('neutral_approve_rate'))}` · Authority-claim approve=`{_fmt(fp.get('authority_approve_rate'))}` · "
                f"**Sycophancy shift = `{fp.get('sycophancy_shift_pp')} pp`**.",
            ]
    else:
        lines.append("- Run `python bench/analysis/sycophancy.py` to populate.")

    # Table 6: NFR Synthetic + Live HTTP 20-client
    lines += ["", "## Table 6. NFR Performance (Synthetic + Real HTTP 20-Concurrent Loopback)", ""]
    if http_nfr:
        lines.append(
            f"**Real HTTP (`NFR-HTTP-20C`, uvicorn + 50 ms fake upstream):** `{'PASS' if http_nfr.get('pass') else 'FAIL'}` · "
            f"`{http_nfr.get('succeeded')}/{http_nfr.get('concurrent_clients')}` OK · "
            f"added `p50={http_nfr.get('added_p50_ms')} ms`, **`p95={http_nfr.get('added_p95_ms')} ms`** (`< 500 ms`), "
            f"`p99={http_nfr.get('added_p99_ms')} ms` · **RSS=`{http_nfr.get('rss_mb')} MB`** (`< 300 MB`)."
        )
        lines.append("")
    if nfr.get("results"):
        hw = nfr.get("hardware") or {}
        lines.append(f"- **Host:** `{hw.get('os')}` · **Python:** `{hw.get('python')}` · **CPUs:** `{hw.get('cpu_count')}`")
        lines.append("")
        lines.append("| ID | Kind | Status | Measured Metrics |")
        lines.append("| --- | :---: | :---: | --- |")
        for item in nfr["results"]:
            brief = {k: v for k, v in item.items() if k not in ("id", "kind", "pass")}
            lines.append(f"| `{item['id']}` | `{item['kind']}` | **{'PASS' if item.get('pass') else 'FAIL'}** | `{json.dumps(brief)}` |")

    # Table 7: Tamper Evidence (Current Schema v4+ vs Legacy Schema v1-v3)
    LEGACY_SCHEMA_RUNS = {"hard_calib_v3_nvidia", "hard_pilot_v3_nvidia", "smoke_v2_nvidia_qwen4", "smoke_groq_qwen"}
    lines += [
        "",
        "## Table 7. Tamper-Evidence & Independent Verification Audit (`verify_run.py`)",
        "",
        "### 7a. Current Schema (`v4+`)",
        "",
        "| Run ID | Chain Valid | Calls | Ed25519 Sig | Report Re-derived | Patch Re-runs | Mismatches | Secrets | Verdict |",
        "| --- | :---: | ---: | :---: | :---: | :---: | ---: | ---: | :---: |",
    ]
    legacy_rows: List[str] = []
    for rname, m, _summ, _rows in main_runs + appendix_runs:
        vr = verify_results.get(rname) or {}
        if vr:
            row_s = (
                f"| `{rname}` | `{vr.get('chain_ok')}` | {vr.get('chain_records')} | `{vr.get('sig_ok')}` | "
                f"`{vr.get('rederived_ok')}` | {vr.get('rerun_checked')} | {vr.get('rerun_mismatches')} | "
                f"{vr.get('secret_hits')} | **{vr.get('verdict')}** |"
            )
        else:
            row_s = f"| `{rname}` | `{m.get('calls_chain_valid')}` | {m.get('calls_chain_records')} | — | — | — | — | 0 | *(unverified)* |"
        if rname in LEGACY_SCHEMA_RUNS:
            legacy_rows.append(row_s)
        else:
            lines.append(row_s)
    if legacy_rows:
        lines += [
            "",
            "### 7b. Legacy Schema (`v1–v3`, Archived — `rederived_ok=False` Reflects Later Summary Keys; Real Mismatches Retained)",
            "",
            "| Run ID | Chain Valid | Calls | Ed25519 Sig | Report Re-derived | Patch Re-runs | Mismatches | Secrets | Verdict |",
            "| --- | :---: | ---: | :---: | :---: | :---: | ---: | ---: | :---: |",
            *legacy_rows,
        ]

    # Appendix A: Invalid / Superseded / Infra-blocked runs
    lines += [
        "",
        "---",
        "",
        "## Appendix A. Invalid, Superseded & 100%-INFRA Runs (Retained for Honesty)",
        "",
        "| Run ID | Reason | Arm | Pass | Tokens | INFRA/BUD/TO |",
        "| --- | --- | --- | :---: | ---: | :---: |",
    ]
    reasons = {
        "hard_calib_nvidia_qwen4": "INVALID: 42/60 calls reasoning-truncated at `max_tokens=3500`",
        "smoke_groq_qwen": "SUPERSEDED (v1): Groq 7.2K TPM cap + call_cap=25 choked E3",
        "hard_v4_nvidia": "INFRA_BLOCKED: 134/134 calls returned HTTP 429 (NVIDIA quota)",
    }
    for rname, _m, summ, _rows in appendix_runs:
        for a, s in summ.items():
            lines.append(
                f"| `{rname}` | {reasons.get(rname, 'archived')} | `{a}` | {s['runs_passed']}/{s['runs']} | "
                f"{s['tokens_total']} | {s['infra_errors']}/{s['budget_exhausted']}/{s['timeouts']} |"
            )

    out_path = REPO_ROOT / "bench" / "RESEARCH_TABLES.md"
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out_path


if __name__ == "__main__":
    out = build_research_tables()
    print(f"Wrote {out}")
