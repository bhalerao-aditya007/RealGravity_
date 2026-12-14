# RealGravity Measured Claims Registry (`CLAIMS.md`)

Every quantitative engineering, performance, security, or accuracy claim published in `README.md` or product documentation MUST appear in this registry with a reproducible script and commit reference. Unverified claims are forbidden by `scripts/check_claims.py`.

| Claim ID | Claim | Script / Verification Command | Commit / Baseline | Date | Status |
| --- | --- | --- | --- | --- | --- |
| `CLM-01` | Gateway enforces configured RPM/TPM/concurrency without upstream 429s under 50-concurrent synthetic load | `bridge/.venv/Scripts/pytest.exe bridge/tests/gateway/test_gateway.py` | `WP-07` | 2026-12-06 | Verified (Simulated Clock) |
| `CLM-02` | Veto evaluation rejects fabricated objection IDs and single-family griefing | `bridge/.venv/Scripts/pytest.exe bridge/tests/swarm/test_tally_and_early_decision.py` | `WP-10` | 2026-12-06 | Verified |
| `CLM-03` | Egress firewall blocks Class R payloads on hosted free tiers and detects canary leaks | `bridge/.venv/Scripts/pytest.exe bridge/tests/swarm/test_privacy_and_egress.py` | `WP-09` | 2026-12-06 | Verified |
| `CLM-04` | WebSocket reconnect replays missed events with 0 gaps and 0 duplicates per run | `bridge/.venv/Scripts/pytest.exe bridge/tests/contract/test_phase0b_control_plane.py` | `WP-06` | 2026-12-06 | Verified |
| `CLM-05` | Stage-1 Eval (10-task benchmark harness: Single-model Arm A vs Agentless Arm B vs Swarm+Premortem+Mutation Arm E, checkpoint resume) | `bridge/.venv/Scripts/pytest.exe bridge/tests/swarm/test_eval_harness.py` | `WP-16` | 2026-12-06 | Verified (Harness Mechanics) |
| `CLM-06` | Tampered assurance JSON / attestation chain fails ed25519 verification & PR Gate blocks defective diffs | `bridge/.venv/Scripts/pytest.exe bridge/tests/swarm/test_assurance_and_pr_gate.py` | `WP-20/21` | 2026-12-06 | Verified |
| `CLM-07` | Live Stage-1 Eval (10 tasks via Groq/OpenRouter/NVIDIA): Arm A `10/10` (`pass@1=1.0`, `CPVC=413.0`), Arm B `9/10` (`pass@1=0.9`, `CPVC=568.78`), Arm E `n=3` `10/10` (`pass@1=1.0`, `CPVC=12506.5`) | `bridge/.venv/Scripts/python.exe -m deskmates_bridge.evals --stage 1 --task-limit 10 --swarm-n 3` | `WP-16 / Gate G1` | 2026-12-06 | Verified Live (Preliminary <20 tasks; Gate G1 -> Governed Runtime + Assurance Case headline) |
| `CLM-08` | Multi-factor Complexity Router (`#10`), Class-P/R-partitioned `SemanticCache` (`#9`), and local `ollama_local` Edge Fallback (`#11`) isolate private prompts and route tasks deterministically | `bridge/.venv/Scripts/pytest.exe bridge/tests/gateway/test_complexity_cache_edge.py` | `Phase 3` | 2026-12-15 | Verified |
| `CLM-09` | 22-task eval corpus, Arm F (Complexity Router + Semantic Cache), and Pareto Curve (`generate_pareto_report` SVG/Markdown) execute cleanly end-to-end | `bridge/.venv/Scripts/pytest.exe bridge/tests/swarm/test_eval_pareto_and_finops.py` | `Phase 3 (#12)` | 2026-12-15 | Verified (Harness & Pareto Generation) |
| `CLM-10` | Universal MCP Server exposes 12 IDE tools + `realgravity://3d-view/{run_id}` over `stdio` and mounted `/mcp/` Streamable HTTP, with live workspace diffs and Ed25519 verification | `bridge/.venv/Scripts/pytest.exe bridge/tests/mcp/test_mcp_server.py` | `Approach B` | 2026-12-15 | Verified |

## Gate `G1` Decision Record (2026-12-06, Preliminary 10-Task Live Benchmark)

- **Artifact:** `bridge/data/eval_stage1_live.json` (`budget_exhausted: false`, 200 total API calls across Arms A/B/E on real Groq, OpenRouter, and NVIDIA NIM endpoints).
- **Measured Comparison (`n=10` tasks, `preliminary` until >=20 tasks):**
  - **Arm A (Single Model):** `10/10` passed (`pass@1 = 1.0`, 95% CI `[1.0, 1.0]`, `4,130` tokens, `CPVC = 413.0`).
  - **Arm B (Agentless localize → repair → validate):** `9/10` passed (`pass@1 = 0.9`, 95% CI `[0.7, 1.0]`, `5,119` tokens, `CPVC = 568.78`; missed `task-04-multi-file-refactor`).
  - **Arm E (RealGravity Swarm `n=3` + Pre-Mortem + L0..L2 + Mutation Gate):** `10/10` passed (`pass@1 = 1.0`, 95% CI `[1.0, 1.0]`, `125,065` tokens, `CPVC = 12,506.5`; caught `task-04-multi-file-refactor` cleanly).
- **Decision (`G1` Rule):** Because Arm E tied Arm A on this 10-task starter suite while using ~30× more tokens, **Governed Runtime + Verification + Signed Assurance Case** is retained as the primary product headline per Gate `G1`, while the heterogeneous Verification Swarm is deployed selectively via `classify_swarm_worthiness` on multi-file refactors and high-risk architectural/security tasks.
