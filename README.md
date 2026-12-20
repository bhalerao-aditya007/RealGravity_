# RealGravity

**A governed multi-agent engineering control plane, verification swarm, and real-time 3D workspace.**

RealGravity plans coding tasks, runs cross-model verification and pre-mortem reviews, executes patches inside isolated Git worktrees and sandboxed runners, opens GitHub pull requests with closed-loop CI fixes, signs Ed25519 assurance cases, and exposes the whole pipeline over REST, WebSockets, CLI, and a 12-tool MCP server. Every quantitative claim referenced with `[CLAIM:...]` is registered in [CLAIMS.md](CLAIMS.md) and checked in CI by [`scripts/check_claims.py`](scripts/check_claims.py).

[![Python 3.11+](https://img.shields.io/badge/Python-3.11+-3776ab?style=flat-square&logo=python&logoColor=white)](bridge/pyproject.toml)
[![React 18 + TypeScript](https://img.shields.io/badge/React_18-TypeScript_5.6-3178c6?style=flat-square&logo=react)](frontend/package.json)
[![Backend Tests](https://img.shields.io/badge/Backend_Tests-196_passed_(76%25_cov)-16a34a?style=flat-square)](docs/r5-evidence/RESULTS.md)
[![Frontend Tests](https://img.shields.io/badge/Frontend_Tests-53_passed-16a34a?style=flat-square)](docs/r5-evidence/RESULTS.md)
[![Lighthouse A11y](https://img.shields.io/badge/Mobile_Lighthouse_A11y-100%2F100-16a34a?style=flat-square)](docs/r5-evidence/RESULTS.md)
[![Models](https://img.shields.io/badge/Models-23_across_7_providers-1e3a5f?style=flat-square)](bridge/config/models.yaml)
[![MCP Tools](https://img.shields.io/badge/MCP-12_IDE_Tools-1e3a5f?style=flat-square)](bridge/deskmates_bridge/mcp_server.py)
[![License: MIT](https://img.shields.io/badge/License-MIT-475569?style=flat-square)](README.md)

---

## Phase-2 Requirements Completion Summary

| ID | Requirement | How We Completed It | Verification |
| --- | --- | --- | --- |
| **R1** | Benchmark mode on real coding tasks | Committed **63 tasks** (`42` easy, `12` hard, `5` decision, `4` safety) with isolated `hidden_tests.py`, tamper-evident `meter_proxy.py` (SHA-256 `calls.jsonl` + Ed25519 `SIGNATURE.json`), automated `git apply` + `pytest` checks, per-task pass/time/token metrics, and deterministic SQLite WAL 3D replay (`?run_id=`). | `verify_run.py` re-runs & matches patches cleanly; 63 tasks on disk |
| **R2** | Measured benefit of multi-agent protocol | Compared `A0`, `A1`, `A2`, `A-bash`, `E-noPM`, `E3`, `E3-het`, and `E2-het-fast` at fixed seed `42` and matched budgets. Cross-family `E3-het` (`3B+3B`) hit **`3/5` (60%, `20/23` hidden)** vs `550B A2` **`1/5` (`14/23`)** with `0` losses; `v7 E2-het-fast` reached **`4.77×` lower CPVC** (`29,675` tok/win); `E3` assurance cut false approvals to **`0/16` (`0%`)** vs `A2` `4/13` (`30.8%`). | [`bench/RESEARCH_TABLES.md`](bench/RESEARCH_TABLES.md), [`bench/FINAL_REPORT.md`](bench/FINAL_REPORT.md) |
| **R3** | Git hosting integration with pull requests | Built full GitHub integration (`integrations/github/`): App JWT & PAT auth, idempotent branch push (`agent/<run_id>`) & PR creation with anchored `Audit-Head`, ETag `304` polling, auto-poll CI log tail in `PrCiPanel.tsx`, 3-tier HTTP `429` backoff + retries, `<ci_log>` untrusted fence, and up to 3 automated CI-fix rounds. | 4 pytest suites in `bridge/tests/github/`; live PR/CI UI |
| **R4** | RBAC & host/repo/token protection | Added Firebase RS256 JWKS auth (instant SQLite revocation via `users.disabled`), 3-role RBAC matrix (`developer`, `reviewer`, `admin` returning `403`), `slowapi` rate limiting (`429` + `Retry-After`), SHA-256 `AuditChain` with secret redaction, and single-choke-point path/shell sandboxing blocking **34 escape attempts** (16 file + symlink + write + 16 shell). | 4 pytest suites in `bridge/tests/security/`; `security_check.py` PASS |
| **R5** | Telugu & Hindi + accessible web UI | Added `i18next` across **`en`, `te`, `hi`** (**10 namespaces, 548 keys, 30 files**), live language switcher, 5-channel alerts (icon + shape + color + Web Audio buzzer + `te-IN`/`hi-IN` Web Speech), `360×640` 2D agent-list default with opt-in 3D, and a 5-step replayable onboarding tour (`?tour=1`). | **`i18n:check` PASS**, `24/24` mobile, `12/12` axe, **Lighthouse A11y `100`** |
| **NFR** | Performance, tests & one-command setup | Passed `NFR-HTTP-20C` (**20 concurrent clients, `p95 = 143.20 ms < 500 ms`, `RSS = 68.82 MB < 300 MB`, `0` errors**), `12/12` synthetic `NFR-P1..P13`, **`196` backend tests (`76%` cov) + `53` Vitest tests**, Playwright E2E, and one-command startup (`start-all.ps1` / Docker Compose). | [`bench/results/nfr/`](bench/results/nfr/), [`docs/r5-evidence/RESULTS.md`](docs/r5-evidence/RESULTS.md) |

---

## What Makes RealGravity Different

- **Single control-plane boundary, zero LLM self-grading:** Command risk (`risk.ts`), path containment (`sandbox.py`), declarative policy rules (`policies.yaml`), L0–L2 verification, RBAC checks, and Ed25519 signing all run as deterministic code outside the model and fail closed.
- **Selective swarm routing instead of brute-force agent loops:** A multi-factor complexity and entropy router (`gateway/complexity.py`) sends simple edits to a single fast model behind a data-class-partitioned `SemanticCache` (`[CLAIM:CLM-08]`), reserving the 7-phase cross-family Verification Swarm for risky, multi-file, or security-sensitive changes.
- **Anti-sycophancy deliberation:** Blind Gary Klein Pre-Mortem failure stories (`S×L×D`), TF-IDF/embedding clustering (`τ = 0.55`) with an Outlier Tray preserving minority dissent, bipartite non-self-family critique assignment, hardened Borda voting with 2-family vetoes (`[CLAIM:CLM-02]`), and Brier-calibrated `failure_ledger` reliability weights.
- **Anti-cheating verification + cryptographic provenance:** Every patch runs through L0 (AST/scope/`git apply --check`), L1 (secret scan + blocks `assert True` and deleted assertions), L2 (`SandboxedTestRunner` with env scrubbing/rlimits or optional Docker), an AST mutation gate (`_SingleMutator`) that quarantines tests killing 0 mutants, and an Ed25519 hash-chained `AssuranceCase` (`Claim → Evidence → Defeater → Residual Risk`) (`[CLAIM:CLM-06]`).
- **Carrier-style gateway & visual rate-limit backoff:** Token-bucket RPM + rolling 60s TPM window, 4-level priority queue with 30s starvation aging, TCP-style AIMD backoff (`×0.5` on `429`, additive recovery on `200`), per-model circuit breakers, `ollama_local` edge fallback (`[CLAIM:CLM-01]`), and live `agent.cooldown_start` events that send 3D agents to the break area while their lane cools down.
- **Mandatory egress firewall:** Every outbound prompt passes `EgressFirewall` inside `Gateway.call()`—enforcing `Class P` (public/synthetic) vs `Class R` (private/no-train), `TrustRegistry`, secret redaction (`H > 4.2` preserving SHAs/UUIDs/semver), reversible token-boundary pseudonymization (`<HOST_i>`, `<EMAIL_i>`), 128-bit canary leak traps, and the `GATEWAY_DISABLE_HOSTED=1` air-gap switch (`[CLAIM:CLM-03]`).
- **Works inside any IDE or browser:** Exposes 12 tools + `realgravity://3d-view/{run_id}` over MCP (`stdio` or `/mcp/`) (`[CLAIM:CLM-10]`) so developers stay in Cursor, Antigravity, VS Code, Windsurf, Cline, or Zed, while the procedural 3D Office and Swarm Hall open on demand for inspection and replay (`LIVE | REPLAY | SIMULATION` badges).

---

## System Architecture

```mermaid
flowchart TB
    subgraph P1["Plane 1 — Clients, Auth & Observers"]
        IDE["Any IDE via MCP<br/>(Cursor · Antigravity · VS Code · Windsurf)"]
        UI["Web & 3D Mission Control (:5173)<br/>React 18 · Three.js · en/te/hi · 360px Mobile"]
        CLI["CLI & GitHub Actions<br/>realgravity verify · pr-gate · ledger"]
        AUTH["Firebase Auth (RS256 JWKS)<br/>Roles: developer · reviewer · admin"]
    end

    subgraph P2["Plane 2 — Python FastAPI Control Plane (:8000) · Single Source of Truth"]
        API["REST /api/* · WS /ws/events (since_seq) · /mcp/<br/>RBAC (403) · slowapi (429) · Zod/Pydantic Contract"]
        ENG["Dual Execution Engines<br/>OfficeRunner (Triage + 4 Wings) · SwarmController (7 Phases)"]
        SUP["L1 Zero-Token Watchdogs · L2 Arbiter<br/>Kahn DAG Plan Review · FailureLedger (Brier)"]
        STORE["SQLite WAL Async Writer (REALGRAVITY_DB_PATH)<br/>run_events · SHA-256 AuditChain · Ed25519 Attestations"]
        GW["Gateway.call() Single Choke Point<br/>Complexity Router · Partitioned SemanticCache · 85% Guard<br/>Priority Heap · AIMD · CircuitBreaker · SchemaGuard"]
        FW["Mandatory EgressFirewall (Fail-Closed)<br/>Class P/R · TrustRegistry · policies.yaml<br/>H>4.2 Redact · Pseudonymize · 128-bit Canaries"]
    end

    subgraph P3["Plane 3 — Execution Sandboxes, Plugins & Model Mesh"]
        WT["Isolated Git Worktrees (agent/&lt;run_id&gt;)<br/>sandbox.py · shell_policy.py · L0–L2 · AST Mutation Gate"]
        PLUG["OpenCode CLI + 6 TypeScript Plugins<br/>risk.ts · 5-Tier Context · audit · limits · searxng"]
        GH["GitHub REST API & Actions<br/>App/PAT · ETag 304 · 429 Backoff · CI Log Loop"]
        DOCKER["Optional Hardened Docker Stack<br/>read_only · cap_drop: ALL · llmproxy · Squid · SearXNG"]
        MODELS["23-Model Mesh Across 7 Providers<br/>Groq · Google AI Studio · NVIDIA NIM · OpenRouter<br/>nvidia_openrouter · OpenCode Go · Local Ollama"]
    end

    IDE <-->|"stdio / Streamable HTTP /mcp/"| API
    UI <-->|"REST / WS (events.schema.json)"| API
    AUTH -->|"Bearer JWT"| API
    CLI --> API
    API --> ENG
    ENG --> SUP
    ENG --> STORE
    ENG --> WT
    ENG --> GH
    ENG --> GW
    PLUG -->|"/internal/* hooks"| API
    WT -.->|"REALGRAVITY_DOCKER_SANDBOX=1"| DOCKER
    GW --> FW
    FW -->|"Allowed providers (key-gated failover)"| MODELS
```

---

## Complete User Flow

```mermaid
flowchart TD
    Start(["User opens Web UI (:5173), IDE MCP, or CLI"]) --> Lang["Select Language (en / te / hi) & Optional 5-Step Tour"]
    Lang --> Login["Sign in via Firebase Auth / Bearer Token<br/>Backend verifies RS256 JWT & loads SQLite RBAC role"]
    Login --> Submit["Submit Task / Goal / Repo<br/>Choose Mode: LIVE · REPLAY · SIMULATION<br/>& Profile: strict · assist · turbo"]
    Submit --> ModeCheck{"Mode?"}

    ModeCheck -->|"REPLAY"| Replay["Attach ?run_id=&lt;id&gt; to SQLite WAL<br/>Stream persisted events (0 LLM calls)<br/>Inspect DAG, Diffs, Assurance & Audio Cues"]
    ModeCheck -->|"LIVE"| Triage["Complexity & Entropy Router<br/>Low (&lt;0.30): Office / Fast N=1<br/>High (&ge;0.65): Verification Swarm"]

    Triage --> Office["OfficeRunner<br/>Diya triage → DAG → 4-wing team<br/>QA gate → Principal Critic T3"]
    Triage --> Swarm["7-Phase Swarm<br/>Frame → Blind Pre-Mortem → Diverge → Cluster (τ=0.55)<br/>→ Cross-Family Critique → Borda Vote → execution_brief"]

    Office --> PlanGate["Human-in-the-Loop Gates<br/>PlanReview (Kahn DAG edit/rewire)<br/>PermissionPanel (critical/high double-tap)"]
    Swarm --> PlanGate

    PlanGate --> Call["Every LLM Call → Gateway.call()<br/>SemanticCache → EgressFirewall → AIMD Lane<br/>→ CircuitBreaker / Failover / Ollama Edge"]
    Call --> Exec["Execute in Isolated Git Worktree<br/>sandbox.py + shell_policy.py (34 escapes blocked)"]
    Exec --> Verify["Verify Patch: L0 Static → L1 Test Integrity<br/>→ L2 Sandboxed Tests → AST Mutation Gate"]

    Verify -->|"Fails check"| Rework["Targeted Rework Loop<br/>(feeds real pytest/error traceback back)"]
    Rework --> Call
    Verify -->|"Passes"| Sign["Seal SHA-256 Step Chain<br/>+ Ed25519 Assurance Case (JSON/MD)"]

    Sign --> PR{"Push to GitHub?"}
    PR -->|"Yes (developer: pr:open:own)"| GHPipe["Push agent/&lt;run_id&gt; → Open PR w/ Audit-Head<br/>Auto-poll Actions CI (ETag 304 + 429 backoff)"]
    GHPipe -->|"CI fails"| CIFix["Fetch log tail inside &lt;ci_log&gt; fence<br/>Validate fix (no .github/, L0/L1) → Re-push (≤3 rounds)"]
    CIFix --> GHPipe
    GHPipe -->|"CI green"| Merge["Reviewer / Admin Merge (pr:merge RBAC)<br/>or 1-Click Local Apply / Rollback"]
    PR -->|"Local only"| Merge
    Merge --> Done(["Final Report · PDF/ZIP Export · Spoken Summary (en/te/hi)<br/>Tamper-Evident Audit Log & Replayable 3D/2D Tape"])
```

---

## Dual Execution Modes & Verification Swarm Protocol

1. **Office Mode (`bridge/deskmates_bridge/office/runner.py`):** Two-stage triage sizing (`bridge/config/triage.yaml`), Manager **Diya**, and 6 Department Leads (**Aanya** Backend, **Kabir** Frontend, **Maya** Research, **Kavya** QA, **Dev** Data, **Tara** Content) executing an acyclic task DAG in isolated worktrees with QA and Principal Critic T3 review loops.
2. **Verification Swarm Mode (`bridge/deskmates_bridge/swarm/`):**
   1. **Frame:** Builds goal, constraints, and rubric with a byte-stable `SHARED_CONTEXT_V1` prefix for KV caching.
   2. **Blind Pre-Mortem:** Personas propose failure stories scored `S×L×D`; persisted to SQLite `failure_ledger`.
   3. **Blind Diverge:** Independent candidate solutions generated via jittered `WaveDispatcher`.
   4. **Cluster:** `bge-small` (if `[ml]` installed) or NumPy TF-IDF agglomerative clustering (`τ = 0.55`, `k_max = 8`) with minority dissent preserved in the **Outlier Tray**.
   5. **Family-Exclusive Critique:** Bipartite solver guarantees no model family critiques its own proposals.
   6. **Hardened Borda Vote:** Anonymized ballots weighted by Brier `reliability_weight` (`[0.5, 1.5]`), early-stop margin check, and 2-family veto requiring an active high-severity objection ID (`[CLAIM:CLM-02]`).
   7. **Synthesize & Verify:** Compiles `execution_brief` into coder/tester contracts, gates with L0–L2 + AST Mutation Gate, and signs an Ed25519 `AssuranceCase`.

---

## How to Set Up and Run the Project

### Prerequisites

- **Python 3.11+** (use an isolated virtualenv in `bridge/.venv`)
- **Node.js 20+** and **npm**
- **Git** (clone with `-c core.autocrlf=false` on Windows so LF hashes inside `bench/results/*/FILES.sha256` match byte-for-byte)
- **At least one LLM provider API key** in `.env`, **or** a local [Ollama](https://ollama.com) server (`GATEWAY_DISABLE_HOSTED=1`)

### Step 1 — Clone & Create `.env`

```bash
git clone -c core.autocrlf=false https://github.com/bhalerao-aditya007/RealGravity_.git
cd RealGravity_
cp .env.example .env
```

### Step 2 — Configure API Keys (Multiple Model Providers)

RealGravity does **not** lock into one vendor. It configures **23 models across 7 providers** in [`bridge/config/models.yaml`](bridge/config/models.yaml) and **9 role alias failover chains** (`triage`, `manager`, `manager_escalation`, `lead`, `code`, `fast`, `research`, `qa`, `text`).

- **You only need at least one provider key to run**—any provider whose key is empty in `.env` is skipped automatically during failover.
- **For full multi-family swarm verification (`R2`), configure keys for 2+ distinct providers/families** (for example `NVIDIA_API_KEY` + `GROQ_API_KEY`, or `GEMINI_API_KEY` + `OPENROUTER_API_KEY`). That lets critics and testers come from a different model family than the coder.
- **Never commit `.env` or paste real keys into configs.** All keys are read strictly from environment variables.

| Env Variable | Provider | Required? | Role / Usage |
| --- | --- | :---: | --- |
| `GROQ_API_KEY` | Groq LPU | Recommended | Primary `code` (`openai/gpt-oss-120b`), fast `qwen3.8-27b` & `gpt-oss-20b` (8k eff. context) |
| `GEMINI_API_KEY` *(or `GOOGLE_AI_STUDIO_API_KEY`)* | Google AI Studio | Recommended | Primary `triage`, `manager`, `lead`, `fast`, `research`, `qa`, `text` (`gemini-3.1-flash-lite`, `gemini-3-flash-preview`, 128k) |
| `NVIDIA_API_KEY` | NVIDIA NIM | Recommended | `qwen4-35b-a3b`, `nemotron-3.5-lightning-30b-a3b`, `nemotron-3-ultra-550b-a55b` (`30 RPM / burst 3 / conc 2` cap) |
| `OPENROUTER_API_KEY` | OpenRouter | Optional | `openai/gpt-oss-120b`, `anthropic/claude-haiku-4.5`, `:free` Gemma & Nemotron fallbacks |
| `OPENROUTER_NVIDIA_API_KEY` | NVIDIA via OpenRouter | Optional | Separate OpenRouter key mapped to `nvidia_openrouter` (`nemotron-3.5-super-vl:free`, etc.) |
| `GO_API_KEY` | OpenCode Go | Optional | `deepseek-v4-flash`, `deepseek-v4-pro`, `glm-5.3-flash` |
| `OLLAMA_BASE_URL` + `GATEWAY_DISABLE_HOSTED=1` | Local Ollama | Optional | Offline / air-gap mode; blocks all hosted providers (default URL `http://127.0.0.1:11434/v1`) |
| `FIREBASE_PROJECT_ID` / `VITE_FIREBASE_*` | Firebase Auth | For R4 login | RS256 JWKS JWT verification & role-based sign-in (`developer`, `reviewer`, `admin`) |
| `GITHUB_TOKEN` *(or `GITHUB_APP_ID` + installation ID + key)* | GitHub REST API | For R3 PR/CI | Branch push, PR creation & CI polling (routes degrade cleanly to `503` if unset) |
| `BRIDGE_TOKEN` / `VITE_BRIDGE_TOKEN` | Control Plane | Yes | Bearer auth between frontend and FastAPI (`change-me-dev-token` for local dev only) |
| `VITE_USE_MOCK` | Frontend | Yes | `false` for `LIVE`/`REPLAY` against `:8000`; `true` for in-browser `SIMULATION` |
| `REALGRAVITY_DB_PATH` | SQLite WAL | Optional | Override DB path to replay saved benchmark event tapes |
| `REALGRAVITY_DOCKER_SANDBOX` | Docker L2 | Optional | Set `1` to force `--network none` container execution in `SandboxedTestRunner` |

Validate your configured model registry at any time:

```bash
bridge/.venv/Scripts/python scripts/verify_models.py
# Add --check-live to query provider /models endpoints with your keys
```

### Step 3 — Install Dependencies

**Windows (PowerShell):**
```powershell
python -m venv bridge/.venv
bridge\.venv\Scripts\pip install -e "./bridge[dev]"
npm --prefix frontend ci --no-audit --no-fund
```

**Linux / macOS:**
```bash
python3 -m venv bridge/.venv
source bridge/.venv/bin/activate
pip install -e "./bridge[dev]"
npm --prefix frontend ci --no-audit --no-fund
```

### Step 4 — Run the Project (One Command)

**Option A — Native launch (starts FastAPI `:8000` + Vite UI `:5173`):**
```powershell
.\scripts\start-all.ps1
```
Open `http://localhost:5173` (or `http://localhost:5173/?tour=1&lng=te` for Telugu + onboarding tour).

**Option B — Hardened 6-service Docker Compose stack (`agent`, `llmproxy`, `egress`, `searxng`, `bridge`, `frontend`):**
```bash
docker compose -f backend/docker/docker-compose.yml up --build
```
The `agent` container runs `read_only: true`, `cap_drop: ALL`, `no-new-privileges`, and holds **zero API keys**—keys are injected exclusively by Nginx `llmproxy`, and LLM domains are removed from Squid's `allowlist.txt`.

**Option C — Manual two-terminal launch:**
```bash
# Terminal 1 — Control Plane (:8000)
cd bridge && .venv/Scripts/python -m uvicorn deskmates_bridge.main:app --host 127.0.0.1 --port 8000
# Terminal 2 — Frontend (:5173)
cd frontend && npm run dev
```

**Option D — Replay a saved benchmark run (zero LLM calls):**
```powershell
.\scripts\start-all.ps1 -LatestReplay
# Then open http://localhost:5173/?run_id=<run_id>
```

---

## Verification, Benchmarks & Evaluation Commands

All commands run from the repo root.

### 1. Offline Gates (Zero API Keys, < 15 Seconds)

```powershell
bridge\.venv\Scripts\python scripts/check_claims.py
bridge\.venv\Scripts\python scripts/verify_models.py
bridge\.venv\Scripts\python scripts/security_check.py
npm --prefix frontend run i18n:check
```

### 2. Full Automated Test Suites & Coverage

```powershell
# Backend (196 passed, 1 skipped, 0 failed — 76% coverage across 10,496 statements)
bridge\.venv\Scripts\pytest bridge/tests --cov=deskmates_bridge --cov-report=term-missing

# Targeted R3 GitHub PR/CI & R4 Security (34 sandbox/shell escape checks)
bridge\.venv\Scripts\pytest bridge/tests/github bridge/tests/security -v

# Frontend unit/integration (10/10 files, 53/53 passed) + TypeScript check
npm --prefix frontend run check

# R5 Playwright E2E (360×640 & 320×568 overflow, axe-core, i18n, onboarding) + Lighthouse CI
npx --prefix frontend playwright install chromium
npm --prefix frontend run test:e2e
npm --prefix frontend run lighthouse
```

### 3. Tamper-Evident Benchmarks (R1 / R2) & Performance (NFR)

```powershell
# Validate hidden-test isolation (reference passes, stub fails)
bridge\.venv\Scripts\python bench/tools/validate_task.py --suite decision

# Independently verify committed v7 runs (SHA-256 chain, Ed25519 sig, report re-derive, fresh pytest re-run)
bridge\.venv\Scripts\python bench/tools/verify_run.py bench/results/decision_v7_550b_e2fast
bridge\.venv\Scripts\python bench/tools/verify_run.py bench/results/decision_v7_e2_het_fast
bridge\.venv\Scripts\python bench/tools/verify_run.py bench/results/decision_v7_fast_bash

# Re-run sycophancy audit & rebuild tables from raw logs
bridge\.venv\Scripts\python bench/analysis/sycophancy.py
bridge\.venv\Scripts\python bench/analysis/research_tables.py

# Performance suites (NFR-HTTP-20C & NFR-P1..P13)
bridge\.venv\Scripts\python bench/perf/test_live_http_nfr.py
.\bench.ps1 perf
```

### 4. Latest Verified Benchmark & Audit Highlights

- **Decision suite (`dec-01..05`, 23 hidden tests, seed `42`):** `E3-het` (`Qwen4-35B-A3B` + `Nemotron-3.5-Lightning`, `3B+3B` active) achieved **`3/5` (`60.0%`) pass@1** and **`20/23` (`87.0%`) hidden tests**, outperforming `nemotron-3-ultra-550b A2` (`1/5`, `14/23`) at **`2.1×` lower CPVC** (`67,806` vs `141,571`) and **`2.7×` faster wall time**.
- **`v7 E2-het-fast` (`SUT 36e5bf1`):** On `nemotron-3-ultra-550b`, doubled pass@1 vs `A2` (`2/5` vs `1/5`), cut tokens **`58.1%`** (`59,350` vs `141,571`), and lowered CPVC **`4.77×`** (`29,675` tok/win).
- **Verifier calibration & sycophancy:** Pooled `E3` assurance recorded **`0/16` (`0.0%`) false approvals** on failing patches (vs `A2` self-review `4/13 = 30.8%`), and `E3-het` achieved **`0.8333` Balanced Accuracy / `0.0000` FAR**.
- **Gate `G1` starter suite (`[CLAIM:CLM-07]`):** On 10 easy tasks, `Arm A` scored `10/10` (`413` CPVC), `Arm B` `9/10` (`568.78` CPVC; missed `task-04-multi-file-refactor`), and `Arm E` `10/10` (`12,506.5` CPVC)—driving the selective complexity router and semantic cache pivot.
- **R5 mobile & accessibility (`44196ca`):** **`548` keys across `en`/`te`/`hi`**, **`24/24`** mobile overflow tests passed, **`12/12`** axe-core routes passed (`0` serious/critical violations), and **`12/12`** mobile `360×640` Lighthouse audits scored **`A11y = 100`**, **`Best Practices = 100`**, **`SEO = 90`**.
- **NFR load & speed:** `NFR-HTTP-20C` passed with `20/20` OK, **`added_p95 = 143.20 ms` (`< 500 ms`)**, **`RSS = 68.82 MB` (`< 300 MB`)**; `NFR-P1..P13` passed `12/12` (`p95 = 0.643 ms`, `4,604 evt/s` SQLite WAL write, `72.7 ms` 5,000-event replay, `0` cross-partition cache leaks).

Full tables, raw artifacts, and scope notes live in [`bench/RESEARCH_TABLES.md`](bench/RESEARCH_TABLES.md), [`bench/FINAL_REPORT.md`](bench/FINAL_REPORT.md), [`bench/DEVIATIONS.md`](bench/DEVIATIONS.md), [`docs/r5-evidence/RESULTS.md`](docs/r5-evidence/RESULTS.md), and [`CLAIMS.md`](CLAIMS.md).

---

## Universal MCP Server & Verification CLI

Connect any MCP-compatible IDE over `stdio` or Streamable HTTP (`http://127.0.0.1:8000/mcp/`) (`[CLAIM:CLM-10]`):

```json
{
  "mcpServers": {
    "realgravity": {
      "command": "bridge/.venv/Scripts/python.exe",
      "args": ["-m", "deskmates_bridge.mcp_server"],
      "env": { "REALGRAVITY_HEADLESS": "1" }
    }
  }
}
```

**12 tools:** `realgravity_run_task` · `realgravity_run_swarm` · `realgravity_premortem` · `realgravity_plan_action` · `realgravity_steer` · `realgravity_permission_respond` · `realgravity_apply_changes` · `realgravity_rollback` · `realgravity_pr_gate` · `realgravity_verify_assurance` · `realgravity_gateway_status` · `realgravity_open_3d_view`  
**Resource:** `realgravity://3d-view/{run_id}`

**CLI (`bridge/deskmates_bridge/cli.py`):**
```bash
realgravity verify --bundle assurance.json
realgravity pr-gate --diff patch.diff --out assurance.json --md summary.md
realgravity ledger resolve --db bridge/data/realgravity.db --prediction-id <id> --outcome materialized
```

---

## Languages & Accessibility (R5)

Supports **English (`en`)**, **Telugu (`te`)**, and **Hindi (`hi`)** with self-hosted `@fontsource` fonts, `360×640` mobile layout (2D agent list default + opt-in lazy 3D toggle), WCAG AA accent contrast (`#c4411b`, `5.10:1` on white), multimodal alerts (icon + shape + color + Web Audio buzzer + `te-IN`/`hi-IN` Web Speech cues), and a 5-step replayable onboarding tour (`?tour=1`). See [`docs/I18N.md`](docs/I18N.md), [`docs/R5_DEMO.md`](docs/R5_DEMO.md), and [`docs/R5_REPORT.md`](docs/R5_REPORT.md).

---

## Repository Layout

| Path | Responsibility |
| --- | --- |
| `bridge/deskmates_bridge/main.py` & `swarm/` | FastAPI control plane (`:8000`), SQLite WAL store, 7-phase swarm, Pre-Mortem, clustering, critique assignment, Borda tally, watchdogs, L0–L2 + AST mutation gate, Ed25519 `AssuranceCase` |
| `bridge/deskmates_bridge/gateway/` | `ModelRouter`, complexity scoring, partitioned `SemanticCache`, `ProviderLane`, AIMD, `CircuitBreaker`, `SchemaGuard`, pooled SSE upstream |
| `bridge/deskmates_bridge/integrations/github/` | GitHub App/PAT auth, ETag `304` + 429 backoff client, remote staging, CI poll/log tail, `<ci_log>` fixer loop |
| `bridge/deskmates_bridge/security/` | Firebase RS256 JWKS verifier, 3-role RBAC, `slowapi` rate limiter, SHA-256 `AuditChain`, `sandbox.py` & `shell_policy.py` |
| `bridge/deskmates_bridge/office/` | Deskmates Office runner (2-stage triage, DAG execution, git worktrees, QA & Principal Critic T3) |
| `bridge/deskmates_bridge/swarm/privacy/` | Fail-closed `EgressFirewall`, `TrustRegistry`, `PolicyEngine`, redaction, pseudonymization, 128-bit canary traps |
| `bridge/deskmates_bridge/{mcp_server,cli}.py` | 12-tool Universal MCP server (`stdio` + `/mcp/`) and `realgravity` verification/PR-gate CLI |
| `bridge/config/` | Declarative YAML config (`models.yaml`, `providers.yaml`, `policies.yaml`, `personas.yaml`, `swarm.yaml`, `triage.yaml`) |
| `bench/` | `meter_proxy.py`, `validate_task.py`, `verify_run.py`, `sycophancy.py`, `research_tables.py`, `perf/`, `RESEARCH_TABLES.md`, `FINAL_REPORT.md` |
| `backend/` | Terminal CLI (`realgravity*`), 6-service Docker Compose stack (`llmproxy`, Squid, SearXNG), 6 TS OpenCode plugins, 63 benchmark tasks (`backend/evals/tasks/`) |
| `frontend/` | React 18 / Three.js 3D Office & Swarm Hall, Firebase Auth UI, `PrCiPanel`, `AlertCenter`, `MobileAgentList`, `OnboardingTour`, 30 `en`/`te`/`hi` locale files, Vitest & Playwright/LHCI tests |
| `schema/events.schema.json` | Canonical event contract shared by Python Pydantic & TypeScript Zod |
| `scripts/` | `start-all.ps1`, `run-realgravity.ps1`, `check_claims.py`, `verify_models.py`, `security_check.py` |
| `docs/` & `CLAIMS.md` | R5 i18n/A11y/Lighthouse evidence (`docs/r5-evidence/RESULTS.md`), measured claims registry, `IMPLEMENTATION_PLAN.md` |

---

## Team

- **Aditya Pravin Bhalerao** — IIIT Nagpur
- **Atharv Ram Deshmukh** — IIIT Nagpur
- **P. Deepmala** — Rashtriya Raksha University
- **Bhumika Bharti** — Rashtriya Raksha University

Team `slayers` (`HWA26-QF66`) · Seat 19 · Hall 2.1 · Repository: <https://github.com/bhalerao-aditya007/RealGravity_>
