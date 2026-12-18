<!-- Badges -->
<p align="center">
  <a href="#"><img src="https://img.shields.io/badge/RealGravity-v0.2.0-7b2ff7?style=for-the-badge&logo=rocket&logoColor=white" alt="RealGravity v0.2.0"></a>
  <a href="#"><img src="https://img.shields.io/badge/Control_Plane-Python_FastAPI-009688?style=for-the-badge&logo=fastapi&logoColor=white" alt="Python FastAPI Control Plane"></a>
  <a href="#"><img src="https://img.shields.io/badge/3D_Mission_Control-Three.js_WebGL-000000?style=for-the-badge&logo=threedotjs&logoColor=white" alt="Three.js WebGL"></a>
  <a href="#"><img src="https://img.shields.io/badge/Dual_Engine-Office_%26_Verification_Swarm-00d4ff?style=for-the-badge" alt="Dual Engine"></a>
  <a href="#"><img src="https://img.shields.io/badge/Assurance-Ed25519_%2B_L0--L2_%2B_Mutation-f59e0b?style=for-the-badge" alt="Ed25519 Assurance"></a>
  <a href="#"><img src="https://img.shields.io/badge/License-MIT-ff7518?style=for-the-badge" alt="MIT License"></a>
</p>

<p align="center">
  <a href="#"><img src="https://img.shields.io/badge/React-18.3-61dafb?style=flat-square&logo=react" alt="React 18.3"></a>
  <a href="#"><img src="https://img.shields.io/badge/TypeScript-5.6-3178c6?style=flat-square&logo=typescript&logoColor=white" alt="TypeScript 5.6"></a>
  <a href="#"><img src="https://img.shields.io/badge/Three.js-0.169-000000?style=flat-square&logo=threedotjs&logoColor=white" alt="Three.js 0.169"></a>
  <a href="#"><img src="https://img.shields.io/badge/Python-3.11+-3776ab?style=flat-square&logo=python&logoColor=white" alt="Python 3.11+"></a>
  <a href="#"><img src="https://img.shields.io/badge/MCP-12_IDE_Tools-6e56cf?style=flat-square" alt="MCP 12 IDE Tools"></a>
  <a href="#"><img src="https://img.shields.io/badge/Models-14_Open--Weight_Across_6_Providers-34d399?style=flat-square" alt="14 Open-Weight Models"></a>
</p>

---

# RealGravity

### A governed multi-agent Verification Swarm, Assurance Control Plane, and 3D Mission Control that plans, cross-examines architectures, verifies patches in isolated worktrees/sandboxes, signs Ed25519 assurance cases, and exposes everything over REST, WebSockets, CLI, and MCP.

All measured engineering, security, and benchmark claims in this document are tracked in [CLAIMS.md](CLAIMS.md) and enforced in CI by [`scripts/check_claims.py`](scripts/check_claims.py).

---

## ⚡ Core Highlights

- **Unified Python Control Plane (`:8000`):** A single FastAPI server (`bridge/deskmates_bridge/main.py`) runs both **Deskmates Office Mode** and **Verification Swarm Mode**, backed by SQLite WAL event persistence, Bearer token auth, strict CORS, OpenAI-compatible `/v1/chat/completions`, and mounted Streamable HTTP `/mcp/` (`[CLAIM:CLM-04]`, `[CLAIM:CLM-10]`).
- **Honest `LIVE | REPLAY | SIMULATION` Modes:** Every stream and UI screen displays an explicit mode badge. The Node/TS `frontend/tools/mock-bridge/` is strictly frozen for `SIMULATION` mode only; all `LIVE` execution runs on Python `:8000`.
- **Verification Swarm + Pre-Mortem + Failure Ledger:** Runs `Frame -> Pre-Mortem -> Diverge -> Cluster -> Critique -> Vote -> Synthesize` with model-family-exclusive bipartite critique assignment, hardened Borda voting & veto rules (`[CLAIM:CLM-02]`), SPRT/margin early stopping, Brier-score `reliability_weight` calibration (`failure_ledger`), and `N_eff` effective-sample-size estimation.
- **L0–L2 Verification + AST Mutation Gate:** Every candidate patch must pass `L0` (AST syntax + write-set scope + `git apply --check`), `L1` (secret scan + test-integrity guard blocking trivial `assert True` or deleted assertions), `L2` (fail-closed `SandboxedTestRunner` in scratch git worktrees or `--network none` Docker), and a mutation gate that quarantines tests killing `0` mutants.
- **Cryptographic Assurance Cases & PR Gate (`[CLAIM:CLM-06]`):** Produces Claim → Evidence → Defeater → Residual Risk bundles with SHA-256 step hash chains and Ed25519 signatures, inspectable in the UI (`AssuranceView`) or verified offline via `realgravity verify` and `realgravity pr-gate`.
- **Hardened LLM Gateway + Mandatory Egress Firewall (`[CLAIM:CLM-01]`, `[CLAIM:CLM-03]`, `[CLAIM:CLM-08]`):** Every outbound LLM payload passes through `Gateway.call()`: complexity routing, `Class P / R` partitioned semantic caching, `EgressFirewall` (provider trust registry, declarative `policies.yaml`, redaction, token-boundary pseudonymization, canary leak detection), token-bucket RPM + sliding TPM + priority aging queues, TCP-style AIMD rate scaling (`×0.5` on `429`, `+0.08` on success), `CircuitBreaker`, and `ollama_local` edge fallback.
- **Visual Rate-Limit Backoff (Coffee Breaks):** When a provider lane hits a `429` or wait ETA ≥ `2.0s`, the Gateway emits `agent.cooldown_start` (`kind: "coffee"`) so the 3D agent physically walks to the pantry/break area while the AIMD lane cools down, then returns when ready.
- **Universal IDE Integration via MCP (`[CLAIM:CLM-10]`):** Connects VS Code, Cursor, Windsurf, Antigravity, Cline, or Zed directly to `deskmates_bridge.mcp_server` (`stdio` or `/mcp/`), exposing **12 IDE tools** and the `realgravity://3d-view/{run_id}` resource for on-demand 3D floor attachment (`?run_id=<id>`).
- **Replayable Event Contract (`schema/events.schema.json`):** Per-run monotonic `seq` numbers persisted in SQLite WAL allow WebSocket clients (`/ws/events?run_id=&since_seq=`) to reconnect mid-run with zero gaps and zero duplicates (`[CLAIM:CLM-04]`). Frontend messages are strictly Zod-validated.
- **Exportable Reports & Git Worktree Control:** One-click PDF report export (`jsPDF`), deliverable ZIP download (`JSZip`), and Git branch `merge` / `discard` controls for `agent/<run_id>` worktree changes.

---

## ✅ Architecture & Verification Status

| Area | Status | Details |
|---|---|---|
| **Unified Control Plane (`bridge/`)** | ✅ Live | FastAPI `:8000`, SQLite WAL (`bridge/data/realgravity.db`), Bearer auth, strict CORS, `/ws/events` resume (`[CLAIM:CLM-04]`) |
| **Provider Gateway (`gateway/`)** | ✅ Live | 14 models across 6 providers (`providers.yaml`), RPM/TPM/daily lanes, priority aging, TCP AIMD, `CircuitBreaker`, Complexity Router, `SemanticCache`, `ollama_local` fallback (`[CLAIM:CLM-01]`, `[CLAIM:CLM-08]`) |
| **Mandatory Egress Firewall (`swarm/privacy/`)** | ✅ Live | Fail-closed middleware inside `Gateway.call()`: `Class P / R` rules, `TrustRegistry`, `PolicyEngine`, `detect-secrets` redaction, pseudonymization, canary detection (`[CLAIM:CLM-03]`) |
| **Deskmates 3D Office (`office/runner.py`)** | ✅ Live | Two-stage triage (`triage.yaml`), Manager Diya + 6 Department Leads (`Aanya`, `Kabir`, `Maya`, `Kavya`, `Dev`, `Tara`), DAG execution, git worktrees, AST + pytest/JS/TS verification |
| **Verification Swarm Engine (`swarm/`)** | ✅ Live | 7-step protocol (Frame → Pre-Mortem → Diverge → Cluster → Critique → Vote → Synthesize), hardened veto rule (`[CLAIM:CLM-02]`), `FailureLedger` calibration, `N_eff` meter |
| **Verification & Assurance (`verify/`, `assurance.py`)** | ✅ Live | Fail-closed `L0`–`L2` pipeline, AST mutation gate, Ed25519 + SHA-256 Assurance Cases, `realgravity verify` & `realgravity pr-gate` CLI (`[CLAIM:CLM-06]`) |
| **Universal MCP Server (`mcp_server.py`)** | ✅ Live | 12 IDE tools + `realgravity://3d-view/{run_id}` over `stdio` & Streamable HTTP `/mcp/` (`[CLAIM:CLM-10]`) |
| **3D Presentation Floor (`frontend/`)** | ✅ Live | React 18 / Three.js 3D Office + Swarm Hall, `LIVE \| REPLAY \| SIMULATION` badges, Assurance Case & Pre-Mortem UI, Dagre Task DAG, Replay Scrubber, Zod schema enforcement |
| **Swarm Evaluation Harness (`evals/`)** | ✅ Verified | Stage-1 10-task live eval & 22-task Pareto corpus (Arms A/B/E/F, `CPVC` & FinOps telemetry) (`[CLAIM:CLM-05]`, `[CLAIM:CLM-07]`, `[CLAIM:CLM-09]`) |
| **RealGravity Terminal CLI (`backend/`)** | ✅ Available | `realgravity` / `pag` wrapper with Docker `--docker` sandbox, `llmproxy` key injection, Squid egress allowlist, `strict` / `assist` / `turbo` profiles |

---

## 🏛️ Dual Working Modalities

### 1. Deskmates Office Mode (Structured Sprint Execution)
Built for iterative software delivery, debugging, and test-driven feature builds via [`bridge/deskmates_bridge/office/runner.py`](bridge/deskmates_bridge/office/runner.py):
- 👩‍💼 **Diya (Lead Manager):** Performs two-stage triage (`bridge/config/triage.yaml`), constructs an acyclic task DAG, and handles user directives (`/api/runs/{run_id}/directive`).
- **Department Leads & 4 Wings (`NW`, `NE`, `SW`, `SE`):** **Aanya** (Backend), **Kabir** (Frontend), **Maya** (Research), **Kavya** (QA), **Dev** (Data), and **Tara** (Content) oversee workers, review diffs, and verify builds on isolated Git worktrees.
- **3D Mission Control Panels:**
  - **Inspector:** Agent status, assigned model, progress, energy/context meter, active tool output, and follow-cam.
  - **Left Panel:** Org chart, interactive Dagre **Task DAG**, and shared **Blackboard**.
  - **Event Log, Replay & Compute Drawer:** Live sequence-tracked event stream, FinOps token/latency/cache metrics (`/api/finops`, `/api/gateway/status`), and **Permission Desk**.
  - **Assurance Case & Report Views:** Inspect Claim/Evidence/Defeater chains, Pre-Mortem risks, PDF/ZIP exports, and git branch merge/discard actions.
  - **Keyboard Shortcuts:** `Space` pause · `F` follow · `G` flows · `B` blueprint · `D` dev overlay · `Esc` close.

### 2. Verification Swarm Mode (Consensus, Pre-Mortem & Cross-Examination)
Activated for complex, multi-file, or high-risk prompts (`classify_swarm_worthiness` / `assess_complexity`) or launched directly in the Swarm Hall (`bridge/deskmates_bridge/swarm/`):
- **Oval Conference Floor:** Configurable multi-agent seating with specialized personas (`bridge/config/personas.yaml`) distributed across diverse open-weight model families.
- **Idea Board & Assurance Integration:** Live proposals, clusters, stances, Borda scores, and final signed Assurance Case appear directly in the UI.

---

## 🔄 Verification Swarm Protocol

```mermaid
flowchart LR
    F[1. Frame] --> P[2. Blind Pre-Mortem]
    P --> D[3. Blind Diverge]
    D --> C[4. Cluster]
    C --> X[5. Family-Exclusive Critique]
    X --> V[6. Weighted Borda Vote]
    V --> S[7. Synthesize & L0-L2 + Mutation]

    style F fill:#1e1b4b,stroke:#818cf8,stroke-width:2px,color:#fff
    style P fill:#4c1d95,stroke:#a78bfa,stroke-width:2px,color:#fff
    style D fill:#064e3b,stroke:#34d399,stroke-width:2px,color:#fff
    style C fill:#3b0764,stroke:#c084fc,stroke-width:2px,color:#fff
    style X fill:#701a75,stroke:#f472b6,stroke-width:2px,color:#fff
    style V fill:#78350f,stroke:#f59e0b,stroke-width:2px,color:#fff
    style S fill:#14532d,stroke:#22c55e,stroke-width:2px,color:#fff
```

1. **Framing:** Extracts goal, hard constraints, and evaluation rubric (`_shared_prefix` stays byte-stable across seats for provider prefix caching).
2. **Blind Pre-Mortem:** Personas independently imagine failure modes before solutions exist; clustered risks feed `failure_ledger` and become mandatory constraints or tracked residual risks (`PreMortemCard`).
3. **Blind Divergence:** Seats generate independent candidate architectures/patches without anchoring on peers.
4. **Clustering (`rounds/cluster_local.py`):** Groups proposals using `bge-small` (`[ml]`) or NumPy TF-IDF cosine similarity (`τ = 0.55`, `k_max = 8`, preserving true singletons).
5. **Family-Exclusive Adversarial Critique (`rounds/assign.py`):** Bipartite min-cost assignment forces `SUPPORT` / `CHALLENGE` critiques while guaranteeing no seat critiques a proposal from its own model family.
6. **Hardened Borda Voting (`rounds/tally.py`):** Anonymized, shuffled ranked ballots calibrated by `reliability_weight` (`[0.5, 1.5]` from `FailureLedger` Brier scores), with hardened vetoes (requires existing high/blocker objection ID + multi-family backing `[CLAIM:CLM-02]`) and SPRT/margin early stopping.
7. **Synthesis, Verification & Signing (`verify/`, `assurance.py`):** Multi-file code generation gated by `L0`–`L2` + Mutation Gate, then sealed into an Ed25519 signed `AssuranceCase`.

---

## 🏗️ System Architecture

```mermaid
flowchart TB
    User["Human Operator / IDE via MCP"]

    subgraph UI["Tier 1: 3D Mission Control (React 18 · TypeScript · Three.js · Zustand · Zod)"]
        Canvas["3D Office & Swarm Hall"]
        Panels["Task DAG · Assurance Viewer · Pre-Mortem · Inspector · Replay Log"]
        GateUI["Permission Desk · Emergency Stop · Mode Badge (LIVE|REPLAY|SIMULATION)"]
    end

    subgraph CP["Tier 2: Unified RealGravity Control Plane (Python FastAPI :8000)"]
        API["REST /api/* · /v1/chat/completions · WS /ws/events (since_seq) · /mcp/"]
        Engines["OfficeRunner & SwarmController · Pre-Mortem · Borda Tally · Watchdogs"]
        Verify["L0-L2 Verification Pipeline · AST Mutation Gate · Ed25519 AssuranceCase"]
        Store["SQLite WAL Single Writer (bridge/data/realgravity.db)"]
        GW["Provider Gateway (Complexity Router · SemanticCache · Lanes · AIMD · Breaker)"]
        FW["Mandatory EgressFirewall (Class P/R · TrustRegistry · Redact · Pseudonymize · Canary)"]
    end

    subgraph Mesh["Tier 3: Heterogeneous Model Mesh & Local Edge"]
        Hosted["Groq · NVIDIA NIM · OpenRouter · Google AI Studio · OpenCode Go"]
        Local["Local Ollama Air-Gap (ollama_local + GATEWAY_DISABLE_HOSTED=1)"]
        Work["Isolated Git Worktrees & Optional Docker Sandbox"]
    end

    User <-->|"REST / WS / Bearer Auth"| UI
    User <-->|"stdio / Streamable HTTP /mcp/"| API
    UI <-->|"events.schema.json (Zod)"| API
    API --> Engines
    Engines --> Verify
    Engines --> Store
    Engines --> GW
    GW --> FW
    FW -->|"Allowed Class P / ZDR"| Hosted
    FW -->|"Class R / Air-Gap"| Local
    Verify --> Work
```

---

## ☕ Visual Rate-Limit Backoff (Coffee Breaks)

```mermaid
sequenceDiagram
    participant Agent as 3D Agent
    participant GW as Gateway (ProviderLane + AIMD)
    participant API as LLM Provider

    GW->>API: Inference Request (post-EgressFirewall)
    API-->>GW: HTTP 429 Rate Limit (Retry-After)
    GW->>GW: AIMD scale = max(0.1, scale * 0.5), drain bucket, set pause
    GW-->>Agent: agent.cooldown_start { kind: "coffee" }
    Note over Agent: Agent leaves desk, walks to pantry/break zone
    GW->>GW: Wait cooldown or fail over to next lane in alias chain
    GW-->>Agent: agent.cooldown_end
    Note over Agent: Agent walks back to desk / conference seat
    GW->>API: Retry / Failover Inference Request
    API-->>GW: 200 OK -> AIMD scale = min(1.0, scale + 0.08)
```

---

## 🧰 Gateway, Egress Firewall & Model Mesh

- **Configured Model Mesh (`bridge/config/models.yaml`, `providers.yaml`):**
  14 open-weight models mapped across 9 role aliases (`triage`, `manager`, `manager_escalation`, `lead`, `code`, `fast`, `research`, `qa`, `text`) spanning **Groq LPU**, **NVIDIA NIM**, **OpenRouter (`:free`)**, **Google AI Studio (`GEMINI_API_KEY`)**, **OpenCode Go (`GO_API_KEY`)**, and **local Ollama (`ollama_local`)**. Validate the static catalogue anytime with:
  ```bash
  python scripts/verify_models.py
  ```
- **Gateway Mechanics (`bridge/deskmates_bridge/gateway/`):**
  - `CONTEXT_USE = 0.85` pre-flight context guard + oversized request split/reroute (`lane.py`, `router.py`).
  - Token-bucket RPM (`safety = 0.9`), rolling 60s TPM window, daily quota cap, and priority queue with `30s` aging (`aging_step_s`).
  - TCP-style **AIMD** congestion control (`×0.5` on `429`, `+0.08` per success), `x-ratelimit-*` dynamic limit learning (`learn_limits`), and `CircuitBreaker` (`5` failures in `60s` → `30s` cooldown).
  - Multi-factor **Complexity Router** (`low < 0.30`, `medium < 0.65`, `high >= 0.65`), `SemanticCache` (256-dim BLAKE2b cosine lookup `>= 0.98`, partitioned by data class, privacy mode, repo hash, and model alias), and `ollama_local` edge fallback (`[CLAIM:CLM-08]`).
- **Mandatory Egress Firewall (`bridge/deskmates_bridge/swarm/privacy/`):**
  - Fail-closed middleware wired directly inside `Gateway.call()`.
  - **Data Classes:** `Class P` (public/synthetic) permits redacted free hosted tiers; `Class R` (private/client) is blocked from hosted free/training providers and forces ZDR or `ollama_local` (`GATEWAY_DISABLE_HOSTED=1` kill switch) (`[CLAIM:CLM-03]`).
  - Enforces `policies.yaml` (`PolicyEngine`), `FileClassifier` (blocks `.env*`, keys, certs), `detect-secrets` pattern redaction (preserving git SHAs/UUIDs), token-boundary reversible pseudonymization, and canary leak detection.

---

## 🔌 Universal IDE MCP Integration & CLI Tools

RealGravity runs headlessly inside MCP-compatible IDEs (**VS Code, Cursor, Windsurf, Antigravity, Cline, Zed**) over `stdio` or Streamable HTTP (`http://127.0.0.1:8000/mcp/`) (`[CLAIM:CLM-10]`):

**12 Registered MCP Tools ([`bridge/deskmates_bridge/mcp_server.py`](bridge/deskmates_bridge/mcp_server.py)):**
`realgravity_run_task` · `realgravity_run_swarm` · `realgravity_premortem` · `realgravity_plan_action` · `realgravity_steer` · `realgravity_permission_respond` · `realgravity_apply_changes` · `realgravity_rollback` · `realgravity_pr_gate` · `realgravity_verify_assurance` · `realgravity_gateway_status` · `realgravity_open_3d_view`  
Plus MCP resource: `realgravity://3d-view/{run_id}`.

Example `stdio` client config:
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

**Python Verification & PR-Gate CLI (`bridge/deskmates_bridge/cli.py`):**
- `realgravity verify --bundle <assurance.json>` (or `--db <db> --run-id <id>`)
- `realgravity ledger resolve --db <db> --prediction-id <id> --outcome <materialized|false_alarm>`
- `realgravity pr-gate --diff <patch.diff> --out <assurance.json> --md <summary.md>`

---

## 🚀 Quick Start Guide

### 1. Prerequisites
- **Python 3.11+** (isolated venv in `bridge/.venv`)
- **Node.js 20+** & **npm**
- At least one provider key in root `.env` (`GROQ_API_KEY`, `OPENROUTER_API_KEY`, `NVIDIA_API_KEY`, `GEMINI_API_KEY`, or `GO_API_KEY`), **or** a local **Ollama** instance (`OLLAMA_BASE_URL=http://127.0.0.1:11434/v1`).

### 2. Setup
```bash
git clone https://github.com/bhalerao-aditya007/unofficial_realgravity.git
cd unofficial_realgravity

# 1. Configure environment variables
cp .env.example .env
# Add at least one provider key in .env, or set GATEWAY_DISABLE_HOSTED=1 for local Ollama

# 2. Install isolated Python Control Plane (Windows PowerShell)
python -m venv bridge/.venv
bridge/.venv/Scripts/pip install -e "./bridge[dev]"
# Linux/macOS: source bridge/.venv/bin/activate && pip install -e "./bridge[dev]"

# 3. Install Frontend dependencies
cd frontend
npm install
cd ..
```

Verify your local toolchain anytime on Windows:
```powershell
.\scripts\check-environment.ps1
```

### 3. Run in Live Mode (Python Control Plane + 3D Floor)

**One-command Windows launcher:**
```powershell
.\scripts\start-all.ps1
```

**Or launch manually (cross-platform):**
```bash
# Terminal 1 — Unified Python Control Plane (:8000)
cd bridge
.venv/Scripts/python -m uvicorn deskmates_bridge.main:app --host 127.0.0.1 --port 8000
# Linux/macOS: .venv/bin/uvicorn deskmates_bridge.main:app --host 127.0.0.1 --port 8000

# Terminal 2 — 3D Mission Control UI (:5173)
cd frontend
# Ensure VITE_USE_MOCK=false (default in .env.example)
npm run dev
```
Open `http://localhost:5173` (or attach directly to a run via `http://localhost:5173/?run_id=<run_id>`).

### 4. Run in Simulation Mode (No API Keys Needed)
Set `VITE_USE_MOCK=true` and run `npm --prefix frontend run dev` for the client-side simulator, or run the frozen simulation mock bridge (`npm run bridge:mock`, tagged `mode: "SIMULATION"`).

### 5. Run the Terminal Sandbox CLI (`backend/`)
```powershell
# Windows launcher
.\scripts\run-realgravity.ps1 D:\path\to\project assist
.\scripts\run-realgravity.ps1 --list-models
```
```bash
# Linux / WSL / macOS (Docker sandbox & preflight)
cd backend
./scripts/preflight.sh
./bin/realgravity /path/to/project assist
```
See [`backend/README.md`](backend/README.md) for `strict` / `assist` / `turbo` profiles, Docker `--docker` isolation, and proxy setup.

---

## 🧪 CI Gates, Evaluation & Test Suites

CI (`.github/workflows/ci.yml`) runs the claims/honesty gate, model registry check, Bandit + static security check, Python test suite, and frontend typecheck + Vitest suite:

```bash
# 1. Claims & Honesty Gate + Static Security + Model Registry
bridge/.venv/Scripts/python scripts/check_claims.py
bridge/.venv/Scripts/python scripts/security_check.py
bridge/.venv/Scripts/python scripts/verify_models.py

# 2. Python Control Plane, Gateway, Swarm, Contract & MCP Suites (119 tests in bridge/tests/)
cd bridge
.venv/Scripts/pytest tests -v --tb=short

# 3. Frontend TypeScript Check & Vitest Suite (10 test files in frontend/src/tests/)
cd frontend
npm run check
```

**Stage-1 Evaluation Harness (`[CLAIM:CLM-05]`, `[CLAIM:CLM-07]`, `[CLAIM:CLM-09]`):**
```bash
bridge/.venv/Scripts/python -m deskmates_bridge.evals --stage 1 --task-limit 10 --swarm-n 3
```
Benchmark metrics and Gate `G1` results (Arm A vs Arm B vs Arm E vs Arm F + Pareto curves) are recorded in [CLAIMS.md](CLAIMS.md).

---

## 📁 Repository Layout

| Path | What lives there |
|---|---|
| `bridge/deskmates_bridge/main.py` & `swarm/` | Unified FastAPI Control Plane (`:8000`), SQLite WAL store, Office/Swarm orchestration, Pre-Mortem, clustering, critique assignment, Borda tally, watchdogs, L0–L2 + mutation verifier, Ed25519 `AssuranceCase` |
| `bridge/deskmates_bridge/gateway/` | Provider Gateway: `ModelRouter`, complexity scoring, `SemanticCache`, `ProviderLane`, TCP-style AIMD, `CircuitBreaker`, `OpenAICompatUpstream`, `SchemaGuard` |
| `bridge/deskmates_bridge/office/` | Deskmates Office runner (`runner.py`): two-stage triage, DAG execution, git worktree management, verification |
| `bridge/deskmates_bridge/swarm/privacy/` | Fail-closed `EgressFirewall`, `TrustRegistry`, `PolicyEngine`, `FileClassifier`, secret redaction, pseudonymization, canary audit |
| `bridge/deskmates_bridge/mcp_server.py` & `cli.py` | 12-tool Universal IDE MCP server (`stdio` + `/mcp/`) and `realgravity` CLI (`verify`, `ledger resolve`, `pr-gate`) |
| `bridge/deskmates_bridge/evals/` | Stage-1 10-task & 22-task Pareto evaluation harness (`Arms A/B/E/F`) |
| `bridge/config/` | Declarative YAML config: `providers`, `models`, `departments`, `triage`, `swarm`, `personas`, `policies` |
| `frontend/src/` | React 18 / Three.js 3D Office & Swarm Hall (`three/`, `ui/`, `nav/`, `state/`, `swarm/`, `api/`) |
| `frontend/tools/mock-bridge/` | Frozen `SIMULATION`-only reference bridge |
| `schema/events.schema.json` | Canonical cross-language WebSocket/event contract verified against Python Pydantic & TypeScript Zod |
| `backend/` | Terminal CLI (`realgravity*` / `pag*`), Docker sandbox (`llmproxy`, Squid allowlist), profiles, escape tests |
| `scripts/` | Launchers (`start-all.ps1`, `run-realgravity.ps1`), `check-environment.ps1`, `check_claims.py`, `security_check.py`, `verify_models.py` |
| `examples/` & `output/` | Archived sample deliverables (`examples/`) and live run output workspace (`output/`) |
| `CLAIMS.md` & `IMPLEMENTATION_PLAN.md` | Verifiable engineering claims registry and master architecture specification |

---

<p align="center">
  <b>RealGravity</b> · Governed Multi-Agent Verification Swarm, Assurance Control Plane & 3D Mission Control.
</p>
