# R5 Evidence & Verification Results

> **No fabricated results.** Only checks actually executed in this environment are marked PASS; host-blocked checks are listed with exact commands to run on CI or after rebooting to release the locked `frontend/node_modules` handle.

## Executed Checks

| Check | Command | Result | Details |
|---|---|---|---|
| i18n parity, variable parity & source key audit | `node frontend/scripts/i18n-check.mjs` | **PASS** | 10 namespaces, 532 keys verified across `en`, `te`, `hi` (92 source files scanned) |
| Hard-coded UI JSX/attr/dialog scan | PowerShell regex audit | **PASS** | Zero hard-coded English prose, `alert()`, or `window.confirm()` on main screens |
| Backend security untouched | `git diff --name-only d7e7187..HEAD -- bridge/` | **PASS** | Zero changes under `bridge/` |

## Pending (Host `frontend/node_modules` Handle Lock)

On this Windows host, the pre-existing `frontend/node_modules/` had an incomplete install (missing `.bin/`). An interrupted `npm ci` left two exiting kernel-I/O-pending threads holding `frontend/node_modules` (`Access denied` on rename). Once unlocked (e.g., on Linux CI or after reboot), run:

```bash
cd frontend
npm ci --no-audit --no-fund
npm run lint
npm run check
npm run build
npx playwright install chromium
npm run test:e2e
npm run lighthouse
```

Outputs will populate:
- `docs/r5-evidence/mobile/<lang>-<route>.png`
- `docs/r5-evidence/axe/<lang>-<route>.json`
- `docs/r5-evidence/lighthouse/<lang>-<route>.{html,json}`
- `docs/r5-evidence/playwright-report/`

## Before / After Lighthouse Table (Mobile 360×640)

| Route | Lang | Baseline A11y | After A11y | Notes |
|---|---|---:|---:|---|
| `/` (Landing) | en / te / hi | Pending | Pending | Run `npm run lighthouse` after `npm ci` |
| `/?view=office` | en / te / hi | Pending | Pending | Defaults to 2D agent list at 360 px |
| `/?view=swarm` | en / te / hi | Pending | Pending | Wrapped phase chips + stacked bars |
| `/?view=settings` | en / te / hi | Pending | Pending | LanguageSwitcher + VoiceSettingsSection |
