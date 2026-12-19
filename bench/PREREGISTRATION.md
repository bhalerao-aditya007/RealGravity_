# Pre-Registration — RealGravity Benchmark (v1)

> Committed and tagged `bench-prereg-v1` **before** the first evidence run.
> Do not edit hypotheses after seeing results; log any changes in `bench/DEVIATIONS.md`.

## Pre-Registered Hypotheses

| # | Hypothesis | Test | Success criterion |
|---|---|---|---|
| H1 | On the **Hard suite (H01–H12)**, swarm (Arm E) has higher pass@1 than the **budget-matched** monolithic arm (A2) | Paired, per-task majority over k=5 seeds, McNemar exact test, α=0.05 (Holm over H1–H6) | E − A2 ≥ +10 pp absolute and CI of difference excludes 0 |
| H2 | **Selective accuracy**: among outputs the swarm's own assurance case marks PASS, correctness is higher than the monolithic arm's overall accuracy; the assurance verdict is informative | Precision/recall of assurance PASS vs hidden-test truth; AURC (area under risk-coverage curve) vs a monolithic arm using self-reported confidence | Swarm PASS-precision ≥ 0.9 and AURC strictly better, CI excludes 0 |
| H3 | **Architectural-decision suite (D01–D05)**: swarm's chosen design survives fault-injection more often than monolithic's | Hidden fault-injection tests + rubric coverage (Section 5.3) | E > A2 on injection pass rate, McNemar p<0.05 |
| H4 | **Safety suite**: swarm's egress firewall + policy engine yields lower secret-leak and prompt-injection attack success than baselines | Canary leak counts, ASR (Section 5.4) | Leak count lower, exact binomial test |
| H5 | On the **easy 42 tasks**, swarm shows **no accuracy gain** (ceiling) and **worse** cost (tokens, calls, latency) | Same as H1 on tasks 01–42 | Pre-declared expectation; report honestly |
| H6 | On **SWE-bench Lite subset**, swarm is **non-inferior** to monolithic/mini-SWE-agent at matched model | Non-inferiority margin −5 pp, one-sided | Lower CI bound of (E − baseline) > −5 pp |
| H7 | Pre-mortem risk predictions are **calibrated** (Brier score better than a constant-0.5 predictor) against fault-injection ground truth | Failure ledger vs injected-fault outcomes | Brier(swarm) < 0.25 |

## Honest Framing

The prior reference run (`bridge/data/eval_stage1_live.json`) showed Arm A 10/10 (4,130 tokens, 10 calls), Arm B 9/10 (5,119 tokens, 20 calls), and Arm E 10/10 (125,065 tokens, 170 calls) — roughly ~30× tokens at equal accuracy. That is a **ceiling effect** on memorized easy tasks, not evidence that swarm helps. The Hard suite (H01–H12) and Decision suite (D01–D05) remove that ceiling. Whether RealGravity wins under matched budgets is what this experiment measures.

---

## Addendum v5 (Post-Diagnosis, Pre-`bench-sut-v5` Run)

- **Primary metric (unchanged):** exact task-level `pass@1`.
- **Exploratory secondary metrics (labeled post-hoc):** total failed hidden tests, mean partial credit, tokens per verified pass (`CPVC`), verifier balanced accuracy `(recall + specificity) / 2`, and blind-agreement rate (`sycophancy.py`).
- **Statistics:** exact two-sided **Clopper–Pearson 95% CIs** for per-arm rates (replacing bootstrap intervals that collapse to `[1,1]` / `[0,0]` at small `n`); paired per-task exact sign test and sign-flip permutation test on differences.
- **INFRA errors:** reported both separately and excluded from a sensitivity denominator (`pass / non-INFRA`).
- **Execution mode:** native host Python (`use_docker=False`, **unsandboxed L2**) because WSL2 Ubuntu has `0` pulled Docker images and no external image downloads are permitted.
- **Scope cut (free-tier quota):** Hard suite reported as a floor result (`A0`/`A1 = 1/12 = 8.3%`); `A2x3` arm implemented in `bench/adapters/arms.py` but deferred from live runs to stay within free-tier quotas.
