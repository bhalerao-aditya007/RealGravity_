# RealGravity Benchmark Suite (`bench/`)

Reproducible, tamper-evident evaluation harness implementing `REALGRAVITY_BENCHMARK_SPEC.md`.

## Integrity Rules
1. No mocked LLM callers in evidence runs (`bench/adapters/arms.py` enforces this).
2. All LLM calls go through `bench/tools/meter_proxy.py` (hash-chained `calls.jsonl`, gzipped `raw/` bodies with secrets redacted).
3. Hidden tests never enter agent workspaces; verified after completion with canary scanning (`bench/tools/verify_run.py`).
4. Pre-registered hypotheses live in `bench/PREREGISTRATION.md`; environment deviations live in `bench/DEVIATIONS.md`.

## Quick Commands (Windows PowerShell)
```powershell
.\bench.ps1 doctor
.\bench.ps1 validate backend/evals/tasks --prefix hard-
.\bench.ps1 perf
.\bench.ps1 smoke
.\bench.ps1 run --suite hard --arms A0 A1 A2 E3 E5 --models nvidia/minimaxai/minimax-m3.1-flash --budget-class B-med --k 1
.\bench.ps1 report <run_id>
.\bench.ps1 verify <run_id>
.\bench.ps1 replay <run_id>
```

## Quick Commands (Linux / WSL)
```bash
./bench.sh doctor
./bench.sh validate backend/evals/tasks --prefix hard-
./bench.sh perf
./bench.sh smoke
```
