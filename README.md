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
  <a href="#"><img src="https://img.shields.io/badge/Models-19_Open--Weight_Across_7_Providers-34d399?style=flat-square" alt="19 Open-Weight Models"></a>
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
| **Provider Gateway (`gateway/`)** | ✅ Live | **19 models across 7 providers** (`providers.yaml`, incl. `nvidia_openrouter`, `nemotron-3.5-lightning-30b-a3b`, `nemotron-3-ultra-550b-a55b`), RPM/TPM/daily lanes, burst cap, priority aging, TCP AIMD, `CircuitBreaker`, Complexity Router, `SemanticCache`, `ollama_local` fallback (`[CLAIM:CLM-01]`, `[CLAIM:CLM-08]`) |
| **Mandatory Egress Firewall (`swarm/privacy/`)** | ✅ Live | Fail-closed middleware inside `Gateway.call()`: `Class P / R` rules, `TrustRegistry`, `PolicyEngine`, `detect-secrets` redaction, pseudonymization, canary detection (`[CLAIM:CLM-03]`) |
| **Deskmates 3D Office (`office/runner.py`)** | ✅ Live | Two-stage triage (`triage.yaml`), Manager Diya + 6 Department Leads (`Aanya`, `Kabir`, `Maya`, `Kavya`, `Dev`, `Tara`), DAG execution, git worktrees, AST + pytest/JS/TS verification |
| **Verification Swarm Engine (`swarm/`)** | ✅ Live | 7-step protocol (Frame → Pre-Mortem → Diverge → Cluster → Critique → Vote → Synthesize), hardened veto rule (`[CLAIM:CLM-02]`), `FailureLedger` calibration, `N_eff` meter |
| **Verification & Assurance (`verify/`, `assurance.py`)** | ✅ Live | Fail-closed `L0`–`L2` pipeline, AST mutation gate, Ed25519 + SHA-256 Assurance Cases, `realgravity verify` & `realgravity pr-gate` CLI (`[CLAIM:CLM-06]`) |
| **Universal MCP Server (`mcp_server.py`)** | ✅ Live | 12 IDE tools + `realgravity://3d-view/{run_id}` over `stdio` & Streamable HTTP `/mcp/` (`[CLAIM:CLM-10]`) |
| **3D Presentation Floor (`frontend/`)** | ✅ Live | React 18 / Three.js 3D Office + Swarm Hall, `LIVE \| REPLAY \| SIMULATION` badges, Assurance Case & Pre-Mortem UI, Dagre Task DAG, Replay Scrubber, Zod schema enforcement |
| **Research Benchmark Harness (`bench/`)** | ✅ Verified | **63 tasks** (`42` easy, `12` hard, `5` decision, `4` safety), isolated `hidden_tests.py`, Ed25519 run signing, `verify_run.py`, Clopper–Pearson stats, sycophancy audit, persistent SQLite replay DBs |
| **NFR Performance Suite (`bench/perf/`)** | ✅ Verified | `NFR-HTTP-20C` real loopback HTTP (`added_p95=143.20 ms < 500 ms`, `RSS=68.82 MB < 300 MB`) + `12/12` synthetic `NFR-P1..P13` PASS |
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

### Table 2. Headline R2 Comparison — Two Weak `3B`-Active Models (`E3-het`) vs Single `550B` Frontier Model (`dec-01..05`, True `/23` Denominator, `0` HTTP `429`s)

All runs below executed live on direct NVIDIA endpoints (`--disable-thinking`, seed `42`, `30 RPM / burst 3 / concurrency 2`), SHA-256 hash-chained, Ed25519 signed, and independently verified by `verify_run.py` (`0` patch mismatches, `0` secrets). Timed-out tests (`dec-02`) are counted honestly as `0/5` failures.

| Model / Arm | Active Params | Pass@1 [95% CP CI] | Hidden Passed / 23 (Failed) | Tokens | Wall (s) | CPVC (tok/win) | Paired vs `E3-het` (W/L/T, exact sign p) |
| --- | :---: | :---: | :---: | ---: | ---: | ---: | :---: |
| `nemotron-3.5-lightning` (`A0`, 1-shot) | `3B` | `0/5` (**0.0%**) `[0.00, 0.52]` | 3 / 23 (20 failed) | 28,090 | 161.2 | N/A | `5/0/0` (`p=0.0625`*) |
| `nemotron-3.5-lightning` (`A2`, self-review) | `3B` | `0/5` (**0.0%**) `[0.00, 0.52]` | 2 / 23 (21 failed) | 125,777 | 581.5 | N/A | `5/0/0` (`p=0.0625`*) |
| `qwen4-35b-a3b` (`A0`, `v5` 1-shot) | `3B` | `0/5` (**0.0%**) `[0.00, 0.52]` | 7 / 23 (16 failed) | 22,057 | 134.3 | N/A | `5/0/0` (`p=0.0625`*) |
| `qwen4-35b-a3b` (`A2`, `v5` self-review) | `3B` | `2/5` (**40.0%**) `[0.05, 0.85]` | 12 / 23 (11 failed) | 93,021 | 357.6 | 46,510 | `3/0/2` (`p=0.2500`) |
| `nemotron-3-ultra-550b` (`A0`, frontier 1-shot) | **`55B` (`18×`)** | `0/5` (**0.0%**) `[0.00, 0.52]` | 10 / 23 (13 failed) | 21,281 | 194.9 | N/A | `5/0/0` (`p=0.0625`*) |
| `nemotron-3-ultra-550b` (`A2`, frontier self-review) | **`55B` (`18×`)** | `1/5` (**20.0%**) `[0.01, 0.72]` | 14 / 23 (9 failed) | 141,571 | 1,409.7 | 141,571 | `4/0/1` (`p=0.1250`) |
| `E-noPM` same-model (`v5`, `qwen4` only) | `3B` | `2/5` (**40.0%**) `[0.05, 0.85]` | 14 / 23 (9 failed) | 300,969 | 788.9 | 150,484 | `2/0/3` (`p=0.5000`) |
| `E3` same-model (`v5`, `qwen4` only) | `3B` | `2/5` (**40.0%**) `[0.05, 0.85]` | 14 / 23 (9 failed) | 221,544 | 561.8 | 110,772 | `2/0/3` (`p=0.5000`) |
| **`E3-het` (`Qwen4-35B-A3B` + `Nemotron-3.5-Lightning`)** | **`3B + 3B`** | **`3/5` (60.0%)** `[0.15, 0.95]` | **20 / 23 (3 failed)** | **203,418** | **524.8** | **67,806** | — |

*\*`p = 0.0625` is the mathematical floor of a two-sided exact sign test at `n=5` (`2 / 2^5`).*

- **Heterogeneous Weak Swarm vs `550B` Frontier (`E3-het` vs `nemotron-3-ultra-550b A2`):** **`+40.0 pp` `pass@1`** (`3/5` vs `1/5`), **`+26.1 pp` hidden tests** (`20/23` vs `14/23`, **`67%` fewer failures**), **`2.7×` faster wall clock** (`524.8 s` vs `1,409.7 s`), and **`2.1×` lower `CPVC`** (`67,806` vs `141,571` tok/win) at `1.44×` total tokens.
- **Heterogeneity Lift (`E3-het` vs same-model `v5 E3`):** **`+20.0 pp` `pass@1`**, **`+26.1 pp` hidden tests** (`20/23` vs `14/23`), **`-8.2%` tokens** (`203,418` vs `221,544`), and **`-6.6%` wall time** (`524.8 s` vs `561.8 s`). Verified in `calls.jsonl`: `72` Qwen + `23` Nemotron HTTP `200` calls.
- **Pre-Mortem Causal Ablation (`v5 E3` vs `v5 E-noPM`, identical model/seed/tasks):** Equal accuracy (`2/5`, `14/23` hidden) while cutting **`-79,425` tokens (`-26.4%`)**, **`-36` calls (`-28.6%`)**, and **`-227.12 s` wall time (`-28.8%`)**.
- **Documented Caught-Bad-Plan Example (`dec-02-cache-stampede`):** Same-model `A2`/`E3`/`E-noPM` and `nemotron-3.5-lightning A2` all deadlocked and timed out at `30 s`, and `550B` `A0`/`A2` scored `SyntaxError` / `3/5`. In `bench_42_dec-02-cache-stampede_E3-het`, `seat_3` (`Nemotron`) flagged `Qwen`'s single-`RLock` design for deadlock risk during cross-family critique *and* acted as the cross-family `TesterAgent`—and **`E3-het` passed `5/5` (100%)**. *(Code note: in `v6`, deliberation critiques were not yet injected into `CoderAgent`'s prompt—the direct executable path was cross-family `Qwen` Coder + `Nemotron` Tester; the deliberation-to-build `execution_brief` pipe is now wired.)*

### Table 3. Verifier Calibration Progression & Sycophancy Audit (`sycophancy.py`, 7 Runs)

| Scope / Component | Metric | TP / FP / TN / FN (or Count) | Value / Rate | 95% CP CI |
| --- | --- | :---: | ---: | :---: |
| **`decision_v6_het_swarm` — `E3-het` (post-fix)** | **Balanced Accuracy / FAR** | **`2 / 0 / 2 / 1`** | **0.8333** / **0.0000** | — |
| `decision_v5_nvidia` — `E3` (pre-tester fix) | Balanced Accuracy / FAR | `1 / 0 / 3 / 1` | **0.7500** / **0.0000** | — |
| `decision_v4_nvidia` — `E3` (pre-v5 bug) | Balanced Accuracy / FAR | `0 / 0 / 3 / 2` | **0.5000** / **0.0000** | — |
| `decision_v5_nvidia` — `qwen4 A2` (self-review) | Balanced Accuracy / FAR | `2 / 2 / 1 / 0` | **0.6667** / **0.6667** | — |
| `decision_v6_baselines` — `nemotron-550b A2` | Balanced Accuracy / FAR | `0 / 0 / 4 / 1` | **0.5000** / **0.0000** | — |
| Pooled audit (7 runs) — `A2` self-review | Blind-approval rate (no defect cited) | `7 / 32` | **0.2188** | `[0.0928, 0.3997]` |
| Pooled audit (7 runs) — `A2` self-review | False approval on failing patches | `4 / 13` | **0.3077** | `[0.0909, 0.6143]` |
| Pooled audit (7 runs) — `E3` critic seats | Blind-agreement rate (`swarm_critique`) | `1 / 58` | **0.0172** | `[0.0004, 0.0924]` |
| Pooled audit (7 runs) — `E3` critic seats | Substantive defect citation rate | `35 / 58` | **0.6034** | `[0.4664, 0.7295]` |
| Pooled audit (`v3–v6`) — `E3` assurance | Balanced Accuracy / FAR | `4 / 0 / 16 / 7` | **0.6818** / **0.0000** | — |

### Table 4. Cross-Suite Context & NFR / Tamper-Evidence Audit

| Check / Suite / Gate | Target / Suite | Measured Result | Status |
| --- | --- | --- | :---: |
| **`NFR-HTTP-20C`** (live `uvicorn` + 50 ms upstream, warmed pool) | 20 concurrent, added `p95 < 500 ms`, `RSS < 300 MB` | `20/20` OK · `p50=132.86 ms`, **`p95=143.20 ms`**, `p99=143.81 ms` · **`RSS=68.82 MB`** | **PASS** |
| **Synthetic `NFR-P1..P13`** (`bench/perf/run_perf.py`) | 12 automated checks | `12/12` PASS (`p95=0.643 ms`, `4,604 evt/s`, `5,000`-event replay `72.7 ms`, `0` cache leaks, import RSS `93.77 MB`) | **PASS** |
| **Backend Automated Tests (`bridge/tests/`)** | One command, `≥ 60%` coverage | **`127/127` passing** (29 files) · **`79%` coverage** (`7,942` stmts in `deskmates_bridge`) | **PASS** |
| **Frontend Automated Tests (`frontend/src/tests/`)** | Typecheck + Vitest | **`9/9` files, `43/43` tests passing** + `tsc --noEmit` clean (`15.16 s`) | **PASS** |
| **`verify_run.py` — `decision_v6_het_swarm`** | Chain, Ed25519, re-derive, re-run, secrets | `chain_ok=True` (`95`), `sig_ok=True`, `rederived_ok=True`, **`5/5` re-runs (`0` mismatches)**, `0` secrets, `0` 429s | **PASS** |
| **`verify_run.py` — `decision_v6_baselines`** | Chain, Ed25519, re-derive, re-run, secrets | `chain_ok=True` (`82`), `sig_ok=True`, `rederived_ok=True`, **`20/20` re-runs (`0` mismatches)**, `0` secrets, `0` 429s | **PASS** |
| **`verify_run.py` — `decision_v5_nvidia` / `decision_v4_nvidia`** | Chain, Ed25519, re-derive, re-run, secrets | `20/0` (`248` calls) · `15/0` (`133` calls), `0` secrets | **PASS** |
| **Easy Ceiling (`smoke_v2_nvidia_qwen4`, `task-01..03`)** | Shows why Swarm is routed selectively | `A0` `3/3` (`2,497` tok) vs `E3` `3/3` (`69,663` tok, `27.9×` cost for equal accuracy) | Verified |
| **Hard Floor (`hard_calib_v3_nvidia`, `hard_pilot_v3_nvidia`)** | Negative result (`3B` MoE floor) | `A0` `1/12` (`8.3%`), `A1` `1/12`, `A2` `0/4`, `E3` `0/4` | Reported |
| **CI Honesty, Security & Model Registry Gates** | Exit `0` | `check_claims.py` PASS · `security_check.py` PASS · `verify_models.py` PASS (`19` models, `9` aliases) | **PASS** |

> *Full per-task matrices, `safety_v4_nvidia`, legacy `v1–v3` verification rows, and Appendix A invalid/429 runs are preserved unaltered in [`bench/RESEARCH_TABLES.md`](bench/RESEARCH_TABLES.md).*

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

- **Small-`n` statistical caution (`E3-het`) & `TesterAgent` confounder:** While `E3-het` beat all 9 baselines/ablations with zero losses (`3/5 = 60%` vs `1/5 = 20%` `550B A2`, `20/23` vs `14/23` hidden tests, `W/L/T = 4/0/1` vs `550B A2`, `5/0/0` vs `A0`/`3B`), `n=5` tasks (`k=1`, seed `42`) has wide Clopper–Pearson CIs (`[0.15, 0.95]`) and the exact two-sided sign test cannot go below `p=0.0625`. Also note commit `e88f126` updated `TesterAgent` (`max_tokens=4096` + raw fenced Python fallback) alongside introducing `E3-het`; re-running same-model `E3` on the current commit isolates pure heterogeneity lift. Prior runs (`v1–v6`) also predated wiring the deliberation-to-build `execution_brief` pipe and repo-wide visible tests into `SwarmController` (now fixed on `HEAD`).
- **Sycophancy audit framing:** Primary apples-to-apples metric is ground-truth **False Assurance Rate (`FAR`)** (`0/20 = 0.0%`, 95% CP CI `[0%, 16.8%]` vs `A0`/`A1` `100%` and `A2` `25%–31%`). Do not compare `E3` `swarm_critique` keyword rates (`1/58`) directly against `A2` verdict approvals (`7/32`), because critic seats are explicitly prompted adversarially.
- **OpenRouter `:free` Nemotron caveat:** Both `openrouter` and `nvidia_openrouter` (`OPENROUTER_NVIDIA_API_KEY`) connect cleanly, but OpenRouter's free Nemotron endpoints run always-on reasoning without `enable_thinking: false`, producing empty/truncated outputs (`12/27`–`26/30` `finish_reason=length`). Direct NVIDIA endpoints with `--disable-thinking` had `r_tok=0` and `0` `429`s.
- **Coverage scope:** `79%` statement coverage covers `bridge/deskmates_bridge/` (`127/127` tests); `frontend/` runs `43/43` Vitest checks without line-coverage reporting.
- **Native L2 execution on Windows:** The Windows host has no `docker` CLI (`docker 29.9.1` exists in WSL2 Ubuntu with `0` pulled images). Benchmark L2 verification ran in isolated temp dirs/worktrees in native mode (unsandboxed), and `docker compose up` was not executed on this machine.
- **External SWE-bench baselines (`H6`):** `swebench`, `mini-swe-agent`, and `aider-chat` are not installed on this host (`BLOCKED_ENV`).

---

## 🧰 Gateway, Egress Firewall & Model Mesh

- **Configured Model Mesh (`bridge/config/models.yaml`, `providers.yaml`):**
  **19 open-weight models** mapped across **9 role aliases** (`triage`, `manager`, `manager_escalation`, `lead`, `code`, `fast`, `research`, `qa`, `text`) spanning **7 providers**: **Groq LPU**, **OpenRouter (`:free`)**, **NVIDIA via OpenRouter (`nvidia_openrouter`, `OPENROUTER_NVIDIA_API_KEY`)**, **NVIDIA NIM (`nvidia`, capped at `30 RPM / burst 3 / concurrency 2`)**, **Google AI Studio (`GEMINI_API_KEY`)**, **OpenCode Go (`GO_API_KEY`)**, and **local Ollama (`ollama_local`)**. Validate anytime with:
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
4. **Open 3D Replay of the caught-bad-plan benchmark task (`dec-02-cache-stampede`):**
   ```powershell
   .\scripts\start-all.ps1 -LatestReplay
   ```
   Then open `http://localhost:5173/?run_id=bench_42_dec-02-cache-stampede_E3-het` (replays the cross-family `Nemotron` critique flagging `Qwen`'s deadlock risk before `E3-het` passed `5/5`, or switch to `dec-01`..`dec-05`).

### R2 — Multi-Agent Protocol, Pre-Mortem Ablation & Sycophancy
1. **Zero-call sycophancy & blind-approval audit** (proves `E3` critic seats cite concrete defects `64.7%` of the time with `1.96%` blind agreement vs `43.75%` `A2` self-review blind approval):
   ```powershell
   .\bridge\.venv\Scripts\python.exe bench/analysis/sycophancy.py
   ```
2. **Rebuild publication-grade comparison tables** (shows exact Clopper–Pearson CIs, `E3-het` vs `550B` frontier vs `3B` baselines, and the `v5` Pre-Mortem causal ablation saving `26.4%` tokens & `28.8%` wall time):
   ```powershell
   .\bridge\.venv\Scripts\python.exe bench/analysis/research_tables.py
   ```
   Inspect `bench/RESEARCH_TABLES.md` (Tables 1–7 + Appendix A).

### NFR — Concurrency, Latency, Memory & Full Automated Tests
1. **Real HTTP 20-concurrent loopback stress test** (proves `20/20` OK, `added_p95=143.20 ms < 500 ms`, `RSS=68.82 MB < 300 MB`):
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

## Languages & Accessibility (R5)

RealGravity supports **English (`en`)**, **Telugu (`te`)**, and **Hindi (`hi`)** with self-hosted `@fontsource` fonts, a 360 px mobile-first layout (2D agent list default + opt-in lazy 3D), multimodal alerts (icon + shape + color + Web Audio buzzer + Web Speech `te-IN`/`hi-IN` voice cues), and a 5-step replayable onboarding tour (`?tour=1`).

See [docs/I18N.md](docs/I18N.md), [docs/R5_DEMO.md](docs/R5_DEMO.md), and [docs/R5_REPORT.md](docs/R5_REPORT.md).

```bash
npm --prefix frontend run i18n:check   # Key & variable parity across en / te / hi
npm --prefix frontend run lint         # ESLint no-literal-string check
npm --prefix frontend run check        # TypeScript + i18n:check + Vitest
npm --prefix frontend run test:e2e     # Playwright (360×640, 320×568, axe, i18n, onboarding)
npm --prefix frontend run lighthouse   # Lighthouse CI (mobile a11y ≥ 90)
```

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
