# RealGravity: Comprehensive Upgrade, Bug-Fix & Universal IDE Integration Plan (Approach B)

> **Status:** Draft for Review & Approval (No code modified yet)  
> **Goal:** Complete unexecuted items from [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md), fix all verified architectural/runtime bottlenecks, integrate the highest-leverage AI-systems upgrades (**#9 Semantic Cache**, **#10 Complexity Router**, **#11 Edge Fallback**, **#12 Pareto Evals**, **#4 Structured Schema/Grammar Guard**), and expose **all** RealGravity features to **any IDE or AI IDE** (VS Code, Cursor, Windsurf, Antigravity, Cline, Zed) via **Approach B (Universal MCP Server + Live Workspace Engine + On-Demand 3D View)**.

---

## 1. Unexecuted & Partially Executed Items from the Existing Plan

Cross-checking [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md) and [frontend/docs/REALGRAVITY_INTEGRATION.md](frontend/docs/REALGRAVITY_INTEGRATION.md) against the current codebase shows the following items still need completion:

### A. Deferred Post-G1 Work Packages (`WP-17` to `WP-25`)
| WP | Planned Scope | Current State on Disk | Required Action |
| :--- | :--- | :--- | :--- |
| **`WP-17`** | MicroVMs / Host Hardening (`--docker` isolation for verification) | `SandboxedTestRunner(use_docker=False)` is hardcoded off in `bridge/deskmates_bridge/swarm/controller.py#L156`. | Make `use_docker` configurable via `Settings` / env (`REALGRAVITY_DOCKER_SANDBOX`) with a warm reusable container pool (`docker exec`) and safe fallback. |
| **`WP-18`** | Live OpenCode `/internal/*` Hooks & Per-Worker Worktrees | `backend/plugins/deskmates/index.ts` posts to `/internal/permission`, `/internal/compaction`, and `/internal/tool`, **but `bridge/deskmates_bridge/swarm/api.py` has zero `/internal/*` routes**. Worktree orchestration from `REALGRAVITY_INTEGRATION.md` is not wired. | Implement `/internal/permission`, `/internal/compaction`, `/internal/tool` on `:8000`, wire `git worktree` isolation (`agent/<ts>/<agent_id>`), and tail `.agent/audit.jsonl` for live `file.edit` events. |
| **`WP-19`** | Declarative Policy Engine (Cedar/OPA-style) | Currently relies on hardcoded `EgressFirewall` rules (`P` vs `R`) and `backend/plugins/deskmates/risk.ts`. | Add declarative policy rules (`policy.yaml` / OPA-compatible evaluator) for file paths, commands, and provider egress decisions. |
| **`WP-22`** | FinOps / Observability Console | Token metrics exist in memory/SQLite, no OpenTelemetry traces or live cost-per-run dashboard. | Add OpenTelemetry spans/metrics export + FinOps cost/savings breakdown (cache savings + complexity routing savings) in `ComputeDrawer`. |
| **`WP-23`** | 3D Performance Overhaul | Procedural geometry re-renders/loops without full instancing/LOD batching on 50-agent halls. | Optimize `SwarmAgents.tsx` / `StaticOffice.tsx` with instanced meshes and throttled label projections. |
| **`WP-24..25`** | Packaging & Bandit Static Security Scan | No `bandit` CI gate or standalone installable bundle. | Add `bandit` check to `.github/workflows/ci.yml` and clean CLI/MCP packaging entrypoints. |

### B. Partially Implemented Items in `WP-06`, `WP-08`, `WP-13`, `WP-15/16`
1. **`WP-06` Async SQLite Writer Queue:** `IMPLEMENTATION_PLAN.md` specifies *"SQLite WAL mode with a thread-safe single writer lock/queue"*, but `bridge/deskmates_bridge/swarm/store/repo.py` currently runs synchronous `sqlite3` calls under `threading.RLock()` directly on the FastAPI event loop.
2. **`WP-08` Full Office Mode Port:** `bridge/deskmates_bridge/office/runner.py` currently runs only a hardcoded 2-step `T1 -> T2` pipeline writing into `output/<slug>_<run_id>/`, without dynamic DAG execution, multi-worker `git worktree` edits on target repos, or real test execution.
3. **`WP-13` L0 Multi-Language Verification & Patch Application:**
   - `VerificationPipeline.verify_l0` (`bridge/deskmates_bridge/swarm/verify/pipeline.py#L126-L140`) only runs `ast.parse` on `.py` files—missing TypeScript/JS checks (`tsc --noEmit`) and `git apply --check` in a scratch worktree.
   - `SwarmController.run_build_phase` verifies `cell_patches` in temp dirs and stores them in SQLite/report, without applying merged verified patches onto the target workspace (`root_path`).
4. **`WP-15` / `WP-16` Eval Depth (`>= 20–30` Tasks):** `CLAIMS.md` is currently `preliminary` (`10` tasks), and `neff.py` enforces `MIN_TASKS_FOR_NEFF = 30`. Expand `backend/evals/tasks/` to 20–30 multi-file Python/TS tasks.

---

## 2. Verified Codebase Bottlenecks & Bugs to Fix

Every item below was observed directly in the current source files and must be resolved for production stability and IDE responsiveness:

| # | Bottleneck / Bug | Exact Location | Concrete Fix |
| :--- | :--- | :--- | :--- |
| **B1** | **Per-Call `httpx.AsyncClient` + Non-Streaming 15s Timeout** | `bridge/deskmates_bridge/gateway/upstream.py#L19-L53` | Maintain a shared persistent `httpx.AsyncClient` with `Limits(max_keepalive_connections=32, max_connections=64)` on app/gateway lifespan. Add SSE `stream=True` support so slow reasoning models do not hit the 15s total read timeout and token streams reach the IDE/UI live. |
| **B2** | **Sequential Build Cells & $O(\text{Tests} \times \text{Mutants})$ Cold Subprocess Spawning** | `bridge/deskmates_bridge/swarm/controller.py#L584-L639`, `verify/mutation.py#L120-L132`, `verify/pipeline.py#L62-L91` | Run cells with disjoint `write_set`s concurrently via `asyncio.gather`/`WaveDispatcher`. Replace cold `pytest` subprocess spawning per `(test, mutant)` pair with a batched worker runner (or warm Docker container via `docker exec`). |
| **B3** | **Synchronous `sqlite3` + Coarse `RLock` Blocking FastAPI Event Loop + In-Memory State** | `bridge/deskmates_bridge/swarm/store/repo.py#L21-L35`, `swarm/api.py#L30-L80` | Move SQLite writes off the event loop via `aiosqlite` or a dedicated single-writer `asyncio.Queue` batcher. Persist active run metadata & config in SQLite so restarts do not orphan runs. |
| **B4** | **`ProviderLane` 20 Hz Polling, $O(N)$ Queue Scans & Harsh AIMD Recovery** | `bridge/deskmates_bridge/gateway/lane.py#L154-L214` | Replace `waiters` list scans + `poll_s=0.05` spinning with `heapq` + exact wake-up sleep duration (`min(token_refill_eta, tpm_window_eta)`). Soften AIMD recovery (e.g., `+0.05`–`+0.10` or exponential recovery after cooldown) instead of needing 25 consecutive successes after one 429. |
| **B5** | **~30× Token Burn in Swarm Arm & Hardcoded 2-Step `OfficeRunner`** | `CLAIMS.md#L18-L22`, `controller.py#L35-L51`, `office/runner.py#L228-L278` | Replace naive keyword/word-count `classify_swarm_worthiness` with Complexity Router (**#10**) + Semantic Cache (**#9**). Upgrade `OfficeRunner` to dynamic Manager DAG + `SandboxedTestRunner` + real target-workspace patching. |
| **B6** | **Fragile Regex JSON Extraction & Silent Fallbacks** | `controller.py#L502-L514`, `office/runner.py#L215-L249`, `upstream.py#L77-L82` | Replace `re.search(r"\{.*\}", ...)` + `except Exception: pass` with provider `response_format` JSON schemas, strict Pydantic validation, and a 1-shot schema-repair retry loop (plus local grammar decoding **#4**). |
| **B7** | **Frontend $O(N^2)$ `runEvents` Array Copies & Full `dagre.layout` Recomputes** | `frontend/src/state/engine.ts#L75`, `frontend/src/ui/DagView.tsx#L17-L27` | Keep full replay tape in a non-reactive ref/buffer (capping reactive Zustand `runEvents` just like `log` at 600). Memoize `dagre.layout(g)` strictly on graph topology (`nodeIds + edges`), not mutable task `progress_pct`/`status`. |
| **B8** | **Fire-and-Forget WebSocket Broadcasts & Missing Backpressure** | `bridge/deskmates_bridge/swarm/api.py#L73-L79, L510-L530` | Give each WebSocket client a bounded `asyncio.Queue` drained by a dedicated per-socket sender task; catch disconnect errors cleanly and drop/resync slow consumers. |
| **B9** | **Coarse `chars / 3.5` Token Estimation & Static Nginx `30r/m` Limit** | `backend/plugins/context/lib.ts#L13`, `backend/docker/llmproxy.conf.template#L7` | Tighten code/JSON token safety factor (e.g., `chars / 2.8` or tokenizer-backed check) to prevent 400s on Groq's `8000` context window; remove the fixed global `30r/m` Nginx cap in favor of `ProviderLane` shaping and add Nginx `keepalive` upstreams. |

---

## 3. Selected High-Feasibility Upgrades Integrated from Your 12 Ideas

### Included in This Roadmap
| Idea | Why Selected & Where It Plugs In | Implementation Plan |
| :--- | :--- | :--- |
| **#10 Multi-Model Complexity & Entropy Router** | Directly solves the 30× token overhead in `CLAIMS.md` Gate G1. | Upgrade `classify_swarm_worthiness` + `ModelRouter` (`bridge/deskmates_bridge/gateway/router.py`) to compute a multi-factor complexity score (AST file/symbol scope, dependency fan-out, prompt ambiguity/entropy, security sensitivity). Route low-complexity cells to `gpt-oss-20b` (`N=1`) and escalate only complex/high-risk tasks to `gpt-oss-120b` / `nemotron-3-ultra-550b` / full Swarm (`N=3..10`). |
| **#9 Semantic AI Gateway & Cache** | `sentence-transformers` is already in `bridge/pyproject.toml#L24`; `Gateway.call` is already a single choke point. | Add `SemanticCache` before `ProviderLane.acquire()` using local embeddings + SQLite vector/cosine lookup (`similarity >= 0.98`). **Security invariant:** partition cache keys by `(data_class, privacy_mode, repo_state_hash, temperature==0)` so Class-R private prompts never leak into Class-P cache and stale code edits are never replayed. |
| **#11 WebGPU / Local Edge Fallback** | `CircuitBreaker` + `GATEWAY_DISABLE_HOSTED` + `ollama_local` already exist in `bridge/`. | Wire `ollama_local` (and MLX OpenAI-compatible endpoints on macOS) as automatic terminal failover when all cloud `CircuitBreaker`s trip `open` or offline mode is active. Optionally bundle a WebGPU fallback worker (`@mlc-ai/web-llm`) for browser/webview standalone resilience. |
| **#4 Structured Schema & Grammar Guard (Adapted)** | Fixes `B6` JSON parsing failures on small open-weight/local models. | Enforce OpenAI-compatible `response_format: { type: "json_schema" }` on supported cloud APIs + Pydantic validation/repair, and attach GBNF/`outlines` CFG grammar constraints on the local `llama.cpp`/Ollama fallback path so structured DAGs, ballots, and patches are 100% schema-valid. |
| **#12 Benchmark Teardown & Pareto Curves** | Extends existing `bridge/deskmates_bridge/evals/harness.py`. | Expand `evals/harness.py` to output Pareto datasets & SVG/Markdown charts (**Cost/Tokens vs. Latency/TTFT vs. Pass@1**) comparing `Arm A` (Single Model), `Arm B` (Agentless), `Arm E` (Naive Swarm), and **Arm F (Complexity Router + Semantic Cache)**. |

### Excluded (Wrong Layer / Hardware Scope)
* **#1 Triton Kernel, #2 Disaggregated Prefill/Decode (RDMA), #3 KV-Cache Offloader, #5 MoE Expert-Parallel, #6 FP4 Quantization, #7 Speculative Decoding:** These live inside CUDA/vLLM/SGLang inference engines on multi-GPU H100/L40 clusters, below RealGravity's HTTP control-plane boundary.
* **#8 KEDA GPU Autoscaler:** Deferred unless RealGravity is deployed atop a Kubernetes GPU cluster; `Hub.gate_state()["queue_depth"]` in `lane.py` already exposes the queue-depth metric needed if K8s autoscaling is added later.

---

## 4. Approach B: Universal IDE & AI-IDE Integration Architecture

To make RealGravity plug into **any** IDE or AI IDE (VS Code, Cursor, Windsurf, Antigravity, Cline, Continue, Zed) **so you watch code written, verified, and diffed live inside your IDE while keeping the 3D UI hidden until requested**, we build **two tightly coupled layers**:

### Layer 1: Real-Workspace Execution & Live Diff Engine (`bridge/`)
Currently, `OfficeRunner` writes to `output/` and `SwarmController` only keeps patches in SQLite. We upgrade both to support **`workspace_mode="live_repo"`**:
1. **Isolated Safety Branch / Worktree:** Given any IDE `workspace_root`, RealGravity creates `agent/<run_id>` (or per-worker `git worktree`s under `.deskmates/wt/<run_id>/`) so the user's `main` branch is never corrupted.
2. **Real Patch Application & Verification:** After `L0` (`ast.parse`/`tsc`/`git apply --check`), `L1` (secret/assertion integrity), `L2` (sandboxed `pytest`/`vitest`), and `Mutation Gate` pass, verified diffs are applied onto the active workspace (or staged on `agent/<run_id>` with 1-click apply/rollback).
3. **Why You See Code Happen Live in Any IDE:** As RealGravity writes files to disk in your open workspace, **your IDE's native file watcher, open editor tabs, LSP diagnostics, and Git Source Control diff gutter automatically update in real time**—no proprietary IDE hack required.

### Layer 2: Universal RealGravity MCP Server (`bridge/deskmates_bridge/mcp_server.py`)
We expose **every** RealGravity capability over the **Model Context Protocol (MCP)** (`stdio` transport for local IDEs + optional `Streamable HTTP/SSE` on `:8000/mcp`). Any AI IDE connects with a single standard config block:

```json
{
  "mcpServers": {
    "realgravity": {
      "command": "D:\\...\\bridge\\.venv\\Scripts\\python.exe",
      "args": ["-m", "deskmates_bridge.mcp_server"],
      "env": { "REALGRAVITY_HEADLESS": "1" }
    }
  }
}
```

#### Complete MCP Tool & Resource Surface (100% Feature Parity Inside Any IDE)
| MCP Tool / Resource | RealGravity Feature Exposed Inside Your IDE |
| :--- | :--- |
| `realgravity_run_task` | Runs **Office Mode** or **Complexity-Routed Single/Swarm Build** against the IDE's `workspace_root`, streaming step progress, file edits, and terminal/test output back to the IDE chat. |
| `realgravity_run_swarm` | Runs full **Deliberation + Build Verification Swarm** (`N=3..50`), returning pre-mortem risks, clustered proposals, cross-exam scores, and verified patches. |
| `realgravity_premortem` | Generates & clusters pre-mortem failure modes before code edits; lets the IDE user pick which risks to convert into hard checks. |
| `realgravity_plan_action` | Approves, edits, or replans the generated Task DAG (`plan.approved` / `plan.edited` / `plan.replan`). |
| `realgravity_steer` | Live `pause`, `resume`, `cancel`, or operator `directive` mid-run. |
| `realgravity_permission_respond` | Resolves pending `/internal/permission` risk gates (`once`, `always`, `reject`) directly from the IDE prompt. |
| `realgravity_apply_changes` / `realgravity_rollback` | Merges verified `agent/<run_id>` edits into the IDE workspace or discards/rolls back cleanly. |
| `realgravity_pr_gate` | Runs L0–L2 + AST Mutation Gate + security regex scan on current git diff and outputs a signed Markdown review. |
| `realgravity_verify_assurance` | Verifies the Ed25519 signature & SHA-256 attestation chain (`Claim -> Evidence -> Defeater -> Residual Risk`) for any run. |
| `realgravity_gateway_status` | Shows live provider health, `CircuitBreaker` states, Semantic Cache hit rate, Complexity Router savings, and Edge Fallback status. |
| `realgravity_open_3d_view` *(Tool + Resource)* | Returns the on-demand URL (`http://localhost:5173/?run_id=<id>`) and optionally spawns the frontend dev server **only when requested**—keeping the 3D Office/Swarm Hall hidden during normal coding and instantly inspectable when needed. |

### End-to-End IDE Workflow (How It Feels in Practice)
1. **Default State (3D Hidden):** You open your project in VS Code / Cursor / Windsurf / Antigravity. Only the lightweight MCP server + `:8000` Python bridge run in the background (~zero 3D GPU overhead).
2. **You Prompt in Your IDE:** *"Refactor auth middleware and add integration tests."*
3. **RealGravity Orchestrates & Verifies:**
   - **Complexity Router (#10)** scores the task & chooses optimal open-weight models (or checks **Semantic Cache #9** first; drops to **Edge Fallback #11** if offline/429).
   - **Egress Firewall** redacts/pseudonymizes secrets & blocks Class-R code from unsafe free tiers.
   - **Pre-Mortem + Verification Swarm** writes code in isolated worktrees, runs `L0..L2` + `Mutation Gate`, and streams progress + permission requests straight into your IDE.
4. **Live Code Visibility:** Verified changes appear directly in your IDE's files & Git diff pane so you inspect every line live and accept/rollback.
5. **On-Demand 3D & Cryptographic Proof:** Need to inspect the Task DAG, agent collaboration, or tamper-evident proof? Call `realgravity_open_3d_view` (or open `http://localhost:5173/?run_id=...` in VS Code Simple Browser) to see the live 3D replay + `AssuranceView` backed by SQLite WAL.

---

## 5. Phased Implementation Order (Once Approved)

### Phase 1: Core Bug & Bottleneck Fixes (`B1`–`B9`)
1. Pool `httpx.AsyncClient` + add SSE streaming in `gateway/upstream.py` (`B1`).
2. Replace `ProviderLane` 20 Hz polling with `heapq` + exact wakeups + smoother AIMD (`B4`).
3. Move `SwarmRepository` writes to an async `asyncio.Queue` single-writer / `aiosqlite` + per-WS bounded queues (`B3`, `B8`).
4. Fix JSON schema enforcement + repair retries (`B6`), `runEvents` cap + `DagView` memoization (`B7`), token estimator + Nginx `keepalive` (`B9`).
5. Parallelize disjoint build cells, batch mutation runner processes, and make `use_docker=True` configurable (`B2`, `WP-17`).

### Phase 2: Complete Remaining Plan Items (`WP-08`, `WP-13`, `WP-18`)
1. Add `/internal/permission`, `/internal/compaction`, `/internal/tool` routes to `swarm/api.py` and connect `backend/plugins/deskmates/index.ts` (`WP-18`).
2. Upgrade `OfficeRunner` and `SwarmController` to operate directly on target `root_path` via `agent/<run_id>` branches / `git worktree`s with real `SandboxedTestRunner` + `tsc`/`git apply --check` in `verify_l0` (`WP-08`, `WP-13`).

### Phase 3: AI-Systems Upgrades (`#10`, `#9`, `#11`, `#4`, `#12`)
1. Implement **Complexity & Entropy Router (#10)** in `gateway/router.py` & `controller.py`.
2. Implement data-class-isolated **Semantic Cache (#9)** in `gateway/cache.py` + `repo.py`.
3. Implement **Local / WebGPU Edge Fallback (#11)** + local **GBNF/Schema Guard (#4)**.
4. Expand `evals/harness.py` to 20–30 tasks and generate **Pareto Curves (#12)** in `CLAIMS.md`.

### Phase 4: Approach B — Universal MCP Server & On-Demand 3D Bridge
1. Add `mcp>=1.0` to `bridge/pyproject.toml` and build `bridge/deskmates_bridge/mcp_server.py` wrapping all 11 tools/resources above.
2. Add `?run_id=` deep-link auto-attach in `frontend/src/state/engine.ts` so opening `http://localhost:5173/?run_id=<id>` in any IDE's built-in browser/Simple Browser immediately attaches to the active/completed MCP run.
3. Add end-to-end integration tests (`bridge/tests/mcp/test_mcp_server.py`) verifying an MCP client can launch a run, approve a plan, apply verified code to a temp git repo, verify the Ed25519 Assurance Case, and attach the 3D observer on demand.

---

## 6. Verification Plan (How We Will Prove Everything Works)
* `pytest bridge/tests -v` (all existing unit/contract/gateway/swarm tests + new async SQLite, Semantic Cache, Complexity Router, `/internal/*`, and MCP server tests).
* `npm --prefix frontend run check` (`tsc --noEmit && vitest run`).
* `python scripts/check_claims.py` and `python scripts/verify_models.py`.
* Live end-to-end smoke test: connect an MCP client over `stdio` to `python -m deskmates_bridge.mcp_server`, run a task against a sample git repo, verify live file diffs + `L0..L2` + `Ed25519` assurance signature, and verify optional `:5173/?run_id=...` attachment.
