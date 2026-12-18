# Deviations Log

Every departure from `REALGRAVITY_BENCHMARK_SPEC.md` is recorded here with date, reason, and impact — never hidden.

| Date (UTC) | Section | Deviation | Reason | Impact |
|---|---|---|---|---|
| 2026-12-18 | 4.2 Model matrix | `google_ai_studio` (M3), `go`, and `xai` (M4) have no API keys configured in `.env`. | Keys not supplied on this host. | Live runs use configured providers only (`nvidia`, `groq`). No placeholder/mocked models substituted. |
| 2026-12-18 | 4.2 Model matrix | OpenRouter `:free` models returned HTTP `429 Rate limit exceeded: free-models-per-day` during pre-run probe. | Daily free-tier request cap on this key is currently exhausted. | OpenRouter cell recorded as unavailable/rate-limited; primary 128K live runs use NVIDIA NIM (`nvidia/minimaxai/minimax-m3.1-flash`, `nvidia/qwen/qwen4-35b-a3b`). |
| 2026-12-18 | 5.5 SWE-bench & X1/X2 | `swebench`, `mini-swe-agent`, and `aider-chat` are not installed in `bridge/.venv`, and Windows host lacks Docker CLI (Docker 29.9.1 exists inside WSL2 Ubuntu only). | Host constraint (no unapproved large package/image downloads). | Adapters implemented (`bench/adapters/realgravity_swe.py`, `miniswe_runner.py`, `aider_runner.py`) with real probes; S5 / X1 / X2 marked `BLOCKED_ENV` unless enabled by operator. |
| 2026-12-18 | 4.5 / 12 Repetitions | Full matrix (`k=5` across 4 models × 12+5+42 tasks × 9 arms) exceeds single-day free-tier quotas. | Free-tier RPM/daily limits. | Run completed subsets honestly with checkpoint/resume; report exact `k`, models, and truncation reason rather than fabricating missing rows. |
| 2026-12-18 | 10.2 NFR-P14 | Full 2-hour live soak test is not executed inside a single interactive turn. | Wall-clock limit + free-tier daily quotas. | Automated NFR-P1..P13 executed and saved with hardware context; P14 harness documented as separate operator command. |
