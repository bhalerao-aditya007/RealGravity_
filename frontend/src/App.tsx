import { useEffect, useState } from 'react';
import { useStore } from '@/state/store';
import { Landing } from '@/ui/Landing';
import { Workspace } from '@/ui/Workspace';
import { MODELS } from '@/mock/data';
import { USE_MOCK, getAuthToken, setAuthToken, setUnauthorizedHandler } from '@/api/client';
import { setAccent, resetAccentBlend } from '@/three/materials';
import { engine, ambientEngine, GOLDEN_GOAL } from '@/state/engine';
import { validateLayout } from '@/nav/validate';
import { GRID } from '@/nav/grid';
import { buildHallLayout } from '@/swarm/hallLayout';
import { validateHall } from '@/swarm/validateHall';

export default function App() {
  const phase = useStore((s) => s.phase);
  const appMode = useStore((s) => s.appMode);
  const swarmSize = useStore((s) => s.swarmSize);
  const authModalOpen = useStore((s) => s.authModalOpen);
  const [tokenInput, setTokenInput] = useState(() => getAuthToken());

  useEffect(() => {
    setUnauthorizedHandler(() => useStore.setState({ authModalOpen: true }));
    return () => setUnauthorizedHandler(null);
  }, []);

  useEffect(() => {
    // startup validator — the app refuses to run on an invalid layout
    const errs = validateLayout(GRID);
    if (errs.length) throw new Error('Layout validation failed:\n' + errs.join('\n'));
    if ((import.meta as any).env?.DEV) {
      for (const n of [10, 20, 30, 40, 50] as const) {
        const issues = validateHall(buildHallLayout(n));
        if (issues.length) console.warn(`[swarm] hall validation warning for N=${n}:`, issues);
      }
    }
  }, []);

  useEffect(() => {
    if (appMode === 'swarm' && phase === 'landing') {
      import('@/swarm/directorRef').then(({ rebuildSwarmDirector }) => {
        rebuildSwarmDirector(swarmSize);
      });
    }
  }, [appMode, swarmSize, phase]);

  useEffect(() => {
    // brand color -> materials + CSS vars
    const hex = useStore.getState().accent;
    document.documentElement.style.setProperty('--accent', hex);
    setAccent(hex); resetAccentBlend();
    if (USE_MOCK) useStore.setState({ models: MODELS });
    else {
      fetch(((import.meta as any).env?.VITE_API_URL ?? 'http://localhost:8000') + '/api/models')
        .then((r) => r.json())
        .then((models) => useStore.setState({ models, demoMode: false }))
        .catch(() => useStore.setState({ offline: true, models: MODELS }));
    }
  }, []);

  // Deep-link runs into workspace once on mount; otherwise loop ambient simulation on landing.
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const deepRunId = params.get('run_id');
    if (deepRunId && typeof (engine as any).attachToRun === 'function') {
      (engine as any).attachToRun(deepRunId);
    }
  }, []);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    if (params.get('run_id')) return;
    if (phase === 'landing') {
      ambientEngine.start(appMode === 'swarm' ? 'Best go-to-market plan for a student-run coffee cart' : GOLDEN_GOAL);
      ambientEngine.setSpeed(2);
      return () => { ambientEngine.stop(); };
    }
  }, [phase, appMode]);

  return (
    <div className="h-full w-full relative">
      {phase === 'landing' ? <Landing /> : <Workspace />}
      {authModalOpen && (
        <div className="fixed inset-0 z-50 bg-ink/50 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="w-full max-w-md rounded-2xl bg-paper border border-ink/15 shadow-2xl p-6 space-y-4">
            <h2 className="font-heading font-bold text-lg">Bridge Bearer Token Required</h2>
            <p className="font-body text-xs text-ink/70">
              The RealGravity Control Plane returned <code className="font-mono">401 Unauthorized</code>. Enter your <code className="font-mono">BRIDGE_TOKEN</code> to connect.
            </p>
            <input
              type="password"
              value={tokenInput}
              onChange={(e) => setTokenInput(e.target.value)}
              placeholder="change-me-dev-token"
              className="w-full rounded-xl border border-ink/20 bg-white px-3 py-2 text-sm font-mono outline-none focus:border-ink/50"
            />
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => useStore.setState({ authModalOpen: false })}
                className="rounded-xl px-3 py-1.5 text-xs font-heading text-ink/70 hover:bg-ink/5"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={() => {
                  setAuthToken(tokenInput.trim());
                  useStore.setState({ authModalOpen: false, offline: false });
                }}
                className="rounded-xl px-4 py-1.5 text-xs font-heading font-semibold text-white"
                style={{ background: 'var(--accent)' }}
              >
                Save Token
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
