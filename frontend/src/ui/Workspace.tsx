import { useEffect, useState, lazy, Suspense } from 'react';
import { useTranslation } from 'react-i18next';
import { useStore } from '@/state/store';
import { apiFetch } from '@/auth/apiFetch';
import { useAuthStore } from '@/auth/authStore';
import { Toolbar } from './Toolbar';
import { LeftPanel } from './LeftPanel';
import { EventLog } from './EventLog';
import { Inspector } from './Inspector';
import { ComputeDrawer } from './ComputeDrawer';
import { ReportView } from './ReportView';
import { SettingsModal } from './SettingsModal';
import { Minimap } from './Minimap';
import { TriageBanner } from './TriageBanner';
import { PermissionPanel } from './PermissionPanel';
import { PrCiPanel } from './PrCiPanel';
import { AdminPanel } from './AdminPanel';
import { HttpClient } from '@/api/client';
import { director } from '@/sim/director';
import { cameraCtl } from '@/three/cameraCtl';
import { Icon, I } from './Icons';
import { SwarmPanel, SwarmRoster } from '@/swarm/SwarmPanel';
import PreMortemCard from './PreMortemCard';
import PlanReview from './PlanReview';
import { useIsMobile } from './useIsMobile';
import { MobileAgentList } from './MobileAgentList';
import { MobileBottomNav } from './MobileBottomNav';
import { useAlerts } from '@/alerts/alertStore';
import { getSoundMode, setSoundMode, unlockAudio } from '@/audio/cues';
import { sfx } from '@/sim/sound';

const OfficeCanvas = lazy(() => import('@/three/OfficeCanvas').then((m) => ({ default: m.OfficeCanvas })));
const SwarmCanvas = lazy(() => import('@/swarm/SwarmCanvas').then((m) => ({ default: m.SwarmCanvas })));

export function Workspace() {
  const { t } = useTranslation(['run', 'common', 'office']);
  const isMobile = useIsMobile();
  const offline = useStore((s) => s.offline);
  const toast = useStore((s) => s.toast);
  const dev = useStore((s) => s.dev);
  const appMode = useStore((s) => s.appMode);
  const swarmSize = useStore((s) => s.swarmSize);
  const drawerOpen = useStore((s) => s.drawerOpen);
  const runId = useStore((s) => (s as any).currentRunId ?? s.runEvents[0]?.run_id ?? 'local');
  const premortem = useStore((s) => s.premortem);
  const planReview = useStore((s) => s.planReview);
  const authRole = useAuthStore((s) => s.role);
  const logout = useAuthStore((s) => s.logout);
  const [prOpen, setPrOpen] = useState(false);
  const [adminOpen, setAdminOpen] = useState(false);
  const [mobileShow3d, setMobileShow3d] = useState(false);
  const soundOn = useStore((s) => s.settings.sound);
  const alertCount = useAlerts((s) => s.alerts.filter((a) => !a.dismissed).length);
  const setHistoryOpen = useAlerts((s) => s.setHistoryOpen);

  const toggleSound = () => {
    const cur = useStore.getState().settings;
    const next = !cur.sound;
    useStore.setState({ settings: { ...cur, sound: next } });
    sfx.setEnabled(next);
    setSoundMode(next ? (getSoundMode() === 'off' ? 'on' : getSoundMode()) : 'off');
    if (next) void unlockAudio();
  };

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement)?.tagName === 'INPUT' || (e.target as HTMLElement)?.tagName === 'TEXTAREA') return;
      const s = useStore.getState();
      switch (e.key.toLowerCase()) {
        case ' ': {
          e.preventDefault();
          const isPaused = (s as any).pauseState === 'paused' || s.paused;
          if ((s as any).pauseState !== 'pausing' && (s as any).pauseState !== 'resuming') {
            useStore.setState({ pauseState: isPaused ? 'resuming' : 'pausing' } as any);
            if ((s as any).runId) {
              apiFetch(`/api/runs/${(s as any).runId}/steer`, {
                method: 'POST',
                body: JSON.stringify({ type: isPaused ? 'resume' : 'pause' }),
              }).then(() => {
                useStore.setState({ pauseState: isPaused ? 'playing' : 'paused', paused: !isPaused } as any);
              }).catch(() => {
                useStore.setState({ pauseState: isPaused ? 'paused' : 'playing' } as any);
              });
            } else {
              useStore.setState({ pauseState: isPaused ? 'playing' : 'paused', paused: !isPaused } as any);
            }
          }
          break;
        }
        case 'f': if (s.selected) useStore.setState({ followId: s.followId === s.selected ? null : s.selected }); break;
        case 'g': useStore.setState({ flows: !s.flows }); break;
        case 'b': useStore.setState({ view: s.view === '3d' ? 'blueprint' : '3d' }); cameraCtl.setView(s.view === '3d' ? 'top' : '3d'); break;
        case 'd': useStore.setState({ dev: !s.dev }); break;
        case 'escape': useStore.setState({ inspectorOpen: false, settingsOpen: false, reportOpen: false, followId: null }); break;
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  return (
    <div className="min-h-[100dvh] h-full flex flex-col bg-paper">
      <Toolbar
        soundEnabled={soundOn}
        onToggleSound={toggleSound}
        alertCount={alertCount}
        onOpenAlerts={() => setHistoryOpen(true)}
        onOpenHelp={() => useStore.setState({ onboardingOpen: true })}
      />

      <div className="flex-1 flex min-h-0 relative">
        {appMode === 'swarm' ? <SwarmRoster /> : <LeftPanel />}

        <main id="main-content" className="flex-1 relative min-w-0 flex flex-col">
          {isMobile && !mobileShow3d ? (
            <MobileAgentList show3d={false} onToggle3d={() => setMobileShow3d(true)} />
          ) : (
            <div className="flex-1 relative min-w-0 min-h-[260px]">
              <Suspense fallback={null}>
                {appMode === 'swarm' ? <SwarmCanvas /> : <OfficeCanvas />}
              </Suspense>
              {isMobile && (
                <button
                  type="button"
                  onClick={() => setMobileShow3d(false)}
                  className="absolute top-3 left-3 z-20 min-h-[44px] rounded-xl border border-ink/25 bg-white/95 px-3 py-2 text-xs font-heading font-semibold text-ink shadow-md flex items-center gap-1.5"
                >
                  <Icon d={I.list} size={15} />
                  <span>{t('common:actions.view2d')}</span>
                </button>
              )}
            </div>
          )}
          {appMode !== 'swarm' && <Minimap />}
          {appMode !== 'swarm' && <TriageBanner />}
          <PermissionPanel />

          {!drawerOpen && (
            <div className="hidden md:flex absolute top-4 right-4 z-20 items-center gap-2 flex-wrap justify-end">
              <span className="rounded-xl px-2.5 py-2 text-xs font-heading bg-white/90 border border-ink/15 text-ink shadow-sm">
                {authRole ?? 'anon'}
              </span>
              <button
                type="button"
                onClick={() => setPrOpen((v) => !v)}
                className="min-h-[36px] rounded-xl px-3 py-1.5 text-xs font-heading bg-white/90 border border-ink/15 text-ink shadow-sm hover:bg-white"
              >
                {t('run:workspace.prCiButton')}
              </button>
              <button
                type="button"
                onClick={() => setAdminOpen((v) => !v)}
                className="min-h-[36px] rounded-xl px-3 py-1.5 text-xs font-heading bg-white/90 border border-ink/15 text-ink shadow-sm hover:bg-white"
              >
                {t('run:workspace.adminButton')}
              </button>
              <button
                type="button"
                onClick={() => logout()}
                className="min-h-[36px] rounded-xl px-2.5 py-1.5 text-xs font-heading bg-white/90 border border-ink/15 text-ink/80 shadow-sm hover:bg-white"
              >
                {t('common:actions.signOut')}
              </button>
              <button
                type="button"
                onClick={() => useStore.setState({ drawerOpen: true, inspectorOpen: false })}
                className="min-h-[36px] rounded-xl px-3 py-1.5 text-xs font-heading text-white shadow-md flex items-center gap-1.5"
                style={{ background: 'var(--accent)' }}
              >
                <Icon d={appMode === 'swarm' ? I.users : I.chart} size={14} />
                <span>{appMode === 'swarm' ? t('run:workspace.swarmPanelButton') : t('run:workspace.computeCostButton')}</span>
              </button>
            </div>
          )}

          {prOpen && (
            <div className="fixed md:absolute inset-x-2 top-16 md:inset-x-auto md:right-4 z-30 w-auto md:w-96">
              <PrCiPanel runId={runId} onClose={() => setPrOpen(false)} />
            </div>
          )}
          {adminOpen && (
            <div className="fixed md:absolute inset-x-2 top-16 md:inset-x-auto md:right-4 z-30 w-auto md:w-[560px] max-w-full">
              <AdminPanel onClose={() => setAdminOpen(false)} />
            </div>
          )}

          <Inspector />
          {appMode === 'swarm' ? <SwarmPanel /> : <ComputeDrawer />}
          <ReportView />
          <SettingsModal />

          {(premortem?.active && premortem?.phase === 'selecting') && (
            <div className="absolute inset-0 z-30 pointer-events-none flex items-center justify-center">
              <div className="pointer-events-auto">
                <PreMortemCard
                  reasons={premortem.reasons}
                  totalAgents={swarmSize}
                  onSelect={(ids) => {
                    const labels = premortem.reasons
                      .filter((r: any) => ids.includes(r.id))
                      .map((r: any) => String(r.reason ?? r.id));
                    useStore.getState().setPremortemSelected(ids);
                    useStore.getState().setPremortemPhase('done');
                    useStore.setState({ premortem: { ...useStore.getState().premortem, active: false } });
                    if (runId && runId !== 'local') {
                      new HttpClient().selectPremortem(runId, labels).catch(() => {});
                    }
                  }}
                  onDismiss={() => {
                    useStore.getState().setPremortemPhase('done');
                    useStore.setState({ premortem: { ...useStore.getState().premortem, active: false } });
                    if (runId && runId !== 'local') {
                      new HttpClient().selectPremortem(runId, []).catch(() => {});
                    }
                  }}
                />
              </div>
            </div>
          )}

          {planReview?.active && (
            <div className="absolute inset-0 z-50 bg-ink/40 backdrop-blur-sm flex items-center justify-center pointer-events-auto">
              <PlanReview
                runId={runId}
                onApprove={() => useStore.getState().approvePlan()}
                onReplan={() => useStore.getState().clearPlanReview()}
                onCancel={() => useStore.getState().clearPlanReview()}
              />
            </div>
          )}

          {offline && (
            <div role="alert" className="absolute top-4 left-1/2 -translate-x-1/2 z-30 rounded-xl bg-[#b91c1c] text-white text-xs font-heading px-4 py-2 shadow-lg flex items-center gap-2 max-w-[92vw]">
              <span className="rg-wrap">{t('run:workspace.offlineBanner')}</span>
              <button type="button" className="underline shrink-0 min-h-[36px] px-1" onClick={() => useStore.setState({ offline: false })}>
                {t('common:actions.dismiss')}
              </button>
            </div>
          )}

          {toast && (
            <div role="status" className="fixed md:absolute bottom-20 md:bottom-4 left-1/2 -translate-x-1/2 z-30 rounded-xl bg-ink text-paper text-xs font-body px-4 py-2.5 shadow-lg flex items-center gap-3 max-w-[92vw]">
              <span className="rg-wrap">{toast}</span>
              <button type="button" className="underline shrink-0 min-h-[36px] px-1" onClick={() => useStore.setState({ toast: null })}>
                {t('common:actions.ok')}
              </button>
            </div>
          )}

          {dev && <DevPanel />}
        </main>
      </div>

      <div className="pb-16 md:pb-0">
        <EventLog />
      </div>
      <MobileBottomNav
        alertCount={alertCount}
        onOpenAlerts={() => setHistoryOpen(true)}
        onTogglePr={() => { setPrOpen((v) => !v); setAdminOpen(false); }}
        onToggleAdmin={() => { setAdminOpen((v) => !v); setPrOpen(false); }}
      />
    </div>
  );
}

function DevPanel() {
  const { t } = useTranslation('run');
  const agents = director.runtimes.filter((r) => r.state !== 'gone');
  const stuck = (window as any).__deskmates_stuckCount ?? 0;
  return (
    <div className="hidden md:block absolute top-16 right-4 z-20 rounded-xl border border-ink/15 bg-ink/90 text-paper p-3 font-mono text-xs leading-5 w-56">
      <div className="text-[#9fe8b8] mb-1">{t('workspace.devOverlay')}</div>
      <div>{t('workspace.agentsCount', { count: agents.length })}</div>
      <div>{t('workspace.walkingCount', { count: agents.filter((a) => a.state === 'walk').length })}</div>
      <div>{t('workspace.seatedCount', { count: agents.filter((a) => a.state === 'seated').length })}</div>
      <div>{t('workspace.chairSlides', { count: director.chairOffsets.size })}</div>
      <div>{t('workspace.doorQueues', { count: director.doorQueueCount() })}</div>
      <div className="text-[#e8c46a]">{t('workspace.stuckRepaths', { count: stuck })}</div>
      <div className="mt-1 opacity-70">{t('workspace.devFooter')}</div>
    </div>
  );
}
