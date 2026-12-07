# RealGravity: Final Implementation Plan (Engineering Bible)

> **Status:** Locked & Approved  
> **Product Name (`PRODUCT_NAME`):** `RealGravity`  
> **Scope:** Phase 0A (`WP-01..04`, `WP-10`) → Phase 0B (`WP-05..09`) → Phase 1 (`WP-11..16` incl. Stage-1 10-task Eval & Gate G1) → Light `WP-20` (Assurance Case + ed25519 Attestations + UI Viewer + `verify` CLI) → `WP-21` (GitHub Action PR Gate).  
> **Deferred Post-G1 (documented swap points):** `WP-17` (microVMs/host hardening), `WP-18` (OpenCode `/internal/*` hooks), `WP-19` (full Cedar/OPA policy engine), `WP-22` (FinOps/OTel console), `WP-23` (3D perf overhaul), `WP-24..25` (Packaging/Bandit).

---

## 1. Non-Negotiable Engineering & Safety Invariants

1. **PC & WSL2 Protection Rule:** NEVER modify host WSL2 configs (`~/.wslconfig`, `wsl --shutdown`, `wsl --unregister`), Windows system features, or Docker Desktop daemon storage settings. `backend/scripts/setup-docker-storage.sh` must be disabled/removed so it can never alter host Docker/WSL storage. All Docker usage must be strictly project-local (`docker compose run` / `docker run`) with graceful skip/warning when the Docker daemon is stopped.
2. **Isolated Python Environment Rule:** All Python dependencies, tests (`pytest`), linters (`ruff`), and servers (`uvicorn`) MUST run inside a dedicated project virtual environment (`bridge/.venv`). Never install packages into global system Python.
3. **Single Control Plane Rule:** Python `bridge/` (`deskmates_bridge`) is the **sole live control plane** (default port `8000`, configurable via `PORT`). `frontend/bridge/` (stale duplicate) is deleted. `frontend/tools/mock-bridge/` is frozen and strictly `SIMULATION`-only.
4. **Honesty & Badge Rule:** Every UI view and event stream carries an explicit `mode` badge: `LIVE | REPLAY | SIMULATION`. Zero canned proposals, ballots, patches (`# implemented`), tests (`assert True`), manager replies (`managerAgent.ts`), or fallback projects (`CRYPTracker`) are permitted in `LIVE` paths. Enforced by a CI grep test.
5. **Evidence Rule (`CLAIMS.md`):** Every quantitative performance, security, or accuracy claim in docs/README/UI must link to a reproducible script and commit in `CLAIMS.md`, verified by CI. Unsubstantiated superlatives (`"world's first"`, `"60,000x"`, `"~84 MB RAM"`, `"zero data retention"` for free tiers) are removed.
6. **Data-Class & Fail-Closed Rule:**
   - **Class P** (public/synthetic repos): free hosted tiers allowed with redaction/pseudonymization.
   - **Class R** (private/client code): local models (`ollama_local`) or explicit ZDR-verified paid APIs only; **Gateway Egress Firewall refuses Class R on any hosted free tier**.
   - `trust_registry.py` is the single truth on retention/training.
   - No test runner configured ⇒ verification **fails closed** (never `lambda: True`).
7. **One Key Per Provider:** `KeyPool` account-farming is deleted. Fallback routes *across providers* (`groq`, `openrouter`, `nvidia`, `gemini`, `go`, `ollama_local`), never across multiple free accounts of the same provider.
8. **WP Loop:** Every Work Package follows: *(1) failing reproduction test → (2) implementation → (3) test & CI checks pass → (4) `CLAIMS.md`/docs updated*.

---

## 2. Architecture Overview (Target State for This Build)

```
┌────────────────────────────── RealGravity Control Plane (Python FastAPI :8000) ─────────────────────────────┐
│                                                                                                             │
│  Auth Middleware (Bearer token + strict CORS)                                                               │
│   ├─ REST API (/api/tasks, /api/runs, /api/swarm/*, /api/models, /api/health, /api/assurance/*)             │
│   ├─ WebSocket (/ws/events?run_id=&since_seq=) — per-run monotonic seq, SQLite WAL replay + live fanout     │
│   ├─ Office Mode Runner (ported from realRunner.ts: Triage -> Manager DAG -> Workers -> Worktree Verify)   │
│   ├─ Swarm Engine (Frame -> Blind Premortem -> Blind Diverge -> Embeddings Cluster -> Critique -> Vote -> Synth) │
│   ├─ Verification Service (L0 AST/write-set -> L1 secret scan -> L2 Docker/worktree pytest -> Mutation Gate)│
│   ├─ Failure Ledger & N_eff Calibration (Brier reliability weights + correlated error N_eff CI)             │
│   ├─ Assurance Case Builder & ed25519 Attestations (hash-chained run log + JSON/MD export + verify CLI)     │
│   └─ LLM Gateway ──► [Mandatory Egress Firewall: classify -> redact -> pseudonymize -> canary -> audit]     │
│         │  (Token bucket, TPM window + oversize split/reroute, AIMD, breaker probe timeout, priority)       │
│         ├──► Hosted Free/ZDR Providers (groq, openrouter, nvidia, gemini/google_ai_studio, go)              │
│         └──► Local Air-Gap (ollama_local + GATEWAY_DISABLE_HOSTED=1 kill switch)                            │
│                                                                                                             │
│  Persistence: SQLite WAL (bridge/data/realgravity.db) + single writer queue + numbered SQL migrations       │
│  Schema Contract: schema/events.schema.json ◄── CI verified against Pydantic (Python) & Zod (TypeScript)    │
└─────────────────────────────────────────────────────────────────────────────────────────────────────────────┘
                                        ▲
┌───────────────────────────────────────┴─────────────────────────────────────────────────────────────────────┐
│  React / Three.js Mission Control UI (frontend/)                                                            │
│   ├─ Mode Badge (LIVE | REPLAY | SIMULATION) + Auth Token handling (VITE_BRIDGE_TOKEN + 401 prompt)         │
│   ├─ Dual Mode: Swarm Verification (Assurance-First) + 3D Office Build Mode                                 │
│   ├─ Assurance Case & Defeaters Viewer + Pre-Mortem Tombstones + N_eff Meter                                │
│   └─ Strict Zod Event Parser (unknown -> forward-compatible warning, zero silent drops)                     │
└─────────────────────────────────────────────────────────────────────────────────────────────────────────────┘
```

---

## 3. Work Packages & Exact Codebase Mapping

### Phase 0A: Honesty, Hygiene & Launcher Safety (Gate `G0a`)

#### `WP-01`: Config, Repo Hygiene & `RealGravity` Rename (`C4, C19, C20, S11, S15`)
- **Targets:**
  - Create `bridge/deskmates_bridge/settings.py` (centralized config from env: `PRODUCT_NAME="RealGravity"`, `PORT=8000`, `DB_PATH`, `BRIDGE_TOKEN`, `GATEWAY_DISABLE_HOSTED`, `WORKSPACE_ROOT`, provider keys incl. `GEMINI_API_KEY` alias for `google_ai_studio`).
  - Create `frontend/src/config/env.ts` (`PRODUCT_NAME = 'RealGravity'`, `API_URL`, `USE_MOCK`, `BRIDGE_TOKEN`) and update `frontend/src/api/client.ts`, `frontend/src/ui/Landing.tsx`, `frontend/src/ui/ReportView.tsx`, `frontend/index.html`, `package.json`, `scripts/start-all.ps1` to remove hardcoded `localhost:8000` / `D:\GravityDesk\...` paths and `"Antigravity"` product copy.
  - Delete stale duplicate `frontend/bridge/`.
  - Unify `bridge/config/models.yaml` + `bridge/config/providers.yaml` (add `google_ai_studio` supporting `GEMINI_API_KEY` / `GOOGLE_AI_STUDIO_API_KEY`, add `ollama_local` with `GATEWAY_DISABLE_HOSTED` support); add `scripts/verify_models.py` to query live `/models` endpoints and validate/sync `models.yaml`; fix `groq` alias mismatch across `backend/bin/pag`, `pag.ps1`, `backend/profiles/base.json`, `backend/versions.lock`.
  - Create `backend/bin/realgravity`, `backend/bin/realgravity.ps1`, `backend/bin/realgravity.cmd` as primary CLI branding, keeping `pag*` as compatibility aliases; remove `"Personal Antigravity"` from help banners.
  - Pin Docker base images by digest (or explicit version tags + comments if offline) in `backend/docker/docker-compose.yml` & `Dockerfile`; add CI lint/security workflow `.github/workflows/ci.yml` (with Trivy/Syft/gitleaks where available).
- **Acceptance (`G0a`):** Grep for `D:\\GravityDesk`, hardcoded `localhost:8000` outside `env.ts`/`.env.example`, and `Personal Antigravity` in product copy returns 0 hits; `frontend/bridge/` does not exist; `realgravity --help` & `pag --help` resolve the same model aliases.

#### `WP-02`: Remove Fakes & Add `LIVE | REPLAY | SIMULATION` Badges (`H5, H6, H7`)
- **Targets:**
  - `frontend/src/sim/managerAgent.ts`: Delete canned keyword replies, fabricated tasks `T9..T11`, hardcoded `Rohan/Vikram/Isha` assignments, and hardcoded CoinGecko/RAF story. In `LIVE` mode, route directives to `POST /api/runs/{run_id}/directive` (or return explicit error if bridge unavailable); only allow clearly-marked simulation behavior in `SIMULATION` mode.
  - `frontend/src/services/projectBundle.ts` & `frontend/src/ui/ReportView.tsx`: Remove `CRYPTracker` fallback (`generateProjectFiles`) from live report rendering. Show `"No files produced in this run"` when deliverables are empty/unavailable.
  - `frontend/src/mock/data.ts`: Strip factual-looking HumanEval percentages from `REPORT_MD` and prefix mock report with `[SIMULATION DATA — NOT A REAL BENCHMARK]`.
  - Add visible `LIVE | REPLAY | SIMULATION` badge component in `Toolbar.tsx` / `Landing.tsx` driven by active engine/stream metadata.
  - Freeze `frontend/tools/mock-bridge/` and tag its emitted events with `mode: "SIMULATION"`.
- **Acceptance:** CI grep test verifies zero canned `CRYPTracker` / `T9` / `CoinGecko` strings in live UI paths; Vitest test confirms failed deliverables fetch renders empty state honestly.

#### `WP-03`: Claims Purge, `CLAIMS.md` & Examples Archive (`H8`)
- **Targets:**
  - Move `output/*` sample directories (`CRYPTracker`, `CipherTool`, `InMemoryCache`, `RogueCrawler`, `AI_Lab1PythonSolutions`) to `examples/` and update `output/` to be runtime workspace output (git-ignored except `README.md`).
  - Purge unverifiable numbers/superlatives (`"world's first"`, `"60,000x"`, `"~84 MB RAM"`, `"96.5% savings"`, `"4.7x disk"`, `"47.6% latency"`, `"24 frontier models"`, `"Zero data retention"` for free tiers, `"re-frame round <70%"`, `"quadratic voting"`, `"Egress firewall Done"`) from `README.md`, `PROJECT_DETAILED_DESCRIPTION.md`, `backend/README.md`, `backend/ARCHITECTURE_AND_TECHNICAL_WHITEPAPER.md`, `backend/PERSONAL_ANTIGRAVITY_BUILD_SPEC.md`.
  - Create `CLAIMS.md` at repo root with columns: `Claim ID | Claim | Metric/Script | Commit | Date | Status`.
  - Add `scripts/check_claims.py` and wire into CI so any tagged metric in `README.md` without a `CLAIMS.md` entry fails CI.
- **Acceptance:** `python scripts/check_claims.py` exits 0; grep for banned unverified claims returns 0 hits.

#### `WP-04`: Launcher & Secret Isolation (`S1, S2, S4, S5, S6, S7, S8, S9`)
- **Targets (in exact order):**
  1. `S7`: Fix `((PASSED++))` / `((FAILED++))` / `((TOTAL_RUNS++))` under `set -e` in `backend/scripts/escape-tests.sh` and `backend/evals/run.sh` to `PASSED=$((PASSED+1))`.
  2. `S8`: Fix `backend/scripts/escape-tests.sh` S3 (separate `denied` vs `timed out`) and S8 (mount hostile `opencode.json`, assert it did not load, include negative-control test support).
  3. `S1`: Fix `backend/bin/pag.ps1` privacy gate so it **refuses** unapproved projects unless `--allow-hosted` or explicit `y/N` confirmation is given (remove silent auto-append to `hosted-allowed.txt`). Also label Native mode `"TRUSTED PROJECTS ONLY — NO OS SANDBOX"` and forbid Native mode under `strict` profile.
  4. `S4`: Fix `backend/bin/pag` (`ACTIVE_PROFILE_FILE`) so the computed merged profile path is passed via `PROFILE_FILE` into `docker-compose.yml` and verified in `preflight.sh`.
  5. `S5`: Add Docker-mode profile generation in `backend/scripts/gen-profiles.py` pointing `baseURL` to `http://llmproxy:8080/<provider>/v1`, add `gemini` upstream block in `backend/docker/llmproxy.conf.template`, and remove LLM provider domains from `backend/docker/allowlist.txt` so containers cannot bypass `llmproxy`.
  6. `S2`: Fix `backend/scripts/gen-native-config.py` so it NEVER writes plaintext API keys to `~/.config/opencode/opencode.json` (uses `{env:VAR}` references if supported or routes through local loopback key-injecting proxy). Add secret-scan test on generated configs.
  7. `S6`: Fix `backend/bin/pag` & `pag.ps1` checkpoints to use an isolated git worktree or tracked-files-only commit (never blind `git add -A` committing `.env`/secrets), detect default branch dynamically (`git symbolic-ref`), and prompt before `git init`.
  8. `S9`: Fix `backend/evals/collect.py` SQLite query to filter by session/timestamp (`--since`) and split `input_tokens` vs `output_tokens`.
  9. **PC Safety:** Disable `backend/scripts/setup-docker-storage.sh` with an immediate exit guard warning against modifying host WSL/Docker storage.
- **Acceptance:** `escape-tests.sh` script syntax + negative-control assertions pass; `gen-native-config.py` output contains zero API key secrets; `pag.ps1` refuses unapproved directory without confirmation.

#### `WP-10`: Tally Veto Hardening (`C7`)
- **Targets:** `bridge/deskmates_bridge/swarm/rounds/tally.py`
- Require every veto to reference a valid, existing high/blocker objection ID in `active_high_objections` (empty `active_high_objections` rejects all vetoes) AND require support from `>= min_veto_families` (default `2`) distinct model families; record structured veto audit logs.
- **Acceptance:** Pytest covers fabricated veto ID with empty objection set (rejected) and single-seat/single-family griefing (rejected).

---

### Phase 0B: Single Schema, Unified Python Control Plane, Gateway & Firewall (Gate `G0b`)

#### `WP-05`: Canonical Event Schema & Type Alignment (`C3, C5`)
- **Targets:**
  - Create `schema/events.schema.json` covering all envelope fields (`seq`, `run_id`, `ts_real`, `ts_sim`, `mode`, `type`, `agent_id`, `task_id`, `payload`) and every event type (`task.*`, `plan.*`, `permission.*`, `agent.*`, `llm.*`, `gate.state`, `validation.*`, `runtime.stream`, `result.final`, `swarm.*`, `assurance.*`, `protocol_violation`).
  - Update `bridge/deskmates_bridge/swarm/events.py` (Pydantic validation + `mode` field + role metadata `{name, color, icon, lens}` in `swarm.agent_joined` + emit `result.final`).
  - Clean up `frontend/src/api/types.ts` (remove broken duplicate `PreMortem*` / `Plan*` / `RunPause*` schemas using `{event, data}`, update `payloadFor` to match `events.schema.json`, handle unknown event types cleanly as `unknown` without dropping known events, read dynamic role metadata in `frontend/src/swarm/roles.ts`).
  - Add cross-language CI contract test (`tests/contract/test_schema_contract.py` + Vitest test) that boots the **real Python FastAPI server**, validates every emitted frame against `schema/events.schema.json` and Zod with 0 parse failures.
- **Acceptance:** Real Python server events pass Zod & JSON Schema validation with 0 nulls/drops; agents render backend-supplied role names/colors.

#### `WP-06`: Durable Event Log, Replay, Auth & Bus Dedup (`C2, C10, C17, S10`)
- **Targets:**
  - `bridge/deskmates_bridge/swarm/store/repo.py` + `migrations/001_initial.sql`, `002_events_and_ledger.sql`:
    - SQLite WAL mode (`PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;`) with a thread-safe single writer lock/queue. Default file path `bridge/data/realgravity.db` (never `:memory:` in server mode).
    - Table `run_events(run_id, seq, ts_real, ts_sim, mode, type, agent_id, task_id, payload_json)` with `PRIMARY KEY (run_id, seq)` (per-run monotonic sequence).
  - `bridge/deskmates_bridge/swarm/api.py` & `main.py`:
    - Bearer token auth dependency (`BRIDGE_TOKEN`) + strict CORS (`CORS_ORIGINS` from env, never `["*"]` with credentials).
    - Frontend `HttpClient` / `HttpStream` attach `Authorization: Bearer <token>` (or `?token=` for WS) from `VITE_BRIDGE_TOKEN` with 401 token-prompt modal fallback.
    - `/ws/events?run_id=...&since_seq=...` authenticates, replays missed events from SQLite for `run_id` only, then subscribes to per-run fanout (zero cross-run leaks!).
  - `bridge/deskmates_bridge/swarm/bus.py`: Deduplicate per `(run_id, topic, from_agent)` instead of global set; emit `protocol_violation` events on drops; remove hardcoded `"run_active"`.
- **Acceptance (`G0b`):** Reconnect test kills WebSocket mid-run on the live Python server, reconnects with `since_seq`, receives 0 gaps and 0 duplicates; Client A cannot subscribe to Client B's run; unauthenticated request returns 401.

#### `WP-07`: Gateway Hardening (`C6, C12, S16`, Breaker Probe Fix)
- **Targets:** `bridge/deskmates_bridge/gateway/lane.py`, `router.py`, `breaker.py`, `bridge/deskmates_bridge/swarm/scheduler/`
  - Fix `C6` in `lane.py`: if `est_tokens > tpm * safety`, admit when window is empty and `est_tokens <= context_limit`, or reroute to a larger-context lane / split request at admission instead of deadlocking until `GatewayBusy`.
  - Delete `KeyPool` (`swarm/scheduler/pool.py`) and single-provider key farming (`S16`); enforce one key per provider; convert `CapacityMap` into a read-only projection of live `Gateway` lane state.
  - Fix `breaker.py`: add probe timeout/try-finally reset on `_probing` so cancelled half-open probes never wedge the circuit breaker open.
  - Expose `Gateway.call_messages(...)` async adapter reading limits strictly from `providers.yaml` (supporting `GEMINI_API_KEY` and `ollama_local`).
- **Acceptance:** 10k-token request targeting an 8k lane reroutes/splits cleanly instead of timing out; chaos test (injected 429, 5xx, timeouts, cancelled probes) on real `Gateway` loses 0 requests and recovers breaker cleanly.

#### `WP-08`: Non-Blocking Execution, Real Pause/Cancel & Office Mode Port (`C1, C11`, `A3`)
- **Targets:** `bridge/deskmates_bridge/swarm/controller.py`, new `bridge/deskmates_bridge/office/runner.py`, `bridge/deskmates_bridge/swarm/api.py`
  - Refactor `SwarmController.run_deliberation` & `run_build_phase` to `await` real async phase workers, check an `asyncio.Event` pause gate (`_pause_gate`) and `asyncio.Task` cancellation token at every step, and persist state transitions to SQLite.
  - Port core Office Mode (`Triage -> Manager DAG -> Worker LLM calls -> Git worktree file edits -> Verification -> result.final`) from `frontend/tools/mock-bridge/realRunner.ts` into `bridge/deskmates_bridge/office/runner.py` routed through the unified `Gateway` + `EgressFirewall`.
  - Implement `/api/tasks/{id}/cancel`, `/api/runs/{id}/directive`, `/api/deliverables`, `/api/org`, `/api/metrics`, `/api/config` on the Python server so frontend `LiveEngine` works 100% against Python `:8000`.
- **Acceptance:** `cancel` stops the asyncio task immediately with 0 extra LLM calls; `pause` blocks before next step until `resume`; Office Mode runs end-to-end against Python `:8000`.

#### `WP-09`: Mandatory Egress Firewall Middleware (`H9, C13, C14`)
- **Targets:** `bridge/deskmates_bridge/swarm/privacy/egress.py`, `redact.py`, `pseudonymize.py`, `classify.py`, `trust_registry.py`, `gateway/router.py`
  - Wire `EgressFirewall` as **mandatory fail-closed middleware inside `Gateway.call`** (no LLM request can bypass it): `classify (P vs R + FileClassifier) -> check_trust (refuse Class R on free hosted tiers) -> redact -> pseudonymize -> inject canary -> upstream send -> check canary leak -> de-pseudonymize -> audit`.
  - Fix `C13`: Token-boundary-aware reversible pseudonymization per run (`re.sub` with `\b` / identifier boundaries, ordered after `redact_text` without skipping unredacted domains/emails).
  - Fix `C14`: Replace naive entropy redaction with `detect-secrets` / structured gitleaks-style token patterns + allowlists so git SHAs (40-hex), UUIDs, and semver/IP-like version strings (`1.2.3.4`) are preserved.
- **Acceptance:** Fake API key in prompt is redacted before reaching mocked upstream; git SHAs & UUIDs survive intact; Class R payload routed to a free hosted provider raises `EgressFirewallViolation`; leaked canary triggers `CanaryLeakViolation` and audit event.

---

### Phase 1: Real Verification Swarm, Failure Ledger & Gate `G1`

#### `WP-11`: Real Phase Workers & Swarm-Worthiness Router (`H1, C15 hook, C16`)
- **Targets:** `bridge/deskmates_bridge/swarm/controller.py`, `rounds/phase_engine.py`, `rounds/estimator.py`, `scheduler/admission.py`
  - Replace all hardcoded proposals, low-severity critiques, and `0.90` identical ballots with real async `Gateway.call` invocations per seat using heterogeneous model families (`groq`, `openrouter`, `nvidia`, `gemini`, `ollama_local`).
  - Structure prompts with a byte-stable shared prefix (system + frame + facts) followed by persona suffix for prefix-cache friendliness.
  - Unify `RunEstimator` & `AdmissionController` on the same lane read-model; wire `Landing.tsx` estimates to `GET /api/swarm/estimate` instead of hardcoded constants.
  - Add Swarm-Worthiness Router (`light/trivial -> N=1`, `standard/deliberative/verify -> N=5..20`).
- **Acceptance:** Live/mocked-LLM tests show distinct proposals across seats, ballot changes alter tally winner, CI grep confirms zero canned deliberation strings.

#### `WP-12`: Embedding Clustering & Family-Exclusive Assignment (`C8, C9, P4`)
- **Targets:** `bridge/deskmates_bridge/swarm/rounds/cluster_local.py`, `assign.py`, `personas.py`
  - Upgrade clustering: optional `bge-small` (`sentence-transformers`) when `[ml]` installed, with clean NumPy TF-IDF cosine + silhouette check fallback (replacing pure-Python `O(V·n²)` loops); keep true singletons as separate options up to a cap instead of dumping all outliers into one bucket.
  - Upgrade critique assignment: min-cost bipartite matching (`scipy.optimize.linear_sum_assignment` with pure-Python fallback) enforcing load caps, **model-family exclusion** (no seat critiques proposals from its own model family), and seeded position randomization.
- **Acceptance:** Hypothesis property tests prove zero self-family critiques, bounded load per seat, and deterministic clustering/assignment for a fixed seed.

#### `WP-13`: Sandboxed Verification & Real Build Execution (`H2, H3, H4`)
- **Targets:** `bridge/deskmates_bridge/swarm/verify/pipeline.py`, `planner.py`, `agents/tester.py`, `critic.py`, `specialized.py`
  - Replace `lambda: True` default test runner with fail-closed `SandboxedTestRunner` (runs `pytest`/`vitest` in a scratch git worktree inside Docker `--network none` when Docker is running, or explicitly flagged local worktree runner in dev).
  - Implement real `verify_l0` (`ast.parse` for `.py`, `tsc`/parse check for TS/JS, `git apply --check` in scratch worktree).
  - Replace `# implemented` stub & `src/main.py`-only `TaskPlanner` with repo-map-aware cell planning and real Gateway coder agents producing unified diffs.
  - Add AST lint & test-integrity guard: reject generated tests containing trivial `assert True` or patches that delete existing assertions.
- **Acceptance:** Failing test causes `verify_l2` to fail; patch deleting an assertion or introducing syntax error is rejected.

#### `WP-14`: Pre-Mortem Swarm & Failure Ledger Calibration (`§9.2, C15`)
- **Targets:** `bridge/deskmates_bridge/swarm/rounds/phase_engine.py`, `store/repo.py`, new `bridge/deskmates_bridge/swarm/ledger.py`, `frontend/src/ui/PreMortemCard.tsx`
  - Ensure pre-mortem generates blind failure stories per persona, clusters & ranks by `severity × likelihood × detectability`, converts top failures into executable checks/constraints or explicit residual risks, and stores predictions in `failure_ledger` SQLite table.
  - Add CLI (`realgravity ledger resolve <prediction_id> --outcome materialized|false_alarm`) and Brier-score calibration updating per-persona/per-model `reliability_weight` (clamped `[0.5, 1.5]`).
- **Acceptance:** Resolving outcomes in `failure_ledger` deterministically updates `reliability_weight` in subsequent vote tallies.

#### `WP-15`: Mutation Gate, `N_eff` Meter & Adaptive Stopping (`§9.4, §9.5, §9.8`)
- **Targets:** `bridge/deskmates_bridge/swarm/verify/mutation.py`, `rounds/neff.py`, `rounds/tally.py`
  - Add mutation gate (`mutmut` when `[verify]` installed, plus lightweight Python AST mutant generator fallback so it runs fast with zero extra deps): quarantine LLM-generated tests that kill 0 mutants.
  - Implement `N_eff = N / (1 + (N - 1) * rho)` with bootstrap confidence interval; enforce 30-task minimum threshold (`"insufficient data"` badge below 30 tasks).
  - Add Bayesian/SPRT early-stopping guard to `VoteTallyEngine.can_decide_early`.
- **Acceptance:** Synthetic bad patch passing a weak `assert True`/tautology test is caught by mutant test; `N_eff` reports `"insufficient data"` for `<30` tasks and finite CI for `>=30` tasks.

#### `WP-16`: Staged Eval Harness & Gate `G1` (`P5, §12, §9.1, §9.17`)
- **Targets:** `backend/evals/tasks/*`, new `bridge/deskmates_bridge/evals/harness.py`, `CLAIMS.md`
  - Expand eval suite to 10+ realistic multi-file Python/TS tasks (with hidden verification tests + seeded mutation defects).
  - Implement resumable, budget-capped eval runner comparing 3 Stage-1 arms at tracked token cost (`CPVC`):
    - **Arm A:** Single strong model + tools
    - **Arm B:** Agentless localize → repair → validate pipeline
    - **Arm D/E:** Swarm (`N=5..10` heterogeneous) + Pre-mortem + Mutation gate
  - Compute `pass@1`, defect recall, false-alarm rate, `CPVC`, and bootstrap 95% CIs; output JSON + Markdown table for `CLAIMS.md` (labeled `preliminary` until ≥20 tasks).
- **Gate `G1` Decision Rule:** If Swarm beats single-model & Agentless baselines on defect recall at comparable cost (CI lower bound > 0), keep Verification Swarm as headline; otherwise pivot headline to **Governed Runtime + Assurance Case** while keeping verification tools.

---

### Assurance & PR Gate Layer (Included Scope: Light `WP-20` + `WP-21`)

#### `WP-20 (Light)`: Assurance Case Builder, ed25519 Attestations & UI Viewer (`§9.3, §9.12`)
- **Targets:** new `bridge/deskmates_bridge/swarm/assurance.py`, `backend/bin/realgravity.ps1` / Python CLI `realgravity verify`, `frontend/src/ui/AssuranceView.tsx`
  - Build machine-readable Assurance Case JSON + Markdown (`claims`, `evidence` [L0/L1/L2/mutation], `defeaters` [high/resolved critic objections], `residual_risks` [unconverted pre-mortem items]).
  - Sign each run step & final Assurance Case with ed25519 (`cryptography` library, local dev keypair stored outside repo or env-configured) and Merkle/hash-chain events in SQLite.
  - Implement `python -m deskmates_bridge.cli verify <bundle_or_run_id>` (exposed via `realgravity verify`).
  - Add **Assurance Case & Defeaters** panel in React UI (`ReportView.tsx` / `Workspace.tsx`) with one-click tamper-verification indicator.
- **Acceptance:** Tampering with 1 byte of an exported attestation/log causes `verify` to fail visibly with exact broken hash index.

#### `WP-21`: GitHub Action PR Gate (`§2.4, §9.16`)
- **Targets:** `.github/workflows/pr-gate.yml`, `bridge/deskmates_bridge/cli.py` (`pr-gate` subcommand)
  - Implement `realgravity pr-gate --diff <file> --out assurance.json --md comment.md` that runs the Verification Swarm (or single-model/Agentless if `G1` dictates) on a PR diff, generates the Assurance Case Markdown comment, and exits non-zero if unresolved high-severity defeaters exist.
  - Add `.github/workflows/pr-gate.yml` ready for public/test repos (runs free on GitHub Actions).
- **Acceptance:** Local test against a sample PR diff with an injected bug produces a PR comment with an unresolved high defeater and non-zero exit code; clean PR exits 0 with signed Assurance Case.

---

## 4. Verification & Execution Schedule

| Milestone | Packages | Gate Criteria |
| --- | --- | --- |
| **M1 (G0a)** | `WP-01, WP-02, WP-03, WP-04, WP-10` | Clean grep checks (no fakes/banned claims/hardcoded paths); `CLAIMS.md` + CI check pass; launcher/secret/escape tests pass with negative controls; veto tests pass |
| **M2 (G0b)** | `WP-05, WP-06, WP-07, WP-08, WP-09` | Contract test against real Python `:8000` server passes Zod + JSON Schema with 0 drops; WS reconnect has 0 gaps/dupes; Bearer auth 401 enforced; Gateway chaos test + Firewall Class R block pass |
| **M3 (G1)** | `WP-11, WP-12, WP-13, WP-14, WP-15, WP-16` | Real multi-provider swarm run completes; Hypothesis clustering/assignment tests pass; L0–L2 + mutation gate reject bad patches; Failure Ledger updates weights; 10-task Stage-1 eval completed and `G1` recorded in `CLAIMS.md` |
| **M4 (G2-Light)** | `WP-20 (Light), WP-21` | Signed JSON+MD Assurance Case generated & shown in UI; tamper test fails `realgravity verify`; `pr-gate` passes/blocks on sample PR diffs |
