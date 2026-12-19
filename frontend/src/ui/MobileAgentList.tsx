import { useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import { useStore } from '@/state/store';
import { StatusDot } from './LeftPanel';
import { Icon, I } from './Icons';
import { deptStyle } from './deptUtils';
import { formatNumber } from '@/i18n/format';
import { SWARM_PHASES } from '@/swarm/SwarmPanel';

interface MobileAgentListProps {
  show3d: boolean;
  onToggle3d: () => void;
}

/**
 * Lightweight 2D mobile view (default on <= 767px) replacing the heavy 3D WebGL canvas.
 * Shows agent status cards (Office mode) or phase stepper + clusters/votes (Swarm mode),
 * with an opt-in "View 3D" button.
 */
export function MobileAgentList({ show3d, onToggle3d }: MobileAgentListProps) {
  const { t } = useTranslation(['office', 'swarm', 'common']);
  const appMode = useStore((s) => s.appMode);
  const agents = useStore((s) => s.agents);
  const order = useStore((s) => s.order);
  const tasks = useStore((s) => s.tasks);
  const sw = useStore((s) => s.swarm);

  const orderedAgents = useMemo(() => order.map((id) => agents[id]).filter(Boolean), [order, agents]);
  const phaseIdx = SWARM_PHASES.indexOf(sw.phase as any);
  const leaderboard = useMemo(() => {
    const sc = sw.tally?.scores ?? [];
    return [...sc].sort((a, b) => b.score - a.score || b.votes - a.votes).slice(0, 6);
  }, [sw.tally]);
  const maxVotes = Math.max(1, ...leaderboard.map((x) => x.votes));

  return (
    <div className="flex flex-col h-full overflow-y-auto p-3 space-y-3 pb-24">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="font-heading font-bold text-lg text-ink">
            {appMode === 'swarm' ? t('swarm:title') : t('office:list2d.title')}
          </h1>
          <p className="text-xs text-ink/70 font-body">{t('office:list2d.subtitle')}</p>
        </div>
        <button
          type="button"
          onClick={onToggle3d}
          className="min-h-[44px] rounded-xl border border-ink/25 bg-white px-3 py-2 text-xs font-heading font-semibold text-ink flex items-center gap-1.5 shadow-sm"
        >
          <Icon d={show3d ? I.list : I.cube} size={15} />
          <span>{show3d ? t('common:actions.view2d') : t('common:actions.view3d')}</span>
        </button>
      </div>

      {appMode === 'swarm' ? (
        <div className="space-y-3">
          <div className="rounded-2xl border border-ink/15 bg-white/90 p-3 space-y-2">
            <div className="flex flex-wrap gap-1.5" role="list">
              {SWARM_PHASES.map((p, i) => {
                const done = i < phaseIdx || sw.phase === 'done';
                const current = i === phaseIdx && sw.phase !== 'done';
                return (
                  <span
                    key={p}
                    role="listitem"
                    className={`text-xs px-2.5 py-1 rounded-full border font-medium ${
                      done
                        ? 'bg-emerald-700 text-white border-emerald-700'
                        : current
                        ? 'text-white border-transparent'
                        : 'bg-paper text-ink/80 border-ink/20'
                    }`}
                    style={current ? { background: 'var(--accent)' } : undefined}
                  >
                    {t(`swarm:phases.${p}`)}
                  </span>
                );
              })}
            </div>
            <div className="text-xs font-mono text-ink/70">
              {sw.phase === 'done'
                ? t('swarm:roundComplete', { round: formatNumber(sw.round) })
                : t('swarm:round', { round: formatNumber(sw.round) })}
            </div>
          </div>

          {leaderboard.length > 0 && (
            <div className="rounded-2xl border border-ink/15 bg-white/90 p-3 space-y-2">
              <h2 className="text-sm font-heading font-semibold text-ink">{t('swarm:leaderboard')}</h2>
              {leaderboard.map((sc, idx) => {
                const idea = sw.ideas[sc.idea_id];
                return (
                  <div key={sc.idea_id} className="space-y-1">
                    <div className="flex items-start justify-between gap-2 text-xs">
                      <span lang="en" dir="auto" className="font-body text-ink rg-wrap">
                        #{idx + 1} {idea?.text ?? sc.idea_id}
                      </span>
                      <span className="font-mono shrink-0 text-ink/80">{sc.score.toFixed(1)} · {sc.votes}</span>
                    </div>
                    <div className="h-2 rounded-full bg-ink/10 overflow-hidden">
                      <div className="h-full rounded-full" style={{ width: `${(sc.votes / maxVotes) * 100}%`, background: 'var(--accent)' }} />
                    </div>
                  </div>
                );
              })}
            </div>
          )}

          {Object.keys(sw.agents).length === 0 ? (
            <div className="rounded-2xl border border-dashed border-ink/25 bg-white/60 p-6 text-center text-sm text-ink/70">
              {t('swarm:hallEmpty')}
            </div>
          ) : (
            <div className="space-y-2">
              {Object.values(sw.agents).map((a: any) => (
                <button
                  key={a.id}
                  type="button"
                  onClick={() => useStore.setState({ selected: a.id, inspectorOpen: true, drawerOpen: false })}
                  className="w-full min-h-[56px] rounded-2xl border border-ink/15 bg-white/90 p-3 text-left flex items-center gap-3 shadow-xs"
                >
                  <StatusDot status={a.status ?? 'IDLE'} />
                  <div className="flex-1 min-w-0">
                    <div className="font-heading font-semibold text-sm text-ink truncate">{a.name}</div>
                    <div className="text-xs text-ink/70 font-mono truncate">{a.department ?? a.role}</div>
                  </div>
                </button>
              ))}
            </div>
          )}
        </div>
      ) : orderedAgents.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-ink/25 bg-white/60 p-6 text-center text-sm text-ink/70">
          {t('office:list2d.empty')}
        </div>
      ) : (
        <div className="space-y-2">
          {orderedAgents.map((a) => {
            const tk = a.current_task_id ? tasks[a.current_task_id] : null;
            const pct = tk?.progress_pct ?? (a.status === 'COMPLETE' ? 100 : 0);
            const roleLabel =
              a.id === 'L_critic'
                ? t('office:org.critic')
                : a.role === 'manager'
                ? t('office:org.manager')
                : a.role === 'lead'
                ? t('office:org.lead')
                : a.department || t('office:org.worker');

            return (
              <button
                key={a.id}
                type="button"
                onClick={() => useStore.setState({ selected: a.id, inspectorOpen: true, drawerOpen: false })}
                className="w-full min-h-[64px] rounded-2xl border border-ink/15 bg-white/95 p-3 text-left flex items-start gap-3 shadow-xs"
              >
                <span
                  aria-hidden="true"
                  className="w-1.5 self-stretch rounded-full shrink-0"
                  style={{ background: a.department ? deptStyle(a.department) : 'var(--accent)' }}
                />
                <div className="pt-1">
                  <StatusDot status={a.status} />
                </div>
                <div className="flex-1 min-w-0 space-y-1">
                  <div className="flex flex-wrap items-center justify-between gap-1">
                    <span className="font-heading font-semibold text-sm text-ink truncate">{a.name}</span>
                    <span className="text-xs font-mono px-2 py-0.5 rounded bg-ink/8 text-ink/80">{roleLabel}</span>
                  </div>
                  {tk && (
                    <div lang="en" dir="auto" className="text-xs text-ink/75 rg-wrap line-clamp-2">
                      {tk.id}: {tk.description}
                    </div>
                  )}
                  <div className="flex items-center gap-2">
                    <div className="flex-1 h-2 rounded-full bg-ink/10 overflow-hidden">
                      <div
                        className="h-full rounded-full transition-all"
                        style={{ width: `${pct}%`, background: pct >= 100 ? '#15803d' : 'var(--accent)' }}
                      />
                    </div>
                    <span className="text-xs font-mono tabular text-ink/80 shrink-0">{formatNumber(pct)}%</span>
                  </div>
                </div>
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}
