# R5 Demo Script — Telugu & Hindi Accessible Web Interface

## Live Demo Steps (5 minutes)

1. **First visit / Onboarding (Telugu)**
   - Open RealGravity in a clean browser profile (or append `/?tour=1`).
   - On Step 1, tap **తెలుగు** in the language switcher.
   - Expected: `html[lang="te"]`, `<title>` updates to Telugu, live region announces language change, font switches to self-hosted Noto Sans Telugu.
   - Tap **వాయిస్ పరీక్షించు (Test voice)** to unlock Web Audio and test Telugu speech output.
   - Step through Steps 2 → 3 → 4 → 5. On Step 4, tap each alert severity row to play its distinct buzzer tone (info / success / warning / danger / critical).
   - Tap **నా మొదటి టాస్క్ ప్రారంభించు** to complete onboarding. Reload once to confirm it does not reappear.

2. **Main flow in Telugu (360×640 viewport or real Android phone)**
   - Resize browser DevTools (or open on a 360 px Android phone) to `360×640`.
   - Confirm zero horizontal scrolling, ≥ 44×44 px tap targets, and thumb-reachable bottom navigation.
   - Pick an example chip or enter a task and tap **ఆఫీస్ తెరువు**.
   - Expected: lightweight **2D agent list** renders by default (no WebGL overhead); tap **3D చూడు** to opt into the lazy-loaded 3D Office, then tap **2D జాబితాకు తిరిగి వెళ్లు** to return.

3. **Alerts — muted & eyes-off demos**
   - **Visual only (device muted):** Trigger a `permission.requested` or `validation.failed` event. Confirm severity is recognizable without reading: distinct SVG icon shape (`info` circle, `success` check-circle, `warning` triangle + dashed border, `danger` octagon + thick border, `critical` stop-hand + pulsing full-width sheet).
   - **Audio only (eyes off screen):** Unmute. Confirm Web Audio tones + translated voice (`te-IN` / `hi-IN`) play. For `critical` risk, confirm **"Always (project)"** is disabled and buzzer repeats every 8 seconds until acknowledged.

4. **Result & Replay Tour**
   - Open the finished report and tap **ఫలితాన్ని వినిపించు (Speak result)**.
   - Switch to **हिन्दी** — confirm UI switches instantaneously without reloading or losing state.
   - Tap the **?** Help button in the top bar (or open Settings → Replay tour) to replay onboarding from Step 1.

## Known Limitation — Device Voice Availability

- Android Chrome typically ships Google Telugu (`te-IN`) and Hindi (`hi-IN`) TTS voices.
- Many desktop Chrome/Edge/Linux environments do **not** include a Telugu TTS voice.
- When missing, RealGravity explicitly warns in Settings & Onboarding Step 1, never reads Telugu text using a Hindi voice, and falls back to **buzzer + icon + shape + translated text**.
