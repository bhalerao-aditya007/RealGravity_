import { useState, useMemo, useEffect } from 'react';
import { motion } from 'framer-motion';
import { useStore } from '@/state/store';
import { HttpClient } from '@/api/client';
import { Icon, I } from './Icons';
import { OfficeCanvas } from '@/three/OfficeCanvas';
import { SwarmCanvas } from '@/swarm/SwarmCanvas';
import { GOLDEN_GOAL, engine } from '@/state/engine';
import { PRODUCT_NAME, USE_MOCK } from '@/config/env';
import { setAccent, resetAccentBlend } from '@/three/materials';
import { sfx } from '@/sim/sound';
import { triage } from '@/mock/triage';
import VoiceButton from './VoiceButton';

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

const PROFILES = [
  { id: 'strict', label: 'Strict', hint: 'Ask before every edit — for new/untrusted repos' },
  { id: 'assist', label: 'Assist', hint: 'Auto-approve edits, ask for risky shell — recommended' },
  { id: 'turbo', label: 'Turbo', hint: 'Full auto-pilot — requires a clean git repo' },
] as const;

export function Landing() {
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
  const [liveEstimate, setLiveEstimate] = useState<{ calls: number; tokens: string; time: string; warning?: string; source: 'live' | 'simulation' } | null>(null);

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
        const tokK = Math.round((Number(res.planned_tokens || 0) / 1000));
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
      setGoalError('Enter a task goal above or click one of the example chips.');
      document.getElementById('task-input')?.focus();
      return;
    }
    setGoalError('');
    useStore.setState({ phase: 'workspace', mode });
    sfx.setEnabled(useStore.getState().settings.sound);
    engine.start(mode === 'replay' ? GOLDEN_GOAL : g);
  };

  const chips = appMode === 'swarm' ? SWARM_CHIPS : CHIPS;

  return (
    <div className="relative h-full w-full overflow-y-auto overflow-x-hidden">
      <div className="fixed inset-0 z-0 pointer-events-none">
        {appMode === 'swarm' ? <SwarmCanvas ambient /> : <OfficeCanvas ambient />}
      </div>
      <div className="fixed inset-0 z-0 blueprint-grid pointer-events-none" />
      <div className="fixed inset-0 z-10 bg-gradient-to-r from-[#FAF7F2]/95 via-[#FAF7F2]/75 to-transparent pointer-events-none" />
      <div className="relative z-20 min-h-full flex items-center py-2">
        <div className="max-w-xl px-8 lg:px-14 py-2">
          <motion.div initial={{ opacity: 0, y: 18 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.6 }}>
            <div className="flex items-center gap-2 mb-3">
              <div className="w-8 h-8 rounded-lg flex items-center justify-center" style={{ background: 'var(--accent)' }}>
                <span className="font-heading font-bold text-white text-sm">R</span>
              </div>
              <span className="font-heading font-bold text-xl tracking-tight">{PRODUCT_NAME}</span>
              <span className="ml-2 text-[10px] font-mono uppercase tracking-wider rounded-full border border-ink/20 px-2 py-0.5">
                {mode === 'replay' ? 'REPLAY' : USE_MOCK ? 'SIMULATION' : 'LIVE'}
              </span>
            </div>
            <h1 className="font-heading font-bold text-3xl lg:text-4xl leading-tight tracking-tight mb-2.5">
              {appMode === 'swarm' ? (
                <>
                  Convene {swarmSize} agents at the round table.<br />
                  <span style={{ color: 'var(--accent)' }}>Watch them debate</span>, vote, and build consensus.
                </>
              ) : (
                <>
                  Hand one manager a task.<br />
                  <span style={{ color: 'var(--accent)' }}>Watch a whole team</span> sit down, argue, grab coffee, and ship it.
                </>
              )}
            </h1>
            <p className="font-body text-sm text-ink/70 mb-3 max-w-md">
              {appMode === 'swarm'
                ? 'Structured six-round deliberation protocol: Frame → Diverge → Cluster → Critique → Vote → Synthesize with diversity preservation.'
                : 'The manager triages your task herself — a quick summary gets done solo before the coffee cools; a full build hires a team for a whole workday, breaks and all.'}
            </p>

            {/* Mode toggle */}
            <div className="flex items-center justify-between mb-4 pb-3 border-b border-ink/10">
              <div className="flex rounded-xl border border-ink/15 p-0.5 bg-paper">
                <button
                  type="button"
                  onClick={() => useStore.setState({ appMode: 'office' })}
                  className={`rounded-lg px-3 py-1.5 text-xs font-heading transition-all ${
                    appMode === 'office' ? 'text-white shadow-xs' : 'text-ink/60 hover:text-ink'
                  }`}
                  style={appMode === 'office' ? { background: 'var(--accent)' } : {}}
                >
                  Office mode
                </button>
                <button
                  type="button"
                  onClick={() => useStore.setState({ appMode: 'swarm' })}
                  className={`rounded-lg px-3 py-1.5 text-xs font-heading transition-all ${
                    appMode === 'swarm' ? 'text-white shadow-xs' : 'text-ink/60 hover:text-ink'
                  }`}
                  style={appMode === 'swarm' ? { background: 'var(--accent)' } : {}}
                >
                  Swarm mode
                </button>
              </div>

              {appMode === 'swarm' && (
                <div className="flex items-center gap-1">
                  <span className="text-[11px] font-mono text-ink/50 mr-1">Agents:</span>
                  {([10, 20, 30, 40, 50] as const).map((n) => (
                    <button
                      key={n}
                      type="button"
                      onClick={() => useStore.setState({ swarmSize: n })}
                      className={`rounded-md px-2 py-1 text-xs font-mono border transition-all ${
                        swarmSize === n
                          ? 'border-transparent text-white font-bold'
                          : 'border-ink/15 text-ink/70 hover:border-ink/40'
                      }`}
                      style={swarmSize === n ? { background: 'var(--accent)' } : {}}
                    >
                      {n}
                    </button>
                  ))}
                </div>
              )}
            </div>

            <div className="flex gap-2 mb-1">
              <input
                id="task-input" name="goal" aria-label="Task goal" value={goal}
                onChange={(e) => { setGoal(e.target.value); if (goalError) setGoalError(''); }}
                onKeyDown={(e) => e.key === 'Enter' && open()}
                placeholder={appMode === 'swarm' ? 'Topic for the swarm to deliberate…' : 'Describe a task for the manager…'}
                className="flex-1 rounded-xl border border-ink/15 bg-white/90 px-4 py-3 font-body text-sm outline-none focus:border-ink/40 shadow-sm"
              />
              <VoiceButton onTranscript={(t: string) => { setGoal((prev: string) => prev ? prev + ' ' + t : t); if (goalError) setGoalError(''); }} />
              <button type="button" onClick={open}
                className="rounded-xl px-5 py-3 font-heading font-semibold text-sm text-white shadow-md transition-transform hover:scale-[1.02]"
                style={{ background: 'var(--accent)' }}>
                {appMode === 'swarm' ? 'Convene swarm' : 'Open the office'}
              </button>
            </div>
            {goalError && (
              <p className="text-xs font-body text-rose-600 mb-1.5" role="alert">{goalError}</p>
            )}

            {/* live preview or swarm estimate + triage.override */}
            {preview && (
              <div className="mt-1.5 text-[11px] font-body text-ink/60 space-y-1">
                <div className="flex items-center gap-2 flex-wrap">
                  <span className="font-mono">≈</span>
                  <span className="capitalize font-medium">{preview.task_class.replace(/_/g, ' ')} · {triageOverride?.intensity ?? preview.intensity}</span>
                  {(triageOverride?.intensity ?? preview.intensity) === 'light' && <span className="text-ink/40">· sprint, no coffee breaks</span>}
                  {preview.departments.length > 0 && (
                    <span className="text-ink/40">· {(triageOverride?.departments ?? preview.departments.map((d) => d.id)).join(', ')}</span>
                  )}
                  <span className="text-ink/35">(override:)</span>
                  {(['light', 'standard', 'heavy'] as const).map((lvl) => {
                    const active = (triageOverride?.intensity ?? preview.intensity) === lvl;
                    return (
                      <button
                        key={lvl}
                        type="button"
                        onClick={() => useStore.setState({ triageOverride: { ...triageOverride, intensity: lvl } })}
                        className={`px-1.5 py-0.5 rounded border text-[10px] font-mono ${active ? 'text-white border-transparent' : 'border-ink/15 text-ink/60 hover:border-ink/35'}`}
                        style={active ? { background: 'var(--accent)' } : {}}
                      >
                        {lvl}
                      </button>
                    );
                  })}
                </div>
              </div>
            )}

            {mode === 'replay' && !USE_MOCK && pastRuns.length > 0 && (
              <div className="mt-2 flex items-center gap-2 text-xs font-body text-ink/70">
                <span className="font-mono text-[11px]">Replay run:</span>
                <select
                  id="replay-run-select"
                  name="replay-run"
                  value={selectedReplayRunId ?? pastRuns[0]?.run_id ?? ''}
                  onChange={(e) => useStore.setState({ selectedReplayRunId: e.target.value })}
                  className="rounded-lg border border-ink/15 bg-white/90 px-2 py-1 text-xs font-mono max-w-[260px]"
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
              <div className="rounded-xl border border-ink/10 p-2.5 my-2.5 bg-white/60 font-mono text-xs flex items-center justify-between">
                <div className="flex gap-3 text-ink/70 items-center">
                  <span>~{liveEstimate.calls} calls</span>
                  <span>~{liveEstimate.tokens} tokens</span>
                  <span>~{liveEstimate.time}</span>
                  <span className="text-[10px] uppercase px-1.5 py-0.5 rounded bg-ink/8 text-ink/55">
                    {liveEstimate.source}
                  </span>
                </div>
                {liveEstimate.warning && (
                  <span className="text-[10px] text-[#e0a13a] font-semibold">{liveEstimate.warning}</span>
                )}
              </div>
            )}

            <div className="flex flex-wrap gap-1.5 mb-3 mt-2">
              {chips.map((c) => (
                <button key={c} onClick={() => setGoal(c)}
                  className="rounded-full border border-ink/15 bg-white/70 px-3 py-1 text-xs font-body hover:border-ink/40 transition-colors">
                  {c.length > 44 ? c.slice(0, 43) + '…' : c}
                </button>
              ))}
            </div>

            <div className="flex items-center gap-4 flex-wrap">
              <label className="flex items-center gap-2 text-xs font-body text-ink/70">
                Model
                <select id="model-select" name="model" value={modelId} onChange={(e) => useStore.setState({ modelId: e.target.value })}
                  className="rounded-lg border border-ink/15 bg-white/90 px-2 py-1 text-xs max-w-[170px]">
                  {models.map((m) => <option key={m.id} value={m.id}>{m.label}</option>)}
                </select>
              </label>
              <div className="flex rounded-lg border border-ink/15 overflow-hidden text-xs font-heading">
                {PROFILES.map((p) => (
                  <button key={p.id} title={p.hint} onClick={() => useStore.setState({ profile: p.id })}
                    className={`px-3 py-1 ${profile === p.id ? 'text-white' : 'text-ink/70'}`}
                    style={profile === p.id ? { background: 'var(--accent)' } : {}}>
                    {p.label}
                  </button>
                ))}
              </div>
              <div className="flex rounded-lg border border-ink/15 overflow-hidden text-xs font-heading">
                {(['live', 'replay'] as const).map((m) => (
                  <button key={m} onClick={() => setMode(m)}
                    className={`px-3 py-1 ${mode === m ? 'text-white' : 'text-ink/70'}`}
                    style={mode === m ? { background: 'var(--accent)' } : {}}>
                    {m === 'live' ? 'Live' : 'Replay'}
                  </button>
                ))}
              </div>
              <label className="flex items-center gap-2 text-xs font-body text-ink/70">
                Company color
                <input id="company-color-input" name="accent" type="color" value={accent} onChange={(e) => {
                  useStore.setState({ accent: e.target.value });
                  document.documentElement.style.setProperty('--accent', e.target.value);
                  setAccent(e.target.value); resetAccentBlend();
                }} className="w-7 h-7 rounded-lg" />
              </label>
            </div>
            <p className="mt-3 text-[10px] font-body text-ink/45">
              Profile: {PROFILES.find((p) => p.id === profile)!.hint}
            </p>
          </motion.div>
        </div>
      </div>
      <div className="absolute bottom-4 right-6 flex items-center gap-3 text-[11px] font-mono text-ink/50">
        <Icon d={I.cube} size={13} /> triage → org → RealGravity workers · {USE_MOCK ? 'mock event stream' : 'live bridge'}
      </div>
    </div>
  );
}

