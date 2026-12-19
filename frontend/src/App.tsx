import { useEffect } from 'react';
import { useTranslation } from 'react-i18next';
import { useStore } from '@/state/store';
import { Landing } from '@/ui/Landing';
import { Workspace } from '@/ui/Workspace';
import { AuthGate } from '@/auth/AuthGate';
import { LiveAnnouncer } from '@/ui/LiveAnnouncer';
import { AlertCenter } from '@/alerts/AlertCenter';
import { OnboardingTour } from '@/ui/OnboardingTour';
import { MODELS } from '@/mock/data';
import { USE_MOCK } from '@/api/client';
import { setAccent, resetAccentBlend } from '@/three/materials';
import { engine, ambientEngine, GOLDEN_GOAL } from '@/state/engine';
import { validateLayout } from '@/nav/validate';
import { GRID } from '@/nav/grid';
import { buildHallLayout } from '@/swarm/hallLayout';
import { validateHall } from '@/swarm/validateHall';

function AppShell() {
  const { t } = useTranslation('common');
  const phase = useStore((s) => s.phase);
  const appMode = useStore((s) => s.appMode);
  const swarmSize = useStore((s) => s.swarmSize);

  useEffect(() => {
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
    const hex = useStore.getState().accent;
    document.documentElement.style.setProperty('--accent', hex);
    setAccent(hex);
    resetAccentBlend();
    if (USE_MOCK) useStore.setState({ models: MODELS });
    else {
      fetch(((import.meta as any).env?.VITE_API_URL ?? 'http://localhost:8000') + '/api/models')
        .then((r) => r.json())
        .then((models) => useStore.setState({ models, demoMode: false }))
        .catch(() => useStore.setState({ offline: true, models: MODELS }));
    }
  }, []);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const deepRunId = params.get('run_id');
    const viewParam = params.get('view');
    if (viewParam === 'swarm') {
      useStore.setState({ appMode: 'swarm', phase: 'workspace' });
    } else if (viewParam === 'office') {
      useStore.setState({ appMode: 'office', phase: 'workspace' });
    } else if (viewParam === 'settings') {
      useStore.setState({ phase: 'workspace', settingsOpen: true });
    } else if (viewParam === 'report' && useStore.getState().report) {
      useStore.setState({ phase: 'workspace', reportOpen: true });
    }
    if (params.get('tour') === '1') {
      useStore.setState({ onboardingOpen: true });
    }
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
    <div className="min-h-[100dvh] h-full w-full relative">
      <a href="#main-content" className="rg-skip-link">
        {t('skipToContent')}
      </a>
      <LiveAnnouncer />
      <AlertCenter />
      <OnboardingTour />
      {phase === 'landing' ? <Landing /> : <Workspace />}
    </div>
  );
}

export default function App() {
  return (
    <AuthGate>
      <AppShell />
    </AuthGate>
  );
}
