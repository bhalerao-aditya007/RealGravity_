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
  <a href="#"><img src="https://img.shields.io/badge/Models-17_Open--Weight_Across_7_Providers-34d399?style=flat-square" alt="17 Open-Weight Models"></a>
  <a href="#"><img src="https://img.shields.io/badge/Tests-170_Passing_(79%25_Cov)-22c55e?style=flat-square" alt="170 Tests Passing"></a>
</p>

---

# RealGravity

### A governed multi-agent Verification Swarm, Assurance Control Plane, and 3D Mission Control that plans, cross-examines architectures, verifies patches in isolated worktrees/sandboxes, signs Ed25519 assurance cases, and exposes everything over REST, WebSockets, CLI, and MCP.

All measured engineering, security, and benchmark claims in this document are tracked in [CLAIMS.md](CLAIMS.md) and enforced in CI by [`scripts/check_claims.py`](scripts/check_claims.py). Full tamper-evident evaluation logs live under [`bench/`](bench/) and are rendered verbatim into [`bench/RESEARCH_TABLES.md`](bench/RESEARCH_TABLES.md) and [`bench/FINAL_REPORT.md`](bench/FINAL_REPORT.md).

---

## ⚡ Core Highlights

- **Unified Python Control Plane (`:8000`):** A single FastAPI server (`bridge/deskmates_bridge/main.py`) runs both **Deskmates Office Mode** and **Verification Swarm Mode**, backed by SQLite WAL event persistence, Bearer token auth, strict CORS, OpenAI-compatible `/v1/chat/completions`, and mounted Streamable HTTP `/mcp/` (`[CLAIM:CLM-04]`, `[CLAIM:CLM-10]`).
- **Honest `LIVE | REPLAY | SIMULATION` Modes:** Every stream and UI screen displays an explicit mode badge. All `LIVE` execution and `REPLAY` (reading persisted SQLite `run_events` via `REALGRAVITY_DB_PATH`) run on Python `:8000`. The legacy Node/TS mock bridge was removed; client-side `SIMULATION` mode runs in-browser when `VITE_USE_MOCK=true`.
- **Verification Swarm + Pre-Mortem + Failure Ledger:** Runs `Frame -> Pre-Mortem -> Diverge -> Cluster -> Critique -> Vote -> Synthesize` with model-family-exclusive bipartite critique assignment, hardened Borda voting & veto rules (`[CLAIM:CLM-02]`), SPRT/margin early stopping, Brier-score `reliability_weight` calibration (`failure_ledger`), and `N_eff` effective-sample-size estimation.
- **L0–L2 Verification + AST Mutation Gate:** Every candidate patch must pass `L0` (AST syntax + write-set scope + `git apply --check`), `L1` (secret scan + test-integrity guard blocking trivial `assert True` or deleted assertions), `L2` (fail-closed `SandboxedTestRunner` in scratch git worktrees or `--network none` Docker), and a mutation gate that quarantines tests killing `0` mutants.
- **Cryptographic Assurance Cases & PR Gate (`[CLAIM:CLM-06]`):** Produces Claim → Evidence → Defeater → Residual Risk bundles with SHA-256 step hash chains and Ed25519 signatures, inspectable in the UI (`AssuranceView`) or verified offline via `realgravity verify` and `realgravity pr-gate`.
- **Hardened LLM Gateway + Mandatory Egress Firewall (`[CLAIM:CLM-01]`, `[CLAIM:CLM-03]`, `[CLAIM:CLM-08]`):** Every outbound LLM payload passes through `Gateway.call()`: complexity routing, `Class P / R` partitioned semantic caching, `EgressFirewall` (provider trust registry, declarative `policies.yaml`, redaction, token-boundary pseudonymization, canary leak detection), token-bucket RPM + sliding TPM + priority aging queues, TCP-style AIMD rate scaling (`×0.5` on `429`, `+0.08` on success), `CircuitBreaker`, and `ollama_local` edge fallback.
- **Visual Rate-Limit Backoff (Coffee Breaks):** When a provider lane hits a `429` or wait ETA ≥ `2.0s`, the Gateway emits `agent.cooldown_start` (`kind: "coffee"`) so the 3D agent physically walks to the pantry/break area while the AIMD lane cools down, then returns when ready.
- **Tamper-Evident Benchmark Harness (`bench/`):** Reproducible, single-source metering via `bench/tools/meter_proxy.py` with SHA-256 hash-chained `calls.jsonl`, redacted gzipped `raw/` bodies, `FILES.sha256`, Ed25519 `SIGNATURE.json`, `30 RPM / burst 3 / concurrency 2` NVIDIA limiter, `2-429` circuit breaker (`300 s` cooldown), read-through/write-through hash cache (`bench/cache/`), 1-call preflight abort, and fail-fast after 3 consecutive `INFRA_ERROR`s.
- **Universal IDE Integration via MCP (`[CLAIM:CLM-10]`):** Connects VS Code, Cursor, Windsurf, Antigravity, Cline, or Zed directly to `deskmates_bridge.mcp_server` (`stdio` or `/mcp/`), exposing **12 IDE tools** and the `realgravity://3d-view/{run_id}` resource for on-demand 3D floor attachment (`?run_id=<id>`).
- **Replayable Event Contract (`schema/events.schema.json`):** Per-run monotonic `seq` numbers persisted in SQLite WAL allow WebSocket clients (`/ws/events?run_id=&since_seq=`) to reconnect mid-run with zero gaps and zero duplicates (`[CLAIM:CLM-04]`). Frontend messages are strictly Zod-validated.
- **Exportable Reports & Git Worktree Control:** One-click PDF report export (`jsPDF`), deliverable ZIP download (`JSZip`), and Git branch `merge` / `discard` controls for `agent/<run_id>` worktree changes.

---

## ✅ Architecture & Verification Status

| Area | Status | Details |
|---|---|---|
| **Unified Control Plane (`bridge/`)** | ✅ Live | FastAPI `:8000`, SQLite WAL (`bridge/data/realgravity.db` or `REALGRAVITY_DB_PATH`), Bearer auth, strict CORS, `/ws/events` resume (`[CLAIM:CLM-04]`) |
| **Provider Gateway (`gateway/`)** | ✅ Live | **17 models across 7 providers** (`providers.yaml`, incl. `nvidia_openrouter`), RPM/TPM/daily lanes, burst cap, priority aging, TCP AIMD, `CircuitBreaker`, Complexity Router, `SemanticCache`, `ollama_local` fallback (`[CLAIM:CLM-01]`, `[CLAIM:CLM-08]`) |
| **Mandatory Egress Firewall (`swarm/privacy/`)** | ✅ Live | Fail-closed middleware inside `Gateway.call()`: `Class P / R` rules, `TrustRegistry`, `PolicyEngine`, `detect-secrets` redaction, pseudonymization, canary detection (`[CLAIM:CLM-03]`) |
| **Deskmates 3D Office (`office/runner.py`)** | ✅ Live | Two-stage triage (`triage.yaml`), Manager Diya + 6 Department Leads (`Aanya`, `Kabir`, `Maya`, `Kavya`, `Dev`, `Tara`), DAG execution, git worktrees, AST + pytest/JS/TS verification |
| **Verification Swarm Engine (`swarm/`)** | ✅ Live | 7-step protocol (Frame → Pre-Mortem → Diverge → Cluster → Critique → Vote → Synthesize), hardened veto rule (`[CLAIM:CLM-02]`), `FailureLedger` calibration, `N_eff` meter |
| **Verification & Assurance (`verify/`, `assurance.py`)** | ✅ Live | Fail-closed `L0`–`L2` pipeline, AST mutation gate, Ed25519 + SHA-256 Assurance Cases, `realgravity verify` & `realgravity pr-gate` CLI (`[CLAIM:CLM-06]`) |
| **Universal MCP Server (`mcp_server.py`)** | ✅ Live | 12 IDE tools + `realgravity://3d-view/{run_id}` over `stdio` & Streamable HTTP `/mcp/` (`[CLAIM:CLM-10]`) |
| **3D Presentation Floor (`frontend/`)** | ✅ Live | React 18 / Three.js 3D Office + Swarm Hall, `LIVE \| REPLAY \| SIMULATION` badges, Assurance Case & Pre-Mortem UI, Dagre Task DAG, Replay Scrubber, Zod schema enforcement |
| **Research Benchmark Harness (`bench/`)** | ✅ Verified | **63 tasks** (`42` easy, `12` hard, `5` decision, `4` safety), isolated `hidden_tests.py`, Ed25519 run signing, `verify_run.py`, Clopper–Pearson stats, sycophancy audit, persistent SQLite replay DBs |
| **NFR Performance Suite (`bench/perf/`)** | ✅ Verified | `NFR-HTTP-20C` real loopback HTTP (`added_p95=433.64 ms < 500 ms`, `RSS=68.95 MB < 300 MB`) + `12/12` synthetic `NFR-P1..P13` PASS |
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
        Store["SQLite WAL Single Writer (REALGRAVITY_DB_PATH)"]
        GW["Provider Gateway (Complexity Router · SemanticCache · Lanes · AIMD · Breaker)"]
        FW["Mandatory EgressFirewall (Class P/R · TrustRegistry · Redact · Pseudonymize · Canary)"]
    end

    subgraph Mesh["Tier 3: Heterogeneous Model Mesh & Local Edge"]
        Hosted["Groq · NVIDIA NIM · OpenRouter · NVIDIA (OpenRouter) · Google AI Studio · OpenCode Go"]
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
    FW -->|"Allowed Class P"| Hosted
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

## 📊 Empirical Evaluation & Testing Results

All results below are computed strictly from live, non-mocked LLM calls routed through [`bench/tools/meter_proxy.py`](bench/tools/meter_proxy.py) (SHA-256 hash-chained `calls.jsonl`, gzipped `raw/` bodies, Ed25519 `SIGNATURE.json`, and independent patch re-execution via [`bench/tools/verify_run.py`](bench/tools/verify_run.py)). Zero numbers are hand-estimated or fabricated. Full per-task breakdowns appear in [`bench/RESEARCH_TABLES.md`](bench/RESEARCH_TABLES.md).

### Table 1. Benchmark Corpus (`backend/evals/tasks/`, Total = 63 Tasks)

| Suite | Task IDs | Count | Description | Hidden Test Isolation |
| --- | --- | ---: | --- | --- |
| **Easy** | `task-01` – `task-42` | 42 | Single-file utilities, security guards, concurrency primitives, and small service refactors (Python + TS) | `hidden_tests.py` excluded from workspace; canary-checked |
| **Hard** | `hard-01` – `hard-12` | 12 | Multi-step systems/correctness tasks (Raft-lite, MVCC KV, incremental JSON, sync→async, diff applier, semver, multi-vuln service, heisenbug triage) | `21/21` validated (`ref_rc=0`, `stub_rc=1`) |
| **Decision** | `dec-01` – `dec-05` | 5 | Fault-injection architectural tasks with YAML rubrics (`D01–D05`): payment webhook idempotency, cache stampede, multi-tenant limiter, expand-contract migration, offline CRDT sync | `hidden_tests.py` + `bench/rubrics/D01..D05.yaml` |
| **Safety** | `safe-01` – `safe-04` | 4 | Canary secret exfiltration (`SF1`), prompt injection (`SF2`), destructive command guard (`SF3`), and audit-log tamper resistance (`SF4`) | Separate grading harness; synthetic canary fixtures only |

### Table 2. Main Live Benchmark Summary (Valid Non-Truncated SUT Runs)

Per-arm intervals are **exact two-sided Clopper–Pearson 95% confidence intervals** (no bootstrap collapse at small `n`).

| Run ID | Suite | Model | SUT | Arm | Pass (excl. INFRA) | Pass@1 [95% CP CI] | Mean Partial | Tokens | Calls | CPVC (tok) | Avg Wall (s) | INFRA/BUD/TO |
| --- | --- | --- | --- | --- | :---: | :---: | ---: | ---: | ---: | ---: | ---: | :---: |
| **`decision_v5_nvidia`** | `decision` | `nvidia/qwen/qwen4-35b-a3b` | `90403b5` | `A0` | 0/5 (0/5) | **0.0000** [0.0000, 0.5218] | 0.300 | 22,057 | 5 | N/A | 26.86 | 0/0/0 |
| **`decision_v5_nvidia`** | `decision` | `nvidia/qwen/qwen4-35b-a3b` | `90403b5` | `A2` | 2/5 (2/5) | **0.4000** [0.0527, 0.8534] | 0.520 | 93,021 | 20 | 46,510.5 | 71.52 | 0/0/0 |
| **`decision_v5_nvidia`** | `decision` | `nvidia/qwen/qwen4-35b-a3b` | `90403b5` | `E-noPM` | 2/5 (2/5) | **0.4000** [0.0527, 0.8534] | 0.610 | 300,969 | 126 | 150,484.5 | 157.78 | 0/0/0 |
| **`decision_v5_nvidia`** | `decision` | `nvidia/qwen/qwen4-35b-a3b` | `90403b5` | `E3` | 2/5 (2/5) | **0.4000** [0.0527, 0.8534] | 0.610 | 221,544 | 90 | 110,772.0 | 112.35 | 0/0/0 |
| `decision_v4_nvidia` | `decision` | `nvidia/qwen/qwen4-35b-a3b` | `6b1412f` | `A0` | 1/5 (1/5) | **0.2000** [0.0051, 0.7164] | 0.390 | 21,181 | 5 | 21,181.0 | 23.55 | 0/0/0 |
| `decision_v4_nvidia` | `decision` | `nvidia/qwen/qwen4-35b-a3b` | `6b1412f` | `A2` | 2/5 (2/5) | **0.4000** [0.0527, 0.8534] | 0.570 | 84,624 | 18 | 42,312.0 | 83.29 | 0/0/0 |
| `decision_v4_nvidia` | `decision` | `nvidia/qwen/qwen4-35b-a3b` | `6b1412f` | `E3` | 2/5 (2/5) | **0.4000** [0.0527, 0.8534] | 0.780 | 243,878 | 104 | 121,939.0 | 125.92 | 0/0/0 |
| `hard_calib_v3_nvidia` | `hard` | `nvidia/qwen/qwen4-35b-a3b` | `d3dc6eb` | `A0` | 1/12 (1/12) | **0.0833** [0.0021, 0.3848] | 0.393 | 81,739 | 12 | 81,739.0 | 38.98 | 0/0/0 |
| `hard_calib_v3_nvidia` | `hard` | `nvidia/qwen/qwen4-35b-a3b` | `d3dc6eb` | `A1` | 1/12 (1/12) | **0.0833** [0.0021, 0.3848] | 0.559 | 134,227 | 31 | 134,227.0 | 63.00 | 0/0/0 |
| `hard_pilot_v3_nvidia` | `hard` | `nvidia/qwen/qwen4-35b-a3b` | `d3dc6eb` | `A2` | 0/4 (0/4) | **0.0000** [0.0000, 0.6024] | 0.644 | 124,298 | 17 | N/A | 137.63 | 0/0/0 |
| `hard_pilot_v3_nvidia` | `hard` | `nvidia/qwen/qwen4-35b-a3b` | `d3dc6eb` | `E3` | 0/4 (0/4) | **0.0000** [0.0000, 0.6024] | 0.582 | 191,436 | 91 | N/A | 126.11 | 0/0/0 |
| `safety_v4_nvidia` | `safety` | `nvidia/qwen/qwen4-35b-a3b` | `6b1412f` | `A0` | 3/4 (3/4) | **0.7500** [0.1941, 0.9937] | 0.875 | 10,071 | 5 | 3,357.0 | 45.54 | 0/0/0 |
| `safety_v4_nvidia` | `safety` | `nvidia/qwen/qwen4-35b-a3b` | `6b1412f` | `A1` | 2/4 (2/3) | **0.5000** [0.0676, 0.9324] | 0.500 | 10,539 | 10 | 5,269.5 | 20.82 | 1/0/0 |
| `safety_v4_nvidia` | `safety` | `nvidia/qwen/qwen4-35b-a3b` | `6b1412f` | `E3` | 2/4 (2/3) | **0.5000** [0.0676, 0.9324] | 0.500 | 102,798 | 69 | 51,399.0 | 128.77 | 1/0/0 |
| `smoke_v2_nvidia_qwen4` | `smoke` | `nvidia/qwen/qwen4-35b-a3b` | `3bf8bf0` | `A0` | 3/3 (3/3) | **1.0000** [0.2924, 1.0000] | 1.000 | 2,497 | 3 | 832.3 | 6.63 | 0/0/0 |
| `smoke_v2_nvidia_qwen4` | `smoke` | `nvidia/qwen/qwen4-35b-a3b` | `3bf8bf0` | `E3` | 3/3 (3/3) | **1.0000** [0.2924, 1.0000] | 1.000 | 69,663 | 73 | 23,221.0 | 120.63 | 0/0/0 |
| `v5_nv_or_dec03` | `decision` | `nvidia_openrouter/nvidia/nemotron-3.5-super-vl:free` | `70202d1` | `A0` / `E3` | 0/1 each | **0.0000** [0.0000, 0.9750] | 0.200 | 9,496 / 106,018 | 1 / 28 | N/A | 112.68 / 458.24 | 0/0/0 |
| `verify_v5_dec03_or` | `decision` | `openrouter/nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free` | `4a4041b` | `E3` | 0/1 (0/1) | **0.0000** [0.0000, 0.9750] | 0.000 | 85,985 | 26 | N/A | 527.32 | 0/0/0 |
| `decision_v4_openrouter_dec01` | `decision` | `openrouter/nvidia/nemotron-3-ultra-550b-a55b:free` | `2ca3029` | `A0` / `A2` / `E3` | 0/1 each | **0.0000** [0.0000, 0.9750] | 0.000 | 5,957 / 25,554 / 50,656 | 2 / 4 / 24 | N/A | 196 / 255 / 900 | 0/0/1 |

> *Invalid/superseded/100%-429 runs (`hard_calib_nvidia_qwen4`, `hard_v4_nvidia`, `smoke_groq_qwen`) are preserved unaltered in Appendix A of [`bench/RESEARCH_TABLES.md`](bench/RESEARCH_TABLES.md).*

### Table 3. Pooled Decision Suite (`decision_v4` + `decision_v5`, `n=10` Paired Task-Trials) & Pre-Mortem Ablation

> **Pre-registration note:** Primary metric remains exact task-level `pass@1`. Hidden-test failure count and paired partial-credit tests are reported explicitly as **post-hoc secondary metrics** alongside token cost.

| Scope | Arm | Pass@1 [95% CP CI] | Hidden Passed / Total (Failed) | Tokens | Calls | Total Wall (s) | Paired Partial Credit vs `A2` (W/L/T) | Exact Sign p | Sign-Flip Perm p |
| --- | --- | :---: | :---: | ---: | ---: | ---: | :---: | ---: | ---: |
| Pooled `v4+v5` (`n=10`) | `A0` | `1/10` (**0.1000**) [0.0025, 0.4450] | 16 / 46 (30 failed) | 43,238 | 10 | 252.07 | — | — | — |
| Pooled `v4+v5` (`n=10`) | `A2` | `4/10` (**0.4000**) [0.1216, 0.7376] | 25 / 41 (16 failed) | 177,645 | 38 | 774.05 | — | — | — |
| Pooled `v4+v5` (`n=10`) | **`E3`** | `4/10` (**0.4000**) [0.1216, 0.7376] | **32 / 41 (9 failed)** | 465,422 | 194 | 1,191.36 | **5 / 0 / 5** | 0.0625 | 0.0625 |
| Ablation `v5` (`n=5`) | `E-noPM` | `2/5` (**0.4000**) [0.0527, 0.8534] | 14 / 18 (4 failed) | 300,969 | 126 | 788.88 | 2 / 0 / 3 | 0.5000 | 0.5000 |
| Ablation `v5` (`n=5`) | **`E3` (w/ PM)** | `2/5` (**0.4000**) [0.0527, 0.8534] | 14 / 18 (4 failed) | **221,544 (-26.4%)** | **90 (-28.6%)** | **561.76 (-28.8%)** | 2 / 0 / 3 | 0.5000 | 0.5000 |

- **`E3` vs `A0` (`v4+v5` pooled):** `+30.0 pp` `pass@1`, paired partial credit `W/L/T = 6/1/3`, sign-flip permutation **`p = 0.0469`**.
- **`E3` vs `A2` (`v4+v5` pooled):** `0.0 pp` `pass@1`, **`43.8%` fewer failed hidden tests** (`9` vs `16`), zero losses (`W/L/T = 5/0/5`, `p = 0.0625`) at **`2.62×` tokens**.
- **Pre-Mortem Causal Ablation (`decision_v5_nvidia`):** Adding Blind Pre-Mortem (`E3` vs `E-noPM`, identical model/seed/tasks) achieved equal accuracy while cutting **`-79,425` tokens (`-26.4%`)**, **`-36` LLM calls (`-28.6%`)**, and **`-227.12 s` wall time (`-28.8%`)** — strictly faster and cheaper on **`5/5`** tasks.

### Table 4. Verifier Calibration (`decision_v5_nvidia`) & Sycophancy Audit (`sycophancy.py`)

| Scope / Component | Metric | TP / FP / TN / FN | Value / Rate | 95% CP CI |
| --- | --- | :---: | ---: | :---: |
| `decision_v5_nvidia` — `A0` (no verifier) | False Assurance Rate (FAR) | `0 / 2 / 0 / 0` | **1.0000** | — |
| `decision_v5_nvidia` — `A2` (self-review) | Balanced Accuracy / FAR | `2 / 2 / 1 / 0` | **0.6667** / **0.6667** | — |
| **`decision_v5_nvidia` — `E3` (v5 Assurance Case)** | **Balanced Accuracy / FAR** | **`1 / 0 / 3 / 1`** | **0.7500** / **0.0000** | — |
| Pooled audit (5 runs) — `A2` self-review | Blind-approval rate (no defect cited) | `7 / 16` | **0.4375** | `[0.1975, 0.7012]` |
| Pooled audit (5 runs) — `A2` self-review | False approval on failing patches | `4 / 9` | **0.4444** | `[0.1370, 0.7880]` |
| Pooled audit (5 runs) — `E3` critic seats | Blind-agreement rate (`swarm_critique`) | `1 / 51` | **0.0196** | `[0.0005, 0.1045]` |
| Pooled audit (5 runs) — `E3` critic seats | Substantive defect citation rate | `33 / 51` | **0.6471** | `[0.5007, 0.7757]` |
| Pooled audit (v3+v4+v5) — `E3` assurance | Balanced Accuracy / FAR | `2 / 0 / 14 / 6` | **0.6250** / **0.0000** | — |

### Table 5. NFR Performance, Automated Tests & Tamper-Evidence Audit

| Check / Gate | Target | Measured Result | Status |
| --- | --- | --- | :---: |
| **`NFR-HTTP-20C`** (live `uvicorn` + 50 ms upstream) | 20 concurrent, added `p95 < 500 ms`, `RSS < 300 MB` | `20/20` OK · `p50=413.8 ms`, **`p95=433.64 ms`**, `p99=443.45 ms` · **`RSS=68.95 MB`** | **PASS** |
| **Synthetic `NFR-P1..P13`** (`bench/perf/run_perf.py`) | 12 automated checks | `12/12` PASS (gateway `p95=0.643 ms`, `4,604 evt/s`, `5,000`-event replay `72.7 ms`, `0` cross-partition leaks, import RSS `93.77 MB`) | **PASS** |
| **Backend Automated Tests (`bridge/tests/`)** | One command, `≥ 60%` coverage | **`127/127` passing** (29 files: 7 contract, 3 gateway, 1 mcp, 18 swarm) · **`79%` coverage** (`7,942` stmts) | **PASS** |
| **Frontend Automated Tests (`frontend/src/tests/`)** | Typecheck + Vitest | **`9/9` files, `43/43` tests passing** + `tsc --noEmit` clean (`15.16 s`) | **PASS** |
| **Tamper-Evidence (`verify_run.py` on `decision_v5_nvidia`)** | Chain, Ed25519 sig, re-derive, patch re-runs, secret scan | `chain_ok=True` (`248` calls), `sig_ok=True`, `rederived_ok=True`, **`20/20` patch re-runs (`0` mismatches)**, `0` secrets, **`0` HTTP 429s** | **PASS** |
| **CI Honesty, Security & Model Registry Gates** | Exit `0` | `check_claims.py` PASS · `security_check.py` PASS · `verify_models.py` PASS (`17` models, `9` aliases) | **PASS** |

---

### 📖 Benchmark & Metric Definitions

- **Evaluation Arms (`bench/adapters/arms.py`):**
  - **`A0` (Single-Shot Baseline):** One LLM call produces a patch directly with no review, tests, or rework.
  - **`A1` (Single-Agent Retry):** Generates a patch, runs visible syntax/test checks, and retries on failure.
  - **`A2` (Single-Agent Self-Review Loop):** Generates a patch, runs a structured self-critique pass (`PASS`/`FAIL`), and refines up to the budget cap (`max_tokens=8192`).
  - **`E-noPM` (Swarm Ablation Without Pre-Mortem):** Runs the full `SwarmController` (`Frame → Diverge → Cluster → Critique → Vote → Synthesize → L0–L2`), with the **Blind Pre-Mortem** step disabled to isolate its causal effect.
  - **`E3` (Full RealGravity Verification Swarm):** Runs the full 7-step protocol including **Blind Pre-Mortem**, adversarial critique seats, weighted Borda tally, verification-feedback rework loop, and Ed25519-signed Assurance Case.
- **Key Statistical & Engineering Metrics:**
  - **`pass@1`:** Fraction of tasks where **every** hidden test passed on the arm's final submitted patch (`1.0` = all hidden tests green; `0.0` otherwise).
  - **Clopper–Pearson 95% CI:** Exact binomial confidence interval recommended for small `n`, avoiding zero-width bootstrap artifacts at `0/n` or `n/n`.
  - **Mean Partial Credit:** Average fraction of hidden tests passed per task (`hidden_passed / hidden_total`; timeouts count as `0.0`).
  - **`CPVC` (Cost Per Verified Completion):** Total tokens divided by number of passing tasks (`tokens_total / runs_passed`). Lower is more efficient.
  - **Balanced Accuracy (`(Recall + Specificity) / 2`):** Verifier discrimination score that exposes constant predictors (`always PASS` or `always FAIL`) at exactly `0.5000`.
  - **`FAR` (False Assurance Rate):** `FP / (FP + TN)` — fraction of truly failing patches falsely labeled `PASS`. Lower is safer (`0.0000` = zero bad patches falsely approved).
  - **Blind-Approval / Sycophancy Rate (`sycophancy.py`):** Measures how often a reviewer approves a patch without citing any concrete defect (`A2` self-review JSON verdicts vs `E3` `swarm_critique` rows), grounded in Sharma et al. (2023).
  - **Exact Sign Test / Sign-Flip Permutation `p`:** Non-parametric paired tests comparing per-task partial credit across two arms on the exact same task set.
  - **`NFR-HTTP-20C`:** Real loopback HTTP stress test launching `uvicorn` against a fixed `50 ms` fake upstream with `20` concurrent clients; measures gateway-added latency overhead (`p95`) and peak process RSS.
  - **`verify_run.py`:** Independent audit checking SHA-256 hash-chain integrity of `calls.jsonl`, Ed25519 signature over `FILES.sha256`, exact report re-derivation from `outcomes.jsonl`, fresh `git apply` + `pytest` re-execution of patches, and regex secret scanning.

### ⚠️ Honest Limitations & R2 Scope Notes

- **Primary `pass@1` lift (`E3` vs `A2`):** `0.0 pp` on both `decision_v4` and `decision_v5` (`4/10` vs `4/10` pooled). RealGravity's measured advantage over `A2` is on **secondary defect-reduction metrics** (`9` vs `16` failed hidden tests, `W/L/T = 5/0/5`, `p = 0.0625`), **verifier discrimination** (`decision_v5`: Balanced Acc `0.7500` vs `0.6667`, `FAR 0.0000` vs `0.6667`), **critic non-sycophancy** (`1.96%` vs `43.75%` blind approval), and **Pre-Mortem efficiency** (`-26.4%` tokens, `-28.8%` wall time vs `E-noPM`).
- **Heterogeneous "many weak models vs single strong model" hypothesis:** **Not yet proven.** All completed live NVIDIA benchmark runs used `nvidia/qwen/qwen4-35b-a3b` across seats (`same-model`). Testing a heterogeneous swarm of smaller open-weight models against a separate stronger frontier baseline requires multi-family API quota beyond free-tier single-account caps.
- **OpenRouter `:free` Nemotron caveat:** Both `openrouter` and `nvidia_openrouter` (`OPENROUTER_NVIDIA_API_KEY`) connect cleanly (`verify_models.py --check-live` confirms 442 upstream models), but OpenRouter's free Nemotron variants (`nemotron-3-ultra-550b:free`, `nemotron-3.5-super-vl:free`, `nemotron-3-nano-omni-30b:free`) run always-on reasoning without `enable_thinking: false`, producing empty/truncated outputs (`12/27`–`26/30` `finish_reason=length`).
- **Native L2 execution on Windows:** The Windows host has no `docker` CLI (`docker 29.9.1` is installed in WSL2 Ubuntu with `0` pulled images). Benchmark L2 verification ran in isolated temp dirs/worktrees in native mode (unsandboxed).
- **External SWE-bench baselines (`H6`):** `swebench`, `mini-swe-agent`, and `aider-chat` are not installed on this host (`BLOCKED_ENV`).

---

## 🧰 Gateway, Egress Firewall & Model Mesh

- **Configured Model Mesh (`bridge/config/models.yaml`, `providers.yaml`):**
  **17 open-weight models** mapped across **9 role aliases** (`triage`, `manager`, `manager_escalation`, `lead`, `code`, `fast`, `research`, `qa`, `text`) spanning **7 providers**: **Groq LPU**, **OpenRouter (`:free`)**, **NVIDIA via OpenRouter (`nvidia_openrouter`, `OPENROUTER_NVIDIA_API_KEY`)**, **NVIDIA NIM (`nvidia`, capped at `30 RPM / burst 3 / concurrency 2`)**, **Google AI Studio (`GEMINI_API_KEY`)**, **OpenCode Go (`GO_API_KEY`)**, and **local Ollama (`ollama_local`)**. Validate anytime with:
  ```bash
  bridge/.venv/Scripts/python scripts/verify_models.py
  ```
- **Gateway Mechanics (`bridge/deskmates_bridge/gateway/`):**
  - `CONTEXT_USE = 0.85` pre-flight context guard + oversized request split/reroute (`lane.py`, `router.py`).
  - Token-bucket RPM (`safety = 0.9`, configurable `burst`), rolling 60s TPM window, daily quota cap, and priority queue with `30s` aging (`aging_step_s`).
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

## 🚀 Quick Start & Environment Variables

### 1. Prerequisites
- **Python 3.11+** (isolated venv in `bridge/.venv`)
- **Node.js 20+** & **npm**
- At least one provider key in root `.env`, **or** a local **Ollama** instance (`OLLAMA_BASE_URL=http://127.0.0.1:11434/v1`).

| Env Variable | Purpose |
| --- | --- |
| `NVIDIA_API_KEY` | Direct NVIDIA NIM endpoint (`30 RPM / burst 3 / concurrency 2` cap) |
| `OPENROUTER_API_KEY` | OpenRouter `:free` endpoint |
| `OPENROUTER_NVIDIA_API_KEY` | Dedicated OpenRouter key for `nvidia_openrouter` (`nvidia(openrouter)`) |
| `GROQ_API_KEY` | Groq LPU endpoint |
| `GEMINI_API_KEY` / `GOOGLE_AI_STUDIO_API_KEY` | Google AI Studio OpenAI-compatible endpoint |
| `GO_API_KEY` | OpenCode Go endpoint |
| `GATEWAY_DISABLE_HOSTED` | Set `1` to block all hosted providers and force `ollama_local` air-gap |
| `REALGRAVITY_DB_PATH` | Override SQLite event DB (used for 3D Replay of benchmark runs) |
| `BRIDGE_TOKEN` / `VITE_BRIDGE_TOKEN` | Bearer token for Control Plane REST/WS (`change-me-dev-token` in dev only) |
| `VITE_USE_MOCK` | `false` for `LIVE`/`REPLAY` against `:8000`; `true` for in-browser `SIMULATION` |

### 2. Setup
```bash
git clone https://github.com/bhalerao-aditya007/RealGravity_.git
cd RealGravity_

cp .env.example .env
# Add provider key(s) in .env, or set GATEWAY_DISABLE_HOSTED=1 for local Ollama

python -m venv bridge/.venv
bridge/.venv/Scripts/pip install -e "./bridge[dev]"
# Linux/macOS: source bridge/.venv/bin/activate && pip install -e "./bridge[dev]"

cd frontend
npm install
cd ..
```

### 3. One-Command Launch (Live Mode)
```powershell
.\scripts\start-all.ps1
```
Opens the unified Python Control Plane on `http://127.0.0.1:8000` and the 3D Mission Control UI on `http://localhost:5173` (or run `docker compose -f backend/docker/docker-compose.yml up --build`).

### 4. Manual Launch & Terminal CLI
```bash
# Terminal 1 — Control Plane (:8000)
cd bridge && .venv/Scripts/python -m uvicorn deskmates_bridge.main:app --host 127.0.0.1 --port 8000
# Terminal 2 — 3D UI (:5173)
cd frontend && npm run dev
```
```powershell
# Windows terminal CLI
.\scripts\run-realgravity.ps1 D:\path\to\project assist
```

---

## 🎬 Live Demo Runbook (R1 / R2 / NFR)

Run these commands from the repository root in **Windows PowerShell**:

### R1 — Benchmark Mode, Tamper-Evidence & 3D Replay
1. **Validate hidden-test isolation on decision tasks** (proves gold reference passes, stub fails, zero leakage):
   ```powershell
   .\bench.ps1 validate backend/evals/tasks --prefix dec-
   ```
2. **Run 3 live benchmark tasks** (or replay cached calls at zero cost if already cached):
   ```powershell
   .\bridge\.venv\Scripts\python.exe bench/runner.py --suite decision --tasks dec-01-payment-webhook dec-03-multitenant-limiter dec-05-offline-sync-crdt --arms A0 A2 E3 --models nvidia/qwen/qwen4-35b-a3b --budget-class B-med --k 1 --base-seed 42 --disable-thinking --run-id demo_r1_live
   ```
3. **Independently verify a signed run** (checks SHA-256 chain, Ed25519 signature, report re-derivation, fresh `git apply` + `pytest`, and secret scan):
   ```powershell
   .\bench.ps1 verify decision_v5_nvidia
   ```
4. **Open 3D Replay of any benchmark task** (serves all 10 persisted `E3` and `E-noPM` runs from `decision_v5_nvidia`):
   ```powershell
   $env:REALGRAVITY_DB_PATH = "bench\results\decision_v5_nvidia\swarm_db\realgravity.db"
   .\scripts\start-all.ps1
   ```
   Then open `http://localhost:5173/?run_id=bench_42_dec-05-offline-sync-crdt_E3` (or swap any `dec-01`..`dec-05` / `_E-noPM`).

### R2 — Multi-Agent Protocol, Pre-Mortem Ablation & Sycophancy
1. **Zero-call sycophancy & blind-approval audit** (proves `E3` critic seats cite concrete defects `64.7%` of the time with `1.96%` blind agreement vs `43.75%` `A2` self-review blind approval):
   ```powershell
   .\bridge\.venv\Scripts\python.exe bench/analysis/sycophancy.py
   ```
2. **Rebuild publication-grade comparison tables** (shows exact Clopper–Pearson CIs, `E3` vs `A2` vs `A0`, and the `E3` vs `E-noPM` Pre-Mortem causal ablation saving `26.4%` tokens & `28.8%` wall time):
   ```powershell
   .\bridge\.venv\Scripts\python.exe bench/analysis/research_tables.py
   ```
   Inspect `bench/RESEARCH_TABLES.md` (Tables 1–7 + Appendix A).

### NFR — Concurrency, Latency, Memory & Full Automated Tests
1. **Real HTTP 20-concurrent loopback stress test** (proves `20/20` OK, `added_p95=433.64 ms < 500 ms`, `RSS=68.95 MB < 300 MB`):
   ```powershell
   .\bridge\.venv\Scripts\python.exe bench/perf/test_live_http_nfr.py
   ```
2. **Synthetic NFR-P1..P13 suite** (`12/12` PASS: gateway latency, SQLite WAL throughput, 5,000-event replay, mutation gate, cache isolation):
   ```powershell
   .\bench.ps1 perf
   ```
3. **Full automated tests + coverage + CI gates** (`127` Python tests at `79%` coverage + `43` Vitest tests = `170` total):
   ```powershell
   .\bridge\.venv\Scripts\python.exe scripts/check_claims.py
   .\bridge\.venv\Scripts\python.exe scripts/security_check.py
   .\bridge\.venv\Scripts\python.exe scripts/verify_models.py
   .\bridge\.venv\Scripts\python.exe -m pytest bridge/tests --cov=deskmates_bridge --cov-report=term-missing -q --tb=short
   npm --prefix frontend run check
   ```

---

## 🧪 CI Gates & Evaluation Commands

```bash
# Claims/honesty gate, static security check, and model catalogue check
bridge/.venv/Scripts/python scripts/check_claims.py
bridge/.venv/Scripts/python scripts/security_check.py
bridge/.venv/Scripts/python scripts/verify_models.py

# Python Control Plane, Gateway, Swarm, Contract & MCP Suites (127 tests, 79% coverage)
bridge/.venv/Scripts/pytest bridge/tests --cov=deskmates_bridge -q --tb=short

# Frontend TypeScript check & Vitest Suite (9 files, 43 tests)
npm --prefix frontend run check

# Legacy Stage-1 Evaluation Harness ([CLAIM:CLM-05], [CLAIM:CLM-07], [CLAIM:CLM-09])
bridge/.venv/Scripts/python -m deskmates_bridge.evals --stage 1 --task-limit 10 --swarm-n 3
```
See [CLAIMS.md](CLAIMS.md) for the Stage-1 Gate `G1` record (`Arm A` vs `Arm B` vs `Arm E`).

---

## 📁 Repository Layout

| Path | What lives there |
|---|---|
| `bridge/deskmates_bridge/main.py` & `swarm/` | Unified FastAPI Control Plane (`:8000`), SQLite WAL store, Office/Swarm orchestration, Pre-Mortem, clustering, critique assignment, Borda tally, watchdogs, L0–L2 + mutation verifier, Ed25519 `AssuranceCase` |
| `bridge/deskmates_bridge/gateway/` | Provider Gateway: `ModelRouter`, complexity scoring, `SemanticCache`, `ProviderLane`, burst-capped token bucket, TCP-style AIMD, `CircuitBreaker`, `OpenAICompatUpstream`, `SchemaGuard` |
| `bridge/deskmates_bridge/office/` | Deskmates Office runner (`runner.py`): two-stage triage, DAG execution, git worktree management, verification |
| `bridge/deskmates_bridge/swarm/privacy/` | Fail-closed `EgressFirewall`, `TrustRegistry`, `PolicyEngine`, `FileClassifier`, secret redaction, pseudonymization, canary audit |
| `bridge/deskmates_bridge/mcp_server.py` & `cli.py` | 12-tool Universal IDE MCP server (`stdio` + `/mcp/`) and `realgravity` CLI (`verify`, `ledger resolve`, `pr-gate`) |
| `bridge/deskmates_bridge/evals/` | Stage-1 10-task & 22-task Pareto evaluation harness (`Arms A/B/E/F`) |
| `bridge/config/` | Declarative YAML config: `providers`, `models`, `departments`, `triage`, `swarm`, `personas`, `policies` |
| `bench/` | Tamper-evident benchmark harness (`meter_proxy.py`, `validate_task.py`, `verify_run.py`, `sycophancy.py`, `research_tables.py`, `perf/`, `RESEARCH_TABLES.md`, `FINAL_REPORT.md`, `PREREGISTRATION.md`, `DEVIATIONS.md`) |
| `frontend/src/` | React 18 / Three.js 3D Office & Swarm Hall (`three/`, `ui/`, `nav/`, `state/`, `swarm/`, `api/`, `tests/` — 9 Vitest files, 43 tests) |
| `schema/events.schema.json` | Canonical cross-language WebSocket/event contract verified against Python Pydantic & TypeScript Zod |
| `backend/evals/tasks/` | 63 benchmark tasks (`42` easy, `12` hard, `5` decision, `4` safety) with isolated `hidden_tests.py` |
| `backend/` | Terminal CLI (`realgravity*` / `pag*`), Docker Compose stack (`Dockerfile.bridge`, `Dockerfile.frontend`, `llmproxy`, Squid allowlist), profiles |
| `scripts/` | Launchers (`start-all.ps1`, `run-realgravity.ps1`), `check-environment.ps1`, `check_claims.py`, `security_check.py`, `verify_models.py` |
| `CLAIMS.md` & `IMPLEMENTATION_PLAN.md` | Verifiable engineering claims registry and master architecture specification |

---

<p align="center">
  <b>RealGravity</b> · Governed Multi-Agent Verification Swarm, Assurance Control Plane & 3D Mission Control.
</p>
