import { motion } from 'framer-motion';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useStore } from '@/state/store';
import { Icon, I } from './Icons';
import { deptStyle, STATUS_COLORS } from './deptUtils';
import { director } from '@/sim/director';
import { cameraCtl } from '@/three/cameraCtl';
import { engine } from '@/state/engine';
import { roleDef, roleCss } from '@/swarm/roles';
import { swarmDirector } from '@/swarm/directorRef';
import { formatNumber } from '@/i18n/format';

const stageColor = (st: number) =>
  ['#e8dfd0', '#f4d58d', '#e8a44d', '#d64545'][Math.min(3, Math.max(0, st))] ?? '#e8dfd0';

export function Inspector() {
  const { t } = useTranslation(['office', 'swarm', 'common']);
  const selected = useStore((s) => s.selected);
  const open = useStore((s) => s.inspectorOpen);
  const agents = useStore((s) => s.agents);
  const tasks = useStore((s) => s.tasks);
  const terminal = useStore((s) => s.terminal);
  const followId = useStore((s) => s.followId);
  const contextStages = useStore((s) => s.contextStages);
  const fileEdits = useStore((s) => s.fileEdits);
  const checkpoint = useStore((s) => s.checkpoint);
  const sandboxMode = useStore((s) => s.sandboxMode);
  const appMode = useStore((s) => s.appMode);
  const swarm = useStore((s) => s.swarm);
  const [tab, setTab] = useState<'profile' | 'live'>('profile');

  if (!open || !selected) return null;
  const a = agents[selected];
  const swAgent = appMode === 'swarm' && selected ? swarm.agents[selected] : null;
  const swRt = swAgent ? swarmDirector.rt(swAgent.id) : null;
  if (!a && !swAgent) return null;

  const task = a?.current_task_id ? tasks[a.current_task_id] : null;
  const reports = a ? Object.values(tasks).filter((tk) => tk.assigned_agent === a.id) : [];
  const isCode = (a?.engine?.kind === 'code') || (fileEdits[selected]?.length ?? 0) > 0;
  const energy = a ? Math.round(a.energy) : Math.round(swAgent?.energy ?? 100);
  const tired =
    energy > 75
      ? t('office:inspector.fresh')
      : energy > 50
      ? t('office:inspector.steady')
      : energy > 30
      ? t('office:inspector.tired')
      : t('office:inspector.needsCoffee');
  const stage = a ? contextStages[a.id] : undefined;

  return (
    <motion.div
      initial={{ opacity: 0, x: 30 }}
      animate={{ opacity: 1, x: 0 }}
      exit={{ opacity: 0 }}
      transition={{ duration: 0.2 }}
      role="region"
      aria-label={swAgent?.name ?? a?.name ?? ''}
      className="fixed md:absolute inset-x-2 bottom-2 md:inset-x-auto md:bottom-auto md:top-16 md:right-4 w-auto md:w-80 max-h-[75dvh] rounded-2xl border border-ink/20 bg-paper/98 backdrop-blur shadow-2xl z-30 flex flex-col overflow-hidden"
    >
      <div className="flex items-center gap-2 p-3 border-b border-ink/15">
        <div
          aria-hidden="true"
          className="w-9 h-9 rounded-xl flex items-center justify-center text-white font-heading font-bold shrink-0"
          style={{
            background: swAgent
              ? (swAgent.role === 'manager' ? 'var(--accent)' : roleCss(swAgent.department))
              : (a?.department ? deptStyle(a.department) : 'var(--accent)'),
          }}
        >
          {(swAgent?.name ?? a?.name ?? '?')[0]}
        </div>
        <div className="flex-1 min-w-0">
          <div className="font-heading font-semibold text-sm truncate">{swAgent?.name ?? a?.name}</div>
          <div className="text-xs font-mono text-ink/70 truncate">
            {swAgent
              ? (swAgent.role === 'manager'
                ? t('swarm:moderator')
                : t('swarm:seatLabel', { role: roleDef(swAgent.department).label, seat: swAgent.seat_index + 1 }))
              : `${a?.role}${a?.department ? ` · ${a.department}` : ''} · ${a?.engine?.label} · ${sandboxMode}`}
          </div>
        </div>
        <button
          type="button"
          onClick={() => useStore.setState({ inspectorOpen: false, selected: null, followId: null })}
          aria-label={t('common:actions.close')}
          className="min-h-[44px] min-w-[44px] flex items-center justify-center rounded-lg text-ink/70 hover:bg-ink/5 shrink-0"
        >
          <Icon d={I.x} size={18} />
        </button>
      </div>

      {swAgent ? (
        <div className="p-3 space-y-4 overflow-y-auto">
          {swRt && (
            <div className="rounded-xl border border-ink/15 p-2.5 space-y-1 font-mono text-xs bg-white/60">
              <div className="flex justify-between text-ink/75"><span>{t('office:inspector.state')}</span><span className="text-ink font-semibold">{swRt.state}</span></div>
              <div className="flex justify-between text-ink/75"><span>{t('office:inspector.activity')}</span><span className="text-ink font-semibold">{swRt.activity}</span></div>
              <div className="flex justify-between text-ink/75"><span>{t('office:inspector.speed')}</span><span>{swRt.speed.toFixed(2)} m/s</span></div>
            </div>
          )}
          <Meter label={t('office:inspector.energy')} value={energy} max={100} sub={`${formatNumber(energy)}% · ${tired}`} color="var(--accent)" />
          <Meter
            label={t('office:inspector.context')}
            value={swAgent.context_tokens ?? 0}
            max={swAgent.context_max || 32768}
            sub={(() => {
              const tok = swAgent.context_tokens ?? 0;
              const max = swAgent.context_max || 32768;
              const pct = (tok / max) * 100;
              const pctStr = pct > 0 && pct < 1 ? pct.toFixed(1) : pct.toFixed(0);
              return `${formatNumber(tok)} / ${formatNumber(max)} tok (${pctStr}%)`;
            })()}
            color="var(--dept-data)"
          />
          {swAgent.role !== 'manager' && (
            <div className="rounded-xl border border-ink/15 p-3 bg-white/70">
              <div className="text-xs font-mono text-ink/65 mb-1">{t('swarm:perspective')}</div>
              <p lang="en" dir="auto" className="text-xs font-body text-ink/85 leading-relaxed rg-wrap">
                {roleDef(swAgent.department).lens}
              </p>
            </div>
          )}
          <div>
            <div className="text-xs font-mono text-ink/65 mb-1.5">{t('swarm:proposals')}</div>
            <div className="space-y-1.5">
              {swarm.ideaOrder.filter((id) => swarm.ideas[id]?.agent_id === swAgent.id).map((id) => (
                <div key={id} lang="en" dir="auto" className="rounded-lg border border-ink/15 p-2 text-xs font-body bg-white/60 rg-wrap">
                  {swarm.ideas[id]?.text}
                </div>
              ))}
              {!swarm.ideaOrder.some((id) => swarm.ideas[id]?.agent_id === swAgent.id) && (
                <div className="text-xs text-ink/65">{t('swarm:noProposals')}</div>
              )}
            </div>
          </div>
        </div>
      ) : a ? (
        <>
          {isCode && (
            <div className="flex border-b border-ink/15 text-xs font-heading" role="tablist">
              {([
                ['profile', t('office:inspector.profile')],
                ['live', t('office:inspector.live')],
              ] as const).map(([key, label]) => (
                <button
                  key={key}
                  type="button"
                  role="tab"
                  aria-selected={tab === key}
                  onClick={() => setTab(key)}
                  className={`flex-1 min-h-[44px] py-2 flex items-center justify-center gap-1.5 ${
                    tab === key ? 'text-ink font-semibold border-b-2 border-b-[var(--accent)]' : 'text-ink/70'
                  }`}
                >
                  {key === 'live' && <Icon d={I.terminal} size={13} />} {label}
                </button>
              ))}
            </div>
          )}

          {tab === 'live' ? (
            <div className="p-3 space-y-3 overflow-y-auto">
              {stage && (
                <div className="flex items-center justify-between text-xs font-mono">
                  <span className="text-ink/70">{t('office:inspector.contextStage')}</span>
                  <span className="px-2 py-0.5 rounded font-semibold" style={{ background: stageColor(stage.stage) }}>
                    S{stage.stage} · {(stage.frac * 100).toFixed(0)}%
                  </span>
                </div>
              )}
              {fileEdits[a.id]?.length ? (
                <div>
                  <div className="text-xs font-mono text-ink/70 mb-1">{t('office:inspector.fileEdits')}</div>
                  <div className="space-y-1">
                    {fileEdits[a.id].slice(-8).reverse().map((fe, i) => (
                      <div key={i} className="rounded-lg border border-ink/15 px-2 py-1.5">
                        <div lang="en" className="font-mono text-xs truncate" title={fe.path}>{fe.path}</div>
                        <div className="flex gap-1 mt-0.5 flex-wrap">
                          {fe.line_ranges.map(([s0, e0], j) => (
                            <span key={j} className="font-mono text-[11px] px-1 rounded" style={{ background: 'var(--accent-soft)' }}>
                              L{s0}–{e0}
                            </span>
                          ))}
                          {fe.branch && <span className="font-mono text-[11px] text-ink/65 ml-auto">{fe.branch}</span>}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              ) : null}
              <div lang="en" tabIndex={0} className="h-40 overflow-auto rounded-xl bg-ink text-xs font-mono leading-5 p-2.5" style={{ color: '#9fe8b8' }}>
                {(terminal[a.id] ?? []).map((l, i) => (
                  <div key={i} className="rg-wrap" style={{ color: l.startsWith('✓') ? '#9fe8b8' : l.startsWith('$') ? '#cfe3ff' : '#e8c46a' }}>
                    {l}
                  </div>
                ))}
                {!terminal[a.id]?.length && <div className="opacity-70">{t('office:inspector.waitingStream')}</div>}
              </div>
              {checkpoint && (
                <div className="rounded-xl border border-ink/15 p-2.5 flex flex-wrap items-center gap-2">
                  <span lang="en" className="font-mono text-xs text-ink/75 truncate flex-1">{checkpoint.branch}</span>
                  <button
                    type="button"
                    onClick={() => engine.runControl('merge_branch', checkpoint.branch)}
                    className="min-h-[44px] text-xs font-heading rounded-lg px-3 py-1 text-white"
                    style={{ background: '#15803d' }}
                  >
                    {t('office:inspector.merge')}
                  </button>
                  <button
                    type="button"
                    onClick={() => engine.runControl('discard_branch', checkpoint.branch)}
                    className="min-h-[44px] text-xs font-heading rounded-lg px-3 py-1 text-[#b91c1c] border border-[#b91c1c]/40"
                  >
                    {t('office:inspector.discard')}
                  </button>
                </div>
              )}
            </div>
          ) : (
            <div className="p-3 space-y-3 overflow-y-auto">
              <div className="flex items-center gap-2 flex-wrap">
                <span className="text-xs font-mono px-2 py-0.5 rounded-full text-white" style={{ background: STATUS_COLORS[a.status] ?? '#666' }}>
                  {a.status}
                </span>
                {stage && (
                  <span className="text-xs font-mono px-1.5 py-0.5 rounded" style={{ background: stageColor(stage.stage) }}>
                    S{stage.stage}
                  </span>
                )}
                {a.parent_id && (
                  <button
                    type="button"
                    onClick={() => useStore.setState({ selected: a.parent_id })}
                    className="text-xs font-body text-ink/75 underline decoration-dotted min-h-[36px]"
                  >
                    {t('office:inspector.reportsTo', { name: agents[a.parent_id]?.name ?? a.parent_id })}
                  </button>
                )}
                <span className="text-xs font-mono text-ink/70 ml-auto">
                  {a.done ?? 0}✓ · {a.failed ?? 0}✗ · {t('office:inspector.pendingCount', { count: a.pending ?? 0 })}
                </span>
              </div>

              {task && (
                <div>
                  <div className="text-xs font-mono text-ink/70 mb-1">{task.id} · {task.status}</div>
                  <div lang="en" dir="auto" className="text-xs font-body leading-snug mb-1.5 rg-wrap">{task.description}</div>
                  <div className="h-2 rounded-full bg-ink/10 overflow-hidden">
                    <div className="h-full rounded-full transition-all" style={{ width: `${task.progress_pct}%`, background: 'var(--accent)' }} />
                  </div>
                  <div className="text-right font-mono text-xs tabular text-ink/70 mt-0.5">{formatNumber(task.progress_pct)}%</div>
                </div>
              )}

              <Meter label={t('office:inspector.energy')} value={energy} max={100} sub={`${formatNumber(energy)}% · ${tired}`} color="var(--accent)" />
              <Meter
                label={t('office:inspector.context')}
                value={a.context_tokens}
                max={a.context_max || 32768}
                sub={(() => {
                  const max = a.context_max || 32768;
                  const pct = (a.context_tokens / max) * 100;
                  const pctStr = pct > 0 && pct < 1 ? pct.toFixed(1) : pct.toFixed(0);
                  return `${formatNumber(a.context_tokens)} / ${formatNumber(max)} tok (${pctStr}%)`;
                })()}
                color="var(--dept-data)"
              />

              {a.role !== 'worker' && (
                <div>
                  <div className="text-xs font-mono text-ink/70 mb-1">{t('office:inspector.team')}</div>
                  <div className="space-y-1">
                    {Object.values(agents).filter((w) => w.parent_id === a.id).map((w) => (
                      <button
                        key={w.id}
                        type="button"
                        onClick={() => useStore.setState({ selected: w.id })}
                        className="w-full min-h-[36px] flex items-center gap-2 text-xs font-body hover:bg-ink/5 rounded px-2 py-1"
                      >
                        <span className="w-2 h-2 rounded-full" style={{ background: STATUS_COLORS[w.status] ?? '#666' }} />
                        <span>{w.name}</span>
                        <span className="ml-auto font-mono text-[11px] text-ink/65">{w.status}</span>
                      </button>
                    ))}
                  </div>
                </div>
              )}

              {a.role === 'manager' && (
                <div className="text-xs font-body text-ink/75">
                  {t('office:inspector.replans')} <span className="font-mono">{formatNumber(useStore.getState().replanCount)}</span> ·{' '}
                  {t('office:inspector.llmCalls')} <span className="font-mono">{formatNumber(useStore.getState().metrics.llm_calls)}</span>
                </div>
              )}

              {reports.filter((tk) => tk.status === 'done').length > 0 && (
                <div>
                  <div className="text-xs font-mono text-ink/70 mb-1">{t('office:inspector.outputs')}</div>
                  {reports.filter((tk) => tk.status === 'done').map((tk) => (
                    <div key={tk.id} lang="en" dir="auto" className="text-xs font-body text-ink/80 truncate">
                      · {tk.id}: {tk.description}
                    </div>
                  ))}
                </div>
              )}

              <div className="flex gap-2 pt-1">
                <button
                  type="button"
                  onClick={() => {
                    const rt = director.rt(a.id);
                    if (rt) cameraCtl.flyTo([rt.x + 7, 6, rt.z + 7], [rt.x, 1, rt.z]);
                  }}
                  className="flex-1 min-h-[44px] rounded-xl border border-ink/20 py-2 text-xs font-heading flex items-center justify-center gap-1 hover:border-ink/40"
                >
                  <Icon d={I.camera} size={14} /> {t('office:inspector.visit')}
                </button>
                <button
                  type="button"
                  onClick={() => useStore.setState({ followId: followId === a.id ? null : a.id })}
                  className="flex-1 min-h-[44px] rounded-xl py-2 text-xs font-heading text-white flex items-center justify-center gap-1"
                  style={{ background: followId === a.id ? '#2B2B2E' : 'var(--accent)' }}
                >
                  {followId === a.id ? t('office:inspector.unfollow') : t('office:inspector.follow')}
                </button>
              </div>
            </div>
          )}
        </>
      ) : null}
    </motion.div>
  );
}

function Meter({ label, value, max, sub, color }: { label: string; value: number; max: number; sub: string; color: string }) {
  return (
    <div>
      <div className="flex justify-between text-xs font-mono text-ink/75 mb-1">
        <span>{label}</span>
        <span className="tabular">{formatNumber(value)} / {formatNumber(max)}</span>
      </div>
      <div className="h-2 rounded-full bg-ink/10 overflow-hidden">
        <div className="h-full rounded-full transition-all" style={{ width: `${Math.min(100, (value / Math.max(1, max)) * 100)}%`, background: color }} />
      </div>
      <div className="text-xs font-mono text-ink/65 mt-0.5">{sub}</div>
    </div>
  );
}
