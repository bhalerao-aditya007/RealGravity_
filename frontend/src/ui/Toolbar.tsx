import { useTranslation } from 'react-i18next';
import { useStore } from '@/state/store';
import { Icon, I } from './Icons';
import { cameraCtl } from '@/three/cameraCtl';
import { engine } from '@/state/engine';
import { LAYOUT } from '@/config/layout';
import { setAccent, resetAccentBlend } from '@/three/materials';
import { USE_MOCK } from '@/api/client';
import { PRODUCT_NAME } from '@/config/env';
import { LanguageSwitcher } from './LanguageSwitcher';
import { formatClock } from '@/i18n/format';

const SPEEDS = [1, 10, 60];

interface ToolbarProps {
  soundEnabled?: boolean;
  onToggleSound?: () => void;
  alertCount?: number;
  onOpenAlerts?: () => void;
  onOpenHelp?: () => void;
}

export function Toolbar({
  soundEnabled = true,
  onToggleSound,
  alertCount = 0,
  onOpenAlerts,
  onOpenHelp,
}: ToolbarProps) {
  const { t } = useTranslation(['office', 'run', 'common', 'onboarding']);
  const appMode = useStore((x) => x.appMode);
  const swarmSize = useStore((x) => x.swarmSize);
  const accent = useStore((x) => x.accent);
  const view = useStore((x) => x.view);
  const flows = useStore((x) => x.flows);
  const night = useStore((x) => x.night);
  const speed = useStore((x) => x.speed);
  const paused = useStore((x) => x.paused);
  const triage = useStore((x) => x.triage);
  const profile = useStore((x) => x.profile);
  const sandboxMode = useStore((x) => x.sandboxMode);
  const simClock = useStore((x) => x.simClock);
  const realElapsed = useStore((x) => x.realElapsed);
  const modelId = useStore((x) => x.modelId);
  const models = useStore((x) => x.models);
  const mode = useStore((x) => x.mode);
  const report = useStore((x) => x.report);
  const dev = useStore((x) => x.dev);
  const demoMode = useStore((x) => x.demoMode);
  const pauseState = useStore((x: any) => x.pauseState);
  const runId = useStore((x: any) => x.runId);
  const tasks = useStore((x) => x.tasks);

  const applyAccent = (hex: string) => {
    useStore.setState({ accent: hex });
    document.documentElement.style.setProperty('--accent', hex);
    setAccent(hex);
    resetAccentBlend();
  };

  const finishingCount = Object.values(tasks).filter(
    (tk: any) => tk.status === 'running' || tk.status === 'finishing',
  ).length;
  const isPaused = pauseState === 'paused' || paused;
  const isBusyPause = pauseState === 'pausing' || pauseState === 'resuming';

  return (
    <header className="shrink-0 flex flex-wrap items-center justify-between gap-2 px-2 sm:px-3 py-1.5 border-b border-ink/15 bg-[#FAF7F2]/95 backdrop-blur-md relative z-20 shadow-xs">
      {/* Left: Logo (icon-only on mobile) + core mode */}
      <div className="flex items-center gap-1.5 sm:gap-2 min-w-0">
        <button
          type="button"
          onClick={() => cameraCtl.fit()}
          aria-label={PRODUCT_NAME}
          className="min-h-[44px] min-w-[44px] flex items-center justify-center gap-2 rounded-lg px-1"
        >
          <span
            aria-hidden="true"
            className="w-8 h-8 rounded-lg flex items-center justify-center shadow-xs"
            style={{ background: 'linear-gradient(135deg, var(--accent) 0%, #2B2B2E 100%)' }}
          >
            <span className="font-heading font-black text-white text-xs tracking-wider">R</span>
          </span>
          <span className="hidden md:inline font-heading font-bold text-sm tracking-tight text-ink">
            {PRODUCT_NAME}
          </span>
        </button>

        {/* Visible LanguageSwitcher on every screen */}
        <LanguageSwitcher compact />

        {/* Mobile-friendly sound toggle, alerts badge, help/replay tour */}
        {onToggleSound && (
          <button
            type="button"
            onClick={onToggleSound}
            aria-label={soundEnabled ? t('common:actions.mute') : t('common:actions.unmute')}
            title={soundEnabled ? t('common:actions.mute') : t('common:actions.unmute')}
            aria-pressed={!soundEnabled}
            className="min-h-[44px] min-w-[44px] flex items-center justify-center rounded-xl border border-ink/20 bg-white/90 text-ink hover:bg-white"
          >
            <Icon d={soundEnabled ? I.volume : I.volumeOff} size={18} />
          </button>
        )}

        {onOpenAlerts && (
          <button
            type="button"
            onClick={onOpenAlerts}
            aria-label={t('common:nav.alerts')}
            className="relative min-h-[44px] min-w-[44px] flex items-center justify-center rounded-xl border border-ink/20 bg-white/90 text-ink hover:bg-white"
          >
            <Icon d={I.bell} size={18} />
            {alertCount > 0 && (
              <span
                aria-hidden="true"
                className="absolute -top-1 -right-1 min-w-[20px] h-5 px-1 rounded-full bg-[#b91c1c] text-white text-[11px] font-bold flex items-center justify-center"
              >
                {alertCount}
              </span>
            )}
          </button>
        )}

        {onOpenHelp && (
          <button
            type="button"
            onClick={onOpenHelp}
            aria-label={t('onboarding:replay')}
            title={t('onboarding:replay')}
            className="min-h-[44px] min-w-[44px] flex items-center justify-center rounded-xl border border-ink/20 bg-white/90 text-ink hover:bg-white"
          >
            <Icon d={I.help} size={18} />
          </button>
        )}

        {/* Desktop view controls */}
        <div className="hidden lg:flex items-center gap-1.5">
          <div className="w-px h-5 bg-ink/15 mx-0.5" />

          <span
            className="text-xs font-mono px-2 py-0.5 rounded-full whitespace-nowrap"
            style={{
              background: appMode === 'swarm' ? 'var(--accent)' : 'transparent',
              color: appMode === 'swarm' ? '#fff' : '#b45309',
              border: '1px solid var(--accent)',
            }}
          >
            {appMode === 'swarm' ? `${t('common:modes.swarm')} · ${swarmSize}` : t('common:modes.office')}
          </span>

          <label className="relative cursor-pointer flex items-center min-h-[36px] min-w-[36px] justify-center" title={t('office:toolbar.accentColor')}>
            <span className="sr-only">{t('office:toolbar.accentColor')}</span>
            <input type="color" value={accent} onChange={(e) => applyAccent(e.target.value)} className="sr-only" />
            <span className="w-5 h-5 rounded-full border-2 border-white shadow-xs" style={{ background: accent }} />
          </label>

          <div className="flex rounded-lg border border-ink/20 overflow-hidden text-xs font-heading bg-white/80">
            {(['3d', 'blueprint'] as const).map((v) => (
              <button
                key={v}
                type="button"
                onClick={() => {
                  useStore.setState({ view: v });
                  cameraCtl.setView(v === '3d' ? '3d' : 'top');
                }}
                className={`min-h-[36px] px-2 py-1 flex items-center gap-1 ${
                  view === v ? 'text-white font-medium' : 'text-ink/75 hover:text-ink'
                }`}
                style={view === v ? { background: 'var(--accent)' } : undefined}
              >
                <Icon d={v === '3d' ? I.cube : I.grid} size={13} />
                <span>{v === '3d' ? t('office:toolbar.view3d') : t('office:toolbar.viewBlueprint')}</span>
              </button>
            ))}
          </div>

          {appMode === 'office' && (
            <ToolbarBtn active={flows} onClick={() => useStore.setState({ flows: !flows })} icon={I.flow} label={t('office:toolbar.flows')} />
          )}

          <ToolbarBtn
            active={night}
            onClick={() => useStore.setState({ night: !night })}
            icon={night ? I.sun : I.moon}
            label={night ? t('office:toolbar.day') : t('office:toolbar.night')}
          />

          <div className="flex rounded-lg border border-ink/20 overflow-hidden font-mono text-xs bg-white/80">
            {SPEEDS.map((f) => (
              <button
                key={f}
                type="button"
                onClick={() => {
                  useStore.setState({ speed: f });
                  engine.setSpeed(f);
                }}
                className={`min-h-[36px] px-2 py-1 ${speed === f ? 'text-white font-bold' : 'text-ink/75 hover:text-ink'}`}
                style={speed === f ? { background: 'var(--accent)' } : undefined}
              >
                {f}x
              </button>
            ))}
          </div>

          <button
            type="button"
            onClick={async () => {
              const newAction = isPaused ? 'resume' : 'pause';
              const newState = isPaused ? 'resuming' : 'pausing';
              useStore.setState({ pauseState: newState } as any);
              try {
                if (runId) {
                  await fetch(`/api/runs/${runId}/steer`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ action: newAction }),
                  });
                }
                useStore.setState({ pauseState: isPaused ? 'playing' : 'paused', paused: !isPaused } as any);
              } catch {
                useStore.setState({ pauseState: isPaused ? 'paused' : 'playing' } as any);
              }
            }}
            disabled={isBusyPause}
            className="min-h-[36px] px-2.5 py-1 flex items-center gap-1 rounded-lg border border-amber-600/40 bg-amber-50 text-xs font-heading font-medium text-amber-900 hover:bg-amber-100"
          >
            {isBusyPause ? (
              <span>{pauseState === 'pausing' ? t('run:status.pausing') : t('run:status.resuming')}</span>
            ) : isPaused ? (
              <><Icon d={I.play} size={12} /> <span>{t('run:controls.resume')}</span></>
            ) : (
              <><Icon d={I.pause} size={12} /> <span>{t('run:controls.pause')}</span></>
            )}
          </button>
        </div>
      </div>

      {/* Right section (desktop extras + mobile settings button) */}
      <div className="flex items-center gap-1.5">
        <div className="hidden xl:flex items-center gap-1.5">
          {isPaused && (
            <span className="text-xs font-mono px-2 py-0.5 rounded border border-amber-500/40 bg-amber-50 text-amber-900 whitespace-nowrap">
              {t('run:status.paused')}
              {finishingCount > 0 ? ` — ${t('run:status.finishing', { count: finishingCount })}` : ''}
            </span>
          )}
          {triage && (
            <span className="text-xs font-mono px-2 py-0.5 rounded-full border border-ink/20 text-ink/80 bg-white/80 whitespace-nowrap">
              {triage.break_policy.pace === 'sprint'
                ? t('office:toolbar.sprint')
                : triage.break_policy.pace === 'workday'
                ? t('office:toolbar.workday')
                : t('office:toolbar.normal')}
            </span>
          )}
          <span className="text-xs font-mono px-2 py-0.5 rounded-full border border-ink/20 text-ink/80 bg-white/80">{profile}</span>
          <span className="text-xs font-mono px-2 py-0.5 rounded-full border border-ink/20 text-ink/80 bg-white/80">{sandboxMode}</span>
          <div className="font-mono text-xs tabular text-ink/80 flex items-center gap-1.5 bg-white/80 px-2 py-1 rounded-md border border-ink/15">
            <span title={t('office:toolbar.simClockTitle')} className="font-semibold">{simClock}</span>
            <span aria-hidden="true" className="text-ink/40">|</span>
            <span title={t('office:toolbar.realClockTitle')}>{formatClock(realElapsed)}</span>
          </div>
          <select
            aria-label={t('office:toolbar.modelRoutingTitle')}
            value={modelId}
            onChange={(e) => useStore.setState({ modelId: e.target.value })}
            className="min-h-[36px] rounded-lg border border-ink/20 bg-white px-2 py-1 text-xs font-mono max-w-[140px] truncate text-ink"
          >
            {models.map((m) => <option key={m.id} value={m.id}>{m.label}</option>)}
          </select>
          <select
            aria-label={t('office:toolbar.jumpZone')}
            onChange={(e) => e.target.value && cameraCtl.jumpZone(e.target.value)}
            defaultValue=""
            className="min-h-[36px] rounded-lg border border-ink/20 bg-white px-2 py-1 text-xs font-body max-w-[120px] truncate text-ink"
          >
            <option value="">{t('office:toolbar.jumpZone')}</option>
            {LAYOUT.zones.map((z) => <option key={z.id} value={z.id}>{z.name}</option>)}
          </select>
        </div>

        <div className="hidden md:flex items-center gap-1.5">
          <div className="flex rounded-lg border border-ink/20 overflow-hidden text-xs font-heading bg-white/80">
            {(['live', 'replay'] as const).map((m) => (
              <button
                key={m}
                type="button"
                onClick={() => useStore.setState({ mode: m })}
                className={`min-h-[36px] px-2 py-1 ${mode === m ? 'text-white font-medium' : 'text-ink/75 hover:text-ink'}`}
                style={mode === m ? { background: 'var(--accent)' } : undefined}
              >
                {m === 'live' ? t('run:landing.liveLabel') : t('run:landing.replayLabel')}
              </button>
            ))}
          </div>
          <ToolbarBtn onClick={() => useStore.setState({ reportOpen: true })} icon={I.download} label={t('office:toolbar.export')} disabled={!report} />
          <ToolbarBtn active={dev} onClick={() => useStore.setState({ dev: !dev })} icon={I.bug} label={t('office:toolbar.dev')} />
        </div>

        <button
          type="button"
          onClick={() => useStore.setState({ settingsOpen: true })}
          aria-label={t('common:nav.settings')}
          title={t('common:nav.settings')}
          className="min-h-[44px] min-w-[44px] flex items-center justify-center rounded-xl border border-ink/20 bg-white/90 text-ink hover:bg-white"
        >
          <Icon d={I.settings} size={18} />
        </button>

        {mode === 'replay' ? (
          <span className="hidden sm:inline text-xs font-mono px-2 py-0.5 rounded border border-sky-600/35 bg-sky-50 text-sky-900 font-semibold" title={t('office:toolbar.replayTitle')}>
            {t('common:modes.replay')}
          </span>
        ) : USE_MOCK || demoMode ? (
          <span className="hidden sm:inline text-xs font-mono px-2 py-0.5 rounded border border-amber-600/35 bg-amber-50 text-amber-900 font-semibold" title={t('office:toolbar.simTitle')}>
            {t('common:modes.simulation')}
          </span>
        ) : (
          <span className="hidden sm:inline-flex items-center gap-1 text-xs font-mono px-2 py-0.5 rounded border border-emerald-600/35 bg-emerald-50 text-emerald-900 font-semibold" title={t('office:toolbar.liveTitle')}>
            <span aria-hidden="true" className="w-1.5 h-1.5 rounded-full bg-emerald-600 animate-pulse" />
            {t('common:modes.live')}
          </span>
        )}
      </div>
    </header>
  );
}

function ToolbarBtn({
  active,
  onClick,
  icon,
  label,
  disabled,
}: {
  active?: boolean;
  onClick: () => void;
  icon: string;
  label: string;
  disabled?: boolean;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      title={label}
      aria-label={label}
      className={`min-h-[36px] flex items-center gap-1 rounded-lg px-2 py-1 text-xs border transition-all ${
        active
          ? 'border-transparent text-white shadow-xs'
          : 'border-ink/20 text-ink/80 bg-white/80 hover:border-ink/45 hover:bg-white'
      } ${disabled ? 'opacity-40 pointer-events-none' : ''}`}
      style={active ? { background: 'var(--accent)' } : undefined}
    >
      <Icon d={icon} size={13} />
      {label && <span className="font-heading hidden md:inline">{label}</span>}
    </button>
  );
}
