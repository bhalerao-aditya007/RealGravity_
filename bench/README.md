# RealGravity Benchmark Suite (`bench/`)

Reproducible, tamper-evident evaluation harness for **R1**, **R2**, and **NFR** (`REALGRAVITY_BENCHMARK_SPEC.md`).

## Core Integrity Controls
- **No mocked LLMs in evidence runs:** all evidence runs route through `bench/tools/meter_proxy.py`.
- **Single-source metering & tamper evidence:** SHA-256 hash-chained `calls.jsonl`, redacted gzipped `raw/` bodies, `FILES.sha256`, and Ed25519 `SIGNATURE.json`.
- **Hidden-test isolation:** `hidden_tests.py` never enters agent workspaces; verified after completion with canary scanning (`RG_CANARY_*`).
- **Rate-limit & cost protection:** NVIDIA capped at `30 RPM / burst 3 / concurrency 2`, `2-429` circuit breaker (`300 s` cooldown), read-through/write-through hash cache (`bench/cache/`), 1-call preflight abort, and fail-fast after 3 consecutive `INFRA_ERROR`s.
- **Honest reporting:** exact two-sided **Clopper–Pearson 95% CIs**, **balanced accuracy**, **INFRA-excluded sensitivity**, **post-hoc secondary metrics explicitly labeled**, and invalid/429 runs isolated in **Appendix A** of `RESEARCH_TABLES.md`.

## Files
| File | Purpose |
| --- | --- |
| `PREREGISTRATION.md` | Pre-registered hypotheses `H1–H7` + Addendum v5 |
| `DEVIATIONS.md` | Full log of environment issues, provider limits, and SUT fixes (`v1`–`v5`) |
| `RESEARCH_TABLES.md` | Auto-generated publication-grade Tables 1–7 + Appendix A |
| `FINAL_REPORT.md` | Narrative summary generated from raw run artifacts |
| `tools/meter_proxy.py` | OpenAI-compatible proxy with limiter, breaker, cache, replay, hash chain |
| `tools/validate_task.py` | Verifies gold reference passes, stub fails, no hidden-test leakage |
| `tools/verify_run.py` | Verifies hash chain, Ed25519 sig, report re-derivation, sampled `git apply` + `pytest`, secret scan |
| `analysis/stats_v2.py` | Clopper–Pearson / Wilson CIs, balanced accuracy, exact sign test, sign-flip permutation |
| `analysis/sycophancy.py` | Zero-call blind-agreement audit + Sharma et al. framing probe |
| `perf/run_perf.py` | Synthetic `NFR-P1..P13` suite |
| `perf/test_live_http_nfr.py` | Live `uvicorn` 20-concurrent HTTP loopback test (`added_p95 < 500 ms`, `RSS < 300 MB`) |

## Demo & Repro Commands (PowerShell)
```powershell
# 1. Validate tasks (reference passes, stub fails)
.\bench.ps1 validate backend/evals/tasks --prefix dec-

# 2. Run real HTTP 20-concurrent NFR test + synthetic NFR-P1..P13
.\bridge\.venv\Scripts\python.exe bench/perf/test_live_http_nfr.py
.\bench.ps1 perf

# 3. Independently verify a completed evidence run (chain, sig, re-derive, patch re-runs, secrets)
.\bench.ps1 verify decision_v5_nvidia

# 4. Zero-call sycophancy audit & rebuild research tables
.\bridge\.venv\Scripts\python.exe bench/analysis/sycophancy.py
.\bridge\.venv\Scripts\python.exe bench/analysis/research_tables.py
```

## Live Run Commands (Direct NVIDIA — `30 RPM / burst 3 / concurrency 2`)
```powershell
.\bench.ps1 run --suite decision --arms A0 A2 E-noPM E3 --models nvidia/qwen/qwen4-35b-a3b --budget-class B-med --k 1 --base-seed 42 --disable-thinking --run-id decision_v5_nvidia
.\bench.ps1 run --suite decision --arms A0 A2 E3 --models nvidia/qwen/qwen4-35b-a3b --budget-class B-med --k 2 --base-seed 42 --disable-thinking --run-id decision_v5_k2_nvidia
```
Completed `decision_v5_nvidia` (`20/20`, `chain_ok=True`, `248` calls, `0` HTTP 429s, `20/20` patch re-runs, `0` mismatches):
- `E3` (with Pre-Mortem) matched `E-noPM` (`2/5` pass, `14/18` hidden) while cutting **`26.4%` tokens** (`221,544` vs `300,969`) and **`28.8%` wall time** (`561.76 s` vs `788.88 s`).
- `E3` `v5` Assurance Case achieved **`Balanced Acc = 0.7500`, `FAR = 0.0000`** (`TP=1, FP=0, TN=3, FN=1`), beating `A2` self-review (`0.6667`, `FAR = 0.6667`).
- All 10 Swarm replays (`E3` + `E-noPM`) persist in `bench/results/decision_v5_nvidia/swarm_db/realgravity.db`.

Note: `nvidia_openrouter` (`OPENROUTER_NVIDIA_API_KEY`) works structurally, but OpenRouter's free Nemotron endpoints (`nemotron-3-ultra-550b:free`, `nemotron-3.5-super-vl:free`, `nemotron-3-nano-omni-30b:free`) run always-on reasoning without `enable_thinking: false`, causing 12/27–26/30 empty truncated outputs on coding tasks.
