import { useState, useMemo, useEffect, lazy, Suspense } from 'react';
import { motion } from 'framer-motion';
import { useTranslation } from 'react-i18next';
import { useStore } from '@/state/store';
import { HttpClient } from '@/api/client';
import { Icon, I } from './Icons';
import { GOLDEN_GOAL, engine } from '@/state/engine';
import { PRODUCT_NAME, USE_MOCK } from '@/config/env';
import { setAccent, resetAccentBlend } from '@/three/materials';
import { sfx } from '@/sim/sound';
import { triage } from '@/mock/triage';
import VoiceButton from './VoiceButton';
import { LanguageSwitcher } from './LanguageSwitcher';
import { useIsMobile } from './useIsMobile';

const OfficeCanvas = lazy(() => import('@/three/OfficeCanvas').then((m) => ({ default: m.OfficeCanvas })));
const SwarmCanvas = lazy(() => import('@/swarm/SwarmCanvas').then((m) => ({ default: m.SwarmCanvas })));

const CHIPS = [
  'Compare top 3 open-weight coding models and build a tiny CLI that benchmarks one',
  'Add dark mode to the dashboard',
  'Summarize this repo README in one paragraph',
  'Build a REST API with auth and tests',
];

const SWARM_CHIPS = [
  'How should a small team cut cloud costs by 30%?',
  'Should we migrate our monolith to event-driven microservices?',
  'Draft the engineering roadmap for SOC-2 Type II compliance.',
  'Evaluate Rust vs Go for our high-throughput ingest pipeline.',
];

const SIMULATION_ESTIMATES: Record<number, { calls: number; tokens: string; time: string; warning?: string }> = {
  10: { calls: 43, tokens: '120k', time: '1–2 min' },
  20: { calls: 78, tokens: '210k', time: '2–4 min' },
  30: { calls: 114, tokens: '290k', time: '3–6 min' },
  40: { calls: 150, tokens: '380k', time: '4–8 min', warning: 'Needs 3+ providers for a smooth run' },
  50: { calls: 185, tokens: '460k', time: '5–10 min', warning: 'High token volume: 4+ providers recommended' },
};

export function Landing() {
  const { t, i18n } = useTranslation(['run', 'common', 'onboarding']);
  const isMobile = useIsMobile();
  const models = useStore((s) => s.models);
  const modelId = useStore((s) => s.modelId);
  const accent = useStore((s) => s.accent);
  const profile = useStore((s) => s.profile);
  const appMode = useStore((s) => s.appMode);
  const swarmSize = useStore((s) => s.swarmSize);
  const [goal, setGoal] = useState('');
  const [goalError, setGoalError] = useState('');
  const [mode, setMode] = useState<'live' | 'replay'>('live');
  const [pastRuns, setPastRuns] = useState<Array<{ run_id: string; mode: string; state: string; task_kind?: string }>>([]);
  const selectedReplayRunId = useStore((s) => s.selectedReplayRunId);
  const triageOverride = useStore((s) => s.triageOverride);
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const [liveEstimate, setLiveEstimate] = useState<{
    calls: number; tokens: string; time: string; warning?: string; source: 'live' | 'simulation';
  } | null>(null);

  const profiles = [
    { id: 'strict', label: t('run:landing.profile.strict'), hint: t('run:landing.profile.strictHint') },
    { id: 'assist', label: t('run:landing.profile.assist'), hint: t('run:landing.profile.assistHint') },
    { id: 'turbo', label: t('run:landing.profile.turbo'), hint: t('run:landing.profile.turboHint') },
  ] as const;
  void i18n.resolvedLanguage;

  useEffect(() => {
    if (mode !== 'replay' || USE_MOCK) return;
    new HttpClient().getRuns()
      .then((rows) => {
        if (Array.isArray(rows)) setPastRuns(rows.slice(0, 10));
      })
      .catch(() => {});
  }, [mode]);

  useEffect(() => {
    if (appMode !== 'swarm' || USE_MOCK || mode === 'replay') {
      const sim = SIMULATION_ESTIMATES[swarmSize] || SIMULATION_ESTIMATES[10];
      setLiveEstimate({ ...sim, source: 'simulation' });
      return;
    }
    let cancelled = false;
    new HttpClient()
      .getSwarmEstimate(swarmSize, 'deliberative')
      .then((res) => {
        if (cancelled || !res) return;
        const tokK = Math.round(Number(res.planned_tokens || 0) / 1000);
        const loMin = Math.max(1, Math.round(Number(res.time_low_s || 60) / 60));
        const hiMin = Math.max(loMin, Math.round(Number(res.time_high_s || 120) / 60));
        const warnings = Array.isArray(res.warnings) ? res.warnings : [];
        setLiveEstimate({
          calls: Number(res.planned_calls || 0),
          tokens: `${tokK}k`,
          time: loMin === hiMin ? `${loMin} min` : `${loMin}–${hiMin} min`,
          warning: warnings[0] || (res.cooldown_pressure === 'HIGH' ? 'High provider cooldown pressure' : undefined),
          source: 'live',
        });
      })
      .catch(() => {
        if (cancelled) return;
        const sim = SIMULATION_ESTIMATES[swarmSize] || SIMULATION_ESTIMATES[10];
        setLiveEstimate({ ...sim, source: 'simulation' });
      });
    return () => { cancelled = true; };
  }, [appMode, swarmSize, mode]);

  const preview = useMemo(() => (appMode === 'office' && goal.trim().length > 12 ? triage(goal) : null), [goal, appMode]);

  const open = () => {
    const g = goal.trim();
    if (mode !== 'replay' && !g) {
      setGoalError(t('run:landing.goalRequired'));
      document.getElementById('task-input')?.focus();
      return;
    }
    setGoalError('');
    useStore.setState({ phase: 'workspace', mode });
    sfx.setEnabled(useStore.getState().settings.sound);
    engine.start(mode === 'replay' ? GOLDEN_GOAL : g);
  };

  const chips = appMode === 'swarm' ? SWARM_CHIPS : CHIPS;
  const activeProfileHint = profiles.find((p) => p.id === profile)?.hint ?? '';

  return (
    <div className="relative min-h-[100dvh] h-full w-full overflow-y-auto">
      {/* Skip heavy ambient 3D canvas on small/mobile screens to save battery, data & FPS */}
      {!isMobile && (
        <div aria-hidden="true" className="fixed inset-0 z-0 pointer-events-none">
          <Suspense fallback={null}>
            {appMode === 'swarm' ? <SwarmCanvas ambient /> : <OfficeCanvas ambient />}
          </Suspense>
        </div>
      )}
      <div aria-hidden="true" className="fixed inset-0 z-0 blueprint-grid pointer-events-none" />
      <div aria-hidden="true" className="fixed inset-0 z-10 bg-gradient-to-r from-[#FAF7F2]/96 via-[#FAF7F2]/85 to-[#FAF7F2]/40 pointer-events-none" />

      <header className="relative z-20 flex flex-wrap items-center justify-between gap-2 px-4 sm:px-8 pt-3 pb-2">
        <div className="flex items-center gap-2 min-w-0">
          <div className="w-9 h-9 rounded-lg flex items-center justify-center shrink-0" style={{ background: 'var(--accent)' }}>
            <span aria-hidden="true" className="font-heading font-bold text-white text-sm">R</span>
          </div>
          <span className="font-heading font-bold text-lg sm:text-xl tracking-tight text-ink truncate">{PRODUCT_NAME}</span>
          <span className="text-xs font-mono rounded-full border border-ink/25 bg-white/80 px-2 py-0.5 text-ink">
            {mode === 'replay' ? t('common:modes.replay') : USE_MOCK ? t('common:modes.simulation') : t('common:modes.live')}
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <LanguageSwitcher compact={isMobile} />
          <button
            type="button"
            onClick={() => useStore.setState({ onboardingOpen: true } as any)}
            aria-label={t('onboarding:replay')}
            title={t('onboarding:replay')}
            className="min-h-[44px] min-w-[44px] flex items-center justify-center gap-1.5 rounded-xl border border-ink/20 bg-white/90 px-2.5 text-xs font-heading text-ink hover:bg-white shadow-sm"
          >
            <Icon d={I.help} size={16} />
            <span className="hidden sm:inline">{t('onboarding:replay')}</span>
          </button>
        </div>
      </header>

      <main id="main-content" className="relative z-20 flex items-center py-4 sm:py-8">
        <div className="w-full max-w-xl px-4 sm:px-8 lg:px-14">
          <motion.div initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.4 }}>
            <h1 className="font-heading font-bold text-2xl sm:text-3xl lg:text-4xl leading-snug tracking-tight mb-3 text-ink">
              {appMode === 'swarm' ? (
                <>
                  {t('run:landing.swarmHeadline1', { count: swarmSize })}{' '}
                  <span style={{ color: '#c2410c' }}>{t('run:landing.swarmHeadline2')}</span>
                  {t('run:landing.swarmHeadline3')}
                </>
              ) : (
                <>
                  {t('run:landing.officeHeadline1')}{' '}
                  <span style={{ color: '#c2410c' }}>{t('run:landing.officeHeadline2')}</span>{' '}
                  {t('run:landing.officeHeadline3')}
                </>
              )}
            </h1>
            <p className="font-body text-sm sm:text-base text-ink/80 mb-4 leading-relaxed">
              {appMode === 'swarm' ? t('run:landing.swarmSubtitle') : t('run:landing.officeSubtitle')}
            </p>

            {/* Mode toggle */}
            <div className="flex flex-wrap items-center justify-between gap-2 mb-4 pb-3 border-b border-ink/15">
              <div className="flex rounded-xl border border-ink/20 p-0.5 bg-paper">
                <button
                  type="button"
                  onClick={() => useStore.setState({ appMode: 'office' })}
                  className={`min-h-[44px] rounded-lg px-3 py-1.5 text-xs sm:text-sm font-heading transition-all ${
                    appMode === 'office' ? 'text-white font-semibold' : 'text-ink/80 hover:text-ink'
                  }`}
                  style={appMode === 'office' ? { background: 'var(--accent)' } : undefined}
                >
                  {t('common:modes.officeMode')}
                </button>
                <button
                  type="button"
                  onClick={() => useStore.setState({ appMode: 'swarm' })}
                  className={`min-h-[44px] rounded-lg px-3 py-1.5 text-xs sm:text-sm font-heading transition-all ${
                    appMode === 'swarm' ? 'text-white font-semibold' : 'text-ink/80 hover:text-ink'
                  }`}
                  style={appMode === 'swarm' ? { background: 'var(--accent)' } : undefined}
                >
                  {t('common:modes.swarmMode')}
                </button>
              </div>

              {appMode === 'swarm' && (
                <div className="flex flex-wrap items-center gap-1">
                  <span className="text-xs font-mono text-ink/75 mr-1">{t('run:landing.agentsLabel')}</span>
                  {([10, 20, 30, 40, 50] as const).map((n) => (
                    <button
                      key={n}
                      type="button"
                      onClick={() => useStore.setState({ swarmSize: n })}
                      className={`min-h-[44px] min-w-[44px] rounded-lg px-2 py-1 text-xs font-mono border transition-all ${
                        swarmSize === n
                          ? 'border-transparent text-white font-bold'
                          : 'border-ink/20 text-ink/80 hover:border-ink/50 bg-white/80'
                      }`}
                      style={swarmSize === n ? { background: 'var(--accent)' } : undefined}
                    >
                      {n}
                    </button>
                  ))}
                </div>
              )}
            </div>

            {/* Task input — thumb-reachable single column on mobile */}
            <div className="space-y-2 mb-2" data-tour="task-input">
              <label htmlFor="task-input" className="block text-sm font-heading font-semibold text-ink">
                {t('run:landing.taskLabel')}
              </label>
              <div className="flex gap-2 items-center">
                <input
                  id="task-input"
                  name="goal"
                  value={goal}
                  enterKeyHint="go"
                  aria-invalid={Boolean(goalError)}
                  aria-describedby={goalError ? 'task-input-error' : undefined}
                  onChange={(e) => { setGoal(e.target.value); if (goalError) setGoalError(''); }}
                  onKeyDown={(e) => e.key === 'Enter' && open()}
                  placeholder={appMode === 'swarm' ? t('run:landing.swarmPlaceholder') : t('run:landing.officePlaceholder')}
                  className="flex-1 min-w-0 min-h-[48px] rounded-xl border border-ink/25 bg-white px-4 py-3 font-body text-base outline-none focus:border-ink/60 shadow-sm"
                />
                <VoiceButton onTranscript={(tr) => { setGoal((prev) => (prev ? prev + ' ' + tr : tr)); if (goalError) setGoalError(''); }} />
              </div>
              <button
                type="button"
                onClick={open}
                className="w-full sm:w-auto min-h-[48px] rounded-xl px-6 py-3 font-heading font-semibold text-sm sm:text-base text-white shadow-md transition-transform hover:scale-[1.01]"
                style={{ background: 'var(--accent)' }}
              >
                {appMode === 'swarm' ? t('run:landing.conveneSwarm') : t('run:landing.openOffice')}
              </button>
            </div>
            {goalError && (
              <p id="task-input-error" className="text-sm font-body text-red-700 mb-2" role="alert">
                {goalError}
              </p>
            )}

            {preview && (
              <div className="mt-2 text-xs font-body text-ink/75 flex items-center gap-2 flex-wrap">
                <span className="font-mono">≈</span>
                <span className="font-medium">{preview.task_class.replace(/_/g, ' ')} · {triageOverride?.intensity ?? preview.intensity}</span>
                {(triageOverride?.intensity ?? preview.intensity) === 'light' && <span>· {t('run:landing.sprintNote')}</span>}
                {preview.departments.length > 0 && (
                  <span>· {(triageOverride?.departments ?? preview.departments.map((d) => d.id)).join(', ')}</span>
                )}
                <span className="text-ink/70">({t('run:landing.overrideLabel')})</span>
                {(['light', 'standard', 'heavy'] as const).map((lvl) => {
                  const active = (triageOverride?.intensity ?? preview.intensity) === lvl;
                  return (
                    <button
                      key={lvl}
                      type="button"
                      onClick={() => useStore.setState({ triageOverride: { ...triageOverride, intensity: lvl } })}
                      className={`min-h-[36px] px-2.5 py-1 rounded border text-xs font-mono ${
                        active ? 'text-white border-transparent' : 'border-ink/20 text-ink/80 bg-white/80'
                      }`}
                      style={active ? { background: 'var(--accent)' } : undefined}
                    >
                      {t(`run:landing.intensity.${lvl}`)}
                    </button>
                  );
                })}
              </div>
            )}

            {mode === 'replay' && !USE_MOCK && pastRuns.length > 0 && (
              <div className="mt-3 flex flex-wrap items-center gap-2 text-xs font-body text-ink/80">
                <label htmlFor="replay-run-select" className="font-mono text-xs">{t('run:landing.replayRunLabel')}</label>
                <select
                  id="replay-run-select"
                  name="replay-run"
                  value={selectedReplayRunId ?? pastRuns[0]?.run_id ?? ''}
                  onChange={(e) => useStore.setState({ selectedReplayRunId: e.target.value })}
                  className="min-h-[44px] w-full sm:w-auto rounded-lg border border-ink/25 bg-white px-2.5 py-1.5 text-sm font-mono max-w-full"
                >
                  {pastRuns.map((r) => (
                    <option key={r.run_id} value={r.run_id}>
                      {r.run_id} ({r.mode} · {r.state})
                    </option>
                  ))}
                </select>
              </div>
            )}

            {appMode === 'swarm' && liveEstimate && (
              <div className="rounded-xl border border-ink/15 p-3 my-3 bg-white/80 font-mono text-xs flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap gap-3 text-ink/80 items-center">
                  <span>{t('run:landing.callsEst', { calls: liveEstimate.calls })}</span>
                  <span>{t('run:landing.tokensEst', { tokens: liveEstimate.tokens })}</span>
                  <span>{t('run:landing.timeEst', { time: liveEstimate.time })}</span>
                  <span className="text-xs px-1.5 py-0.5 rounded bg-ink/8 text-ink/75">
                    {liveEstimate.source === 'live' ? t('run:landing.estSourceLive') : t('run:landing.estSourceSim')}
                  </span>
                </div>
                {liveEstimate.warning && (
                  <span lang="en" className="text-xs text-amber-800 font-semibold rg-wrap">{liveEstimate.warning}</span>
                )}
              </div>
            )}

            {/* Example chips */}
            <div className="flex flex-wrap gap-2 mb-3 mt-3">
              {chips.map((c) => (
                <button
                  key={c}
                  type="button"
                  lang="en"
                  dir="auto"
                  onClick={() => { setGoal(c); if (goalError) setGoalError(''); }}
                  className="min-h-[44px] rounded-xl border border-ink/20 bg-white/85 px-3 py-2 text-xs font-body text-left text-ink hover:border-ink/50 transition-colors max-w-full rg-wrap"
                >
                  {c.length > 52 ? c.slice(0, 51) + '…' : c}
                </button>
              ))}
            </div>

            {/* Collapsible advanced options on mobile (expanded on desktop) */}
            <details
              open={!isMobile || advancedOpen}
              onToggle={(e) => setAdvancedOpen((e.target as HTMLDetailsElement).open)}
              className="rounded-xl border border-ink/15 bg-white/75 px-3 py-2 mt-2"
            >
              <summary className="min-h-[44px] flex items-center cursor-pointer text-sm font-heading font-semibold text-ink select-none">
                {t('run:landing.advancedOptions')}
              </summary>
              <div className="flex flex-wrap items-center gap-3 pt-2 pb-1">
                <label htmlFor="model-select" className="flex flex-wrap items-center gap-2 text-xs font-body text-ink/80 w-full sm:w-auto">
                  <span>{t('run:landing.modelLabel')}</span>
                  <select
                    id="model-select"
                    name="model"
                    value={modelId}
                    onChange={(e) => useStore.setState({ modelId: e.target.value })}
                    className="min-h-[44px] flex-1 sm:flex-none rounded-lg border border-ink/25 bg-white px-2 py-1 text-sm max-w-full"
                  >
                    {models.map((m) => <option key={m.id} value={m.id}>{m.label}</option>)}
                  </select>
                </label>

                <div className="flex rounded-lg border border-ink/20 overflow-hidden text-xs font-heading bg-white" role="group" aria-label={t('run:landing.profileHintPrefix')}>
                  {profiles.map((p) => (
                    <button
                      key={p.id}
                      type="button"
                      title={p.hint}
                      aria-pressed={profile === p.id}
                      onClick={() => useStore.setState({ profile: p.id })}
                      className={`min-h-[44px] px-3 py-1 ${profile === p.id ? 'text-white font-semibold' : 'text-ink/80'}`}
                      style={profile === p.id ? { background: 'var(--accent)' } : undefined}
                    >
                      {p.label}
                    </button>
                  ))}
                </div>

                <div className="flex rounded-lg border border-ink/20 overflow-hidden text-xs font-heading bg-white">
                  {(['live', 'replay'] as const).map((m) => (
                    <button
                      key={m}
                      type="button"
                      aria-pressed={mode === m}
                      onClick={() => setMode(m)}
                      className={`min-h-[44px] px-3 py-1 ${mode === m ? 'text-white font-semibold' : 'text-ink/80'}`}
                      style={mode === m ? { background: 'var(--accent)' } : undefined}
                    >
                      {m === 'live' ? t('run:landing.liveLabel') : t('run:landing.replayLabel')}
                    </button>
                  ))}
                </div>

                <label htmlFor="company-color-input" className="flex items-center gap-2 text-xs font-body text-ink/80 min-h-[44px]">
                  <span>{t('run:landing.companyColor')}</span>
                  <input
                    id="company-color-input"
                    name="accent"
                    type="color"
                    value={accent}
                    onChange={(e) => {
                      useStore.setState({ accent: e.target.value });
                      document.documentElement.style.setProperty('--accent', e.target.value);
                      setAccent(e.target.value);
                      resetAccentBlend();
                    }}
                    className="w-11 h-11 rounded-lg cursor-pointer"
                  />
                </label>
              </div>
              <p className="mt-2 pb-1 text-xs font-body text-ink/70">
                {t('run:landing.profileHintPrefix')} {activeProfileHint}
              </p>
            </details>

            <div className="mt-4 flex items-center gap-2 text-xs font-mono text-ink/70">
              <Icon d={I.cube} size={14} />
              <span>{t('run:landing.footer', { source: USE_MOCK ? t('run:landing.sourceMock') : t('run:landing.sourceLive') })}</span>
            </div>
          </motion.div>
        </div>
      </main>
    </div>
  );
}
