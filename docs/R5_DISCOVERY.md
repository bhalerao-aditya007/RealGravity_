# R5 Discovery — RealGravity Frontend (Phase 0)

> Generated directly from repository inspection on `main` (`d7e7187`).
> Differences from the R5 spec assumptions are explicitly flagged below.

## 1. Stack, Framework, Build & Styling

| Item | Actual in Repo |
|---|---|
| Package name | `deskmates` (`frontend/package.json`) |
| Framework | React `18.3.1` + TypeScript `5.6.2` |
| Build tool | Vite `5.4.8` (`@vitejs/plugin-react` `4.3.2`) |
| Router | **None** (no `react-router`). Navigation is state-driven via Zustand `useStore().phase` (`'landing' \| 'workspace'`) and `appMode` (`'office' \| 'swarm'`), plus in-workspace overlays/drawers/modals (`reportOpen`, `settingsOpen`, `inspectorOpen`, `drawerOpen`, `prOpen`, `adminOpen`, `planReview.active`, `premortem.active`). |
| State management | Zustand `4.5.5` (`src/state/store.ts`, `src/auth/authStore.ts`) |
| CSS approach | Tailwind CSS `3.4.13` (`tailwind.config.js`, `postcss.config.js`) + small global stylesheet `src/index.css` |
| Component library | **Custom** (inline SVG icons in `src/ui/Icons.tsx`, Framer Motion `11.11.9`) |
| 3D / Canvas | Three.js `0.169.0`, `@react-three/fiber` `8.17.10`, `@react-three/drei` `9.114.3` |
| Data / Export / Validation | Zod `3.23.8`, `@dagrejs/dagre` `1.1.4`, `jspdf` `2.5.2`, `jszip` `3.10.2`, Firebase `11.0.0` |
| Tests | Vitest `2.1.2` (`environment: 'node'`, `include: ['src/tests/**/*.test.ts']`), **no ESLint, no Playwright, no LHCI yet** |
| Fonts | Currently loaded from Google Fonts CDN in `frontend/index.html` (`Space Grotesk`, `Inter`, `JetBrains Mono`) — must be kept safe offline/CSP for Telugu/Hindi via `@fontsource`. |
| Android native client | **None** found in repo (no `.kt`, `.java`, `AndroidManifest.xml`, or Gradle files). |
| Config file | `frontend/src/config/office.ts` exists (triage task classes, status colors, departments). |
| CI workflow | `.github/workflows/ci.yml` runs `npm --prefix frontend ci --no-audit --no-fund` and `npm --prefix frontend run check`. |

### Key Differences from R5 Spec Assumptions
1. **No URL-based router.** Screens are controlled by Zustand state (`phase`, `appMode`, modal flags) and query param `?run_id=`. We will support optional `?view=`/`?screen=` & `?tour=1` query params for deep-linking/testing/Lighthouse/Playwright while preserving existing state flow cleanly.
2. **Existing voice code (`src/services/voiceTTS.ts`)** references `import.meta.env.VITE_ELEVENLABS_API_KEY` (client-side external API call). R5 does **not** use ElevenLabs and keeps it strictly untouched/out of the alert pipeline; R5's new `src/audio/speech.ts` strictly uses browser `window.speechSynthesis` (no secrets shipped to the browser).
3. **Existing sound module (`src/sim/sound.ts`)** provides tiny sine blips (`ping`, `tick`). R5 adds `src/audio/cues.ts` for full severity-differentiated Web Audio cues, unlock gating, volume control, vibration, and critical buzzer repeat loops.
4. **No separate "runs list" route exists.** Past runs appear in `Landing.tsx` inside the `replay` mode selector. We will ensure that list is localized and mobile-friendly.
5. **No separate "settings/ops" route exists.** Settings is `SettingsModal.tsx` and ops/audit is `AdminPanel.tsx` / `PrCiPanel.tsx`.
6. **Backend events already carry stable machine-readable `type` strings and structured payloads** (`schema/events.schema.json` + `src/api/types.ts` Zod schemas, including `permission.requested.risk_level`, `run.error.recoverable`, `assurance.case_ready.passed`, `gate.state.backoff_active`). **No backend changes are required under Section 9.**

---

## 2. Screen / Overlay Inventory

| Logical screen / query hook | Component file | Purpose | Main screen? |
|---|---|---|---|
| Login / Session gate | `src/auth/AuthGate.tsx` | Firebase Auth sign-in/up (bypassed when `USE_MOCK=true`) | Yes |
| Landing / Task creation | `src/ui/Landing.tsx` | Goal input, voice input, mode switch (Office/Swarm), replay run selector, model/profile/color | Yes |
| Workspace (Office run view) | `src/ui/Workspace.tsx`, `src/three/OfficeCanvas.tsx`, `src/ui/LeftPanel.tsx`, `src/ui/Toolbar.tsx`, `src/ui/EventLog.tsx`, `src/ui/Minimap.tsx`, `src/ui/TriageBanner.tsx` | Live/replay 3D Office, Task DAG, Team Org, Blackboard, Event Log, Diya directive bar | Yes |
| Workspace (Swarm run view) | `src/swarm/SwarmCanvas.tsx`, `src/swarm/SwarmPanel.tsx` | Swarm Hall 3D view, phase stepper, stats, leaderboard, transcript, synthesis | Yes |
| Plan Review / Approval | `src/ui/PlanReview.tsx` | DAG review, plan markdown, team summary, approve / replan / cancel | Yes |
| Pre-Mortem Card | `src/ui/PreMortemCard.tsx` | Blind pre-mortem failure selection | Yes |
| Permission Prompt | `src/ui/PermissionPanel.tsx` (upgraded with `AlertCenter`) | Risk-tiered approval dialog (once / always / reject) | Yes |
| Result / Deliverables / Assurance | `src/ui/ReportView.tsx`, `src/ui/AssuranceView.tsx` | Executive report markdown, code files viewer, ZIP/MD/PDF export, Ed25519 assurance case | Yes |
| Inspector | `src/ui/Inspector.tsx` | Agent details, live terminal, file edits, branch merge/discard | Yes |
| Compute & Cost Drawer | `src/ui/ComputeDrawer.tsx` | Metrics, concurrency gate gauge, provider lanes, FinOps cost | Yes |
| Settings & Team Studio | `src/ui/SettingsModal.tsx`, `src/ui/TeamStudio.tsx` | General/a11y/language/sound/voice settings + team customization | Yes |
| PR / CI Panel | `src/ui/PrCiPanel.tsx` | Pull request state, CI rounds, open/merge/approve actions | Yes |
| Admin & Audit Panel | `src/ui/AdminPanel.tsx` | User role management, audit chain verify, audit log table | Yes |
| Voice Input Button | `src/ui/VoiceButton.tsx` | Microphone dictation button | Shared control |

---

## 3. Hard-Coded String Inventory (Phase 0 Scan)

Regex scan across `frontend/src/**/*.{ts,tsx}` (excluding `tests/` and `mock/`):

| File | JSX Text Hits | Attrs (`title`/`placeholder`/`aria-label`/`alt`) | `alert`/`confirm`/`prompt` | Total |
|---|---:|---:|---:|---:|
| `src/ui/Inspector.tsx` | 15 | 0 | 0 | 15 |
| `src/ui/AdminPanel.tsx` | 12 | 1 | 0 | 13 |
| `src/ui/ComputeDrawer.tsx` | 12 | 0 | 0 | 12 |
| `src/swarm/SwarmPanel.tsx` | 11 | 0 | 0 | 11 |
| `src/ui/PlanReview.tsx` | 6 | 1 | 1 (`window.confirm`) | 8 |
| `src/ui/Toolbar.tsx` | 1 | 7 | 0 | 8 |
| `src/ui/EventLog.tsx` | 3 | 5 | 0 | 8 |
| `src/ui/TeamStudio.tsx` | 5 | 1 | 2 (`alert`) | 8 |
| `src/ui/ReportView.tsx` | 5 | 2 | 0 | 7 |
| `src/ui/Landing.tsx` | 6 | 1 | 0 | 7 |
| `src/ui/PreMortemCard.tsx` | 5 | 0 | 0 | 5 |
| `src/ui/PrCiPanel.tsx` | 4 | 0 | 0 | 4 |
| `src/ui/SettingsModal.tsx` | 4 | 0 | 0 | 4 |
| `src/ui/Workspace.tsx` | 4 | 0 | 0 | 4 |
| `src/auth/AuthGate.tsx` | 2 | 2 | 0 | 4 |
| `src/ui/PermissionPanel.tsx` | 3 | 0 | 0 | 3 |
| `src/ui/LeftPanel.tsx` | 0 | 3 | 0 | 3 |
| `src/ui/AssuranceView.tsx` | 3 | 0 | 0 | 3 |
| `src/ui/TriageBanner.tsx` | 3 | 0 | 0 | 3 |
| `src/ui/DagView.tsx` | 1 | 0 | 0 | 1 |
| `src/ui/VoiceButton.tsx` | 0 | 1 | 0 | 1 |
| `src/ui/Minimap.tsx` | 1 | 0 | 0 | 1 |

*(Note: regex counts under-count ternary/template-literal JSX strings and JS toast/log strings in `src/state/events.ts`, `src/auth/apiFetch.ts`, and `src/state/engine.ts`, all of which will be extracted during Phase 1.)*

Native blocking dialogs found:
- `src/ui/PlanReview.tsx:52`: `window.confirm(...)` — replace with accessible in-app confirmation dialog.
- `src/ui/TeamStudio.tsx:145,149`: `alert(...)` — replace with accessible translated alerts.

---

## 4. WebSocket & Event Consumption

- **Connection:** `src/api/client.ts` (`HttpStream`) opens `/ws/events?run_id=...&token=...` (validated via Zod in `src/api/types.ts`).
- **Central dispatcher:** `src/state/events.ts` (`applyEvent(e: Envelope, instant = false)`) handles all event types including:
  - `permission.requested`, `permission.resolved`
  - `run.error`, `run.pause_requested`, `run.paused`, `run.resumed` (missing `run.cancelled` & `system.halted` switch cases — will add!)
  - `validation.failed`, `validation.passed`
  - `task.rework`, `task.failed`, `task.completed`
  - `swarm.watchdog`, `protocol_violation`, `swarm.egress`
  - `plan.review_requested`, `plan.edited`, `plan.approved`
  - `swarm.premortem_started`, `swarm.premortem_reason`, `swarm.premortem_clustered`, `swarm.premortem_selected`
  - `agent.break_start`, `assurance.case_ready`, `result.final`
  - `llm.call_failed`, `gate.state` (`backoff_active`)
- **Alert hook point:** `applyEvent()` when `!instant` (so replay seeks do not spam buzzers/TTS) will emit structured alerts into the central `useAlerts()` store via `src/alerts/eventMap.ts`.

---

## 5. 3D / Canvas Usage & Mobile Impact

- **`src/three/OfficeCanvas.tsx`**: R3F `<Canvas shadows dpr={[1,1.5]} gl={{ antialias, powerPreference: 'high-performance' }}>` with `OrbitControls`, `StaticOffice`, `Doors`, `Chairs`, `WhiteboardSync`, `AgentsLayer`, `FxLayer`, `LabelsLayer`. Heavy on low-end phones (continuous `useFrame` loop + WebGL + shadow maps 1024–4096).
- **`src/swarm/SwarmCanvas.tsx`**: R3F `<Canvas shadows dpr={[1,1.5]}>` with 2048px shadow map, `HallProps`, `IdeaBoard`, `SwarmAgents`.
- **R5 Plan:** Lazy-load both canvases with `React.lazy()` + `<Suspense>`. On viewports `<= 767px`, default to a lightweight **2D agent list / status timeline** (and 2D Swarm summary) with an explicit **"View 3D"** opt-in button. When 3D is active on mobile/low-end devices, disable shadows/antialias and cap DPR at 1.

---

## 6. Baseline Measurements (360px & Lighthouse)

> **Environment blocker noted during Phase 0:** The pre-existing `frontend/node_modules/` directory on this Windows host was incomplete (no `.bin/` directory, leftover dotted temp folders from an interrupted install). An attempted `npm ci` left two exiting kernel-I/O-pending processes (`node` / `cmd`) temporarily holding `frontend/node_modules` locked (`Access denied` on rename). Baseline Lighthouse/Playwright capture in `docs/r5-evidence/baseline/` is **pending** a clean `node_modules` install on a non-locked directory (or host reboot / separate CI runner). No scores are fabricated or guessed.

Static baseline audit issues found:
- `index.html` lacks a skip link (`Skip to content`), `<main>` landmark, and self-hosted Telugu/Devanagari fonts.
- `Toolbar.tsx` uses `overflow-x-auto no-scrollbar` and multiple `px-2 py-1` buttons well below 44×44 px touch targets.
- `LeftPanel.tsx` (`w-84 lg:w-92`), `SwarmPanel.tsx` (`w-80`, `w-56` roster), `Workspace.tsx` (`w-96`, `w-[560px]`), `PermissionPanel.tsx` (`w-96 bottom-52 left-4`), `Inspector.tsx` (`w-80`), `ComputeDrawer.tsx` (`w-80`), `SettingsModal.tsx` (`w-[480px]`), `TeamStudio.tsx` (`w-96`), `TriageBanner.tsx` (`max-w-[560px] left-[44%]`) will overflow or overlap severely at **360×640**.
- `AuthGate.tsx` uses `h-screen w-screen` instead of `min-h-[100dvh] w-full`.
- `Landing.tsx` uses `overflow-x-hidden` on root scroll container (masks overflow rather than fixing it) and `px-8` horizontal padding.
- `EventLog.tsx` (`h-44`) is tightly packed horizontally and overflows on narrow screens.
- `PlanReview.tsx` splits `w-1/2` / `w-1/2` side-by-side with no responsive stack below `md`.
- `ReportView.tsx` uses `grid-cols-12` (`col-span-4` / `col-span-8`) and `p-6` modal padding on mobile, plus `max-w-[340px]` path truncation.
- `AdminPanel.tsx` and `PrCiPanel.tsx` render wide tables/rows without responsive mobile cards.
- Tiny font sizes (`text-[8px]`, `text-[9px]`, `text-[10px]`, `text-[11px]`) appear extensively across UI components, harming readability (especially for Telugu/Devanagari glyphs which need larger font size and `line-height >= 1.5`).
- Icon-only buttons (`Toolbar.tsx` settings button, `SettingsModal.tsx` close button, `ReportView.tsx` close button, `Inspector.tsx` close button, `PlanReview.tsx` close/delete buttons, `AdminPanel.tsx` close, `PrCiPanel.tsx` close) lack translated `aria-label`s.
- `AuthGate.tsx` email/password inputs lack `<label>` elements; `Landing.tsx` mode/profile controls lack accessible group labels; `Toolbar.tsx` accent `<label>` lacks accessible text.
- Color contrast issues: `text-ink/40` and `text-ink/45` on `#FAF7F2` fall well below WCAG AA 4.5:1.
- `Landing.tsx` & `Workspace.tsx` use light-only palette without honoring `prefers-color-scheme` or `prefers-reduced-motion` consistently.
