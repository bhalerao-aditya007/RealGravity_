import { motion, AnimatePresence } from 'framer-motion';
import { useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useStore } from '@/state/store';
import { Icon, I } from '@/ui/Icons';
import { roleDef, roleCss } from './roles';
import { swarmDirector } from './directorRef';
import { formatNumber } from '@/i18n/format';

export const SWARM_PHASES = ['frame', 'premortem', 'diverge', 'cluster', 'critique', 'vote', 'synthesize', 'build'] as const;

export function SwarmPanel() {
  const { t } = useTranslation(['swarm', 'common']);
  const sw = useStore((st) => st.swarm);
  const open = useStore((st) => st.drawerOpen);
  const gate = useStore((st) => st.gate);
  const [highlightIdea, setHighlightIdea] = useState<string | null>(null);

  const ideas = useMemo(() => sw.ideaOrder.map((id) => sw.ideas[id]).filter(Boolean), [sw.ideaOrder, sw.ideas]);
  const leaderboard = useMemo(() => {
    const sc = sw.tally?.scores ?? [];
    return [...sc].sort((a, b) => b.score - a.score || b.votes - a.votes).slice(0, 8);
  }, [sw.tally]);
  const transcript = useMemo(() => {
    const items: { agent: string; roleId: string; kind: 'proposal' | 'critique'; text: string; ideaId: string }[] = [];
    ideas.forEach((i) => items.push({ agent: i.agent_id, roleId: sw.agents[i.agent_id]?.department ?? '', kind: 'proposal', text: i.text, ideaId: i.id }));
    sw.critiques.forEach((c) => items.push({ agent: c.agent_id, roleId: sw.agents[c.agent_id]?.department ?? '', kind: 'critique', text: `${c.stance === 'support' ? '▲' : '▼'} ${c.text}`, ideaId: c.idea_id }));
    return items.slice(-120).reverse();
  }, [ideas, sw.critiques, sw.agents]);
  const agreement = sw.tally?.agreement ?? 0;
  const phaseIdx = SWARM_PHASES.indexOf(sw.phase as any);

  return (
    <AnimatePresence>
      {open && (
        <motion.aside
          aria-label={t('swarm:title')}
          initial={{ x: 340 }}
          animate={{ x: 0 }}
          exit={{ x: 340 }}
          transition={{ type: 'spring', damping: 26, stiffness: 240 }}
          className="fixed md:absolute top-0 right-0 bottom-0 w-full sm:w-80 bg-paper/98 backdrop-blur border-l border-ink/15 z-30 flex flex-col shadow-2xl"
        >
          <div className="flex items-center justify-between px-4 py-3 border-b border-ink/15">
            <h3 className="font-heading font-semibold text-base flex items-center gap-2">
              <Icon d={I.users} size={16} /> {t('swarm:title')}
            </h3>
            <button
              type="button"
              onClick={() => useStore.setState({ drawerOpen: false })}
              aria-label={t('common:actions.close')}
              className="min-h-[44px] min-w-[44px] flex items-center justify-center rounded-lg text-ink/70 hover:bg-ink/5"
            >
              <Icon d={I.x} size={18} />
            </button>
          </div>

          <div className="px-4 py-3 border-b border-ink/15">
            <div className="flex flex-wrap gap-1.5" role="list" aria-label={t('swarm:title')}>
              {SWARM_PHASES.map((p, i) => {
                const done = i < phaseIdx || sw.phase === 'done';
                const current = i === phaseIdx && sw.phase !== 'done';
                return (
                  <span
                    key={p}
                    role="listitem"
                    className={`text-xs px-2 py-1 rounded-full border font-medium ${
                      done
                        ? 'bg-emerald-700 text-white border-emerald-700'
                        : current
                        ? 'text-white border-transparent'
                        : 'bg-white text-ink/75 border-ink/20'
                    }`}
                    style={current ? { background: 'var(--accent)' } : undefined}
                  >
                    {t(`swarm:phases.${p}`)}
                  </span>
                );
              })}
            </div>
            <div className="text-xs font-mono text-ink/70 mt-2">
              {sw.phase === 'done'
                ? t('swarm:roundComplete', { round: formatNumber(sw.round) })
                : t('swarm:round', { round: formatNumber(sw.round) })}
            </div>
          </div>

          <div className="flex-1 overflow-y-auto px-4 py-3 space-y-4">
            <div className="grid grid-cols-3 gap-2">
              <Stat label={t('swarm:stats.ideas')} value={ideas.length} />
              <Stat label={t('swarm:stats.critiques')} value={sw.critiques.length} />
              <Stat label={t('swarm:stats.votes')} value={sw.votes.length} />
              <Stat label={t('swarm:stats.llmActive')} value={gate.in_flight} />
              <Stat label={t('swarm:stats.queue')} value={gate.queue_depth} />
              <Stat label={t('swarm:stats.agents')} value={Object.keys(sw.agents).length} />
            </div>

            {sw.tally && (
              <div>
                <div className="flex justify-between text-xs font-mono text-ink/75 mb-1">
                  <span>{t('swarm:agreement')}</span>
                  <span>{formatNumber(agreement)}%</span>
                </div>
                <div className="h-2.5 rounded-full bg-ink/10 overflow-hidden">
                  <div
                    className="h-full rounded-full transition-all"
                    style={{ width: `${agreement}%`, background: agreement < 50 ? '#b45309' : 'var(--accent)' }}
                  />
                </div>
                <div className="text-xs font-body text-ink/70 mt-1">{t('swarm:agreementHelp')}</div>
                {agreement < 50 && (
                  <span className="inline-block mt-1 text-xs font-mono px-2 py-0.5 rounded bg-amber-100 text-amber-900 font-semibold">
                    {t('swarm:dissent')}
                  </span>
                )}
              </div>
            )}

            {leaderboard.length > 0 && (
              <div>
                <div className="text-xs font-mono text-ink/75 mb-1.5">{t('swarm:leaderboard')}</div>
                <div className="space-y-1.5">
                  {leaderboard.map((sc, i) => {
                    const idea = sw.ideas[sc.idea_id];
                    const maxV = Math.max(1, ...leaderboard.map((x) => x.votes));
                    return (
                      <button
                        key={sc.idea_id}
                        type="button"
                        onClick={() => {
                          setHighlightIdea(sc.idea_id);
                          if (idea && swarmDirector.rt(idea.agent_id)) {
                            useStore.setState({ selected: idea.agent_id, inspectorOpen: true, drawerOpen: false } as any);
                          }
                        }}
                        className={`w-full min-h-[44px] text-left rounded-lg border px-2.5 py-2 ${
                          highlightIdea === sc.idea_id ? 'border-ink/50 bg-white' : 'border-ink/15 bg-white/60'
                        } hover:border-ink/40`}
                      >
                        <div className="flex items-center gap-1.5">
                          <span className="font-mono text-xs text-ink/65">#{i + 1}</span>
                          <span lang="en" dir="auto" className="text-xs font-body truncate flex-1">{idea?.text.slice(0, 42) ?? sc.idea_id}</span>
                          <span className="font-mono text-xs tabular">{sc.score.toFixed(1)}·{sc.votes}✓</span>
                        </div>
                        <div className="h-1.5 rounded bg-ink/10 mt-1 overflow-hidden">
                          <div className="h-full rounded" style={{ width: `${(sc.votes / maxV) * 100}%`, background: 'var(--accent)' }} />
                        </div>
                      </button>
                    );
                  })}
                </div>
              </div>
            )}

            <div>
              <div className="text-xs font-mono text-ink/75 mb-1.5">{t('swarm:transcript')}</div>
              <div className="space-y-1 max-h-64 overflow-y-auto pr-1">
                {transcript.map((item, i) => (
                  <button
                    key={i}
                    type="button"
                    onClick={() => {
                      if (swarmDirector.rt(item.agent)) {
                        useStore.setState({ selected: item.agent, inspectorOpen: true, drawerOpen: false } as any);
                      }
                    }}
                    className="w-full text-left rounded-lg px-2 py-2 hover:bg-ink/5 min-h-[44px]"
                  >
                    <div className="flex items-center gap-1.5">
                      <span aria-hidden="true" className="w-2 h-2 rounded-full shrink-0" style={{ background: roleCss(item.roleId) }} />
                      <span className="text-xs font-heading">{sw.agents[item.agent]?.name ?? item.agent}</span>
                      <span className="text-[11px] font-mono text-ink/65">{item.kind}</span>
                    </div>
                    <div lang="en" dir="auto" className="text-xs font-body text-ink/80 leading-snug mt-0.5 rg-wrap">
                      {item.text.slice(0, 120)}
                    </div>
                  </button>
                ))}
                {!transcript.length && (
                  <div className="text-xs font-body text-ink/70 p-2">{t('swarm:waitingProposals')}</div>
                )}
              </div>
            </div>

            <AnimatePresence>
              {sw.synthesis && (
                <motion.div
                  initial={{ opacity: 0, y: 10 }}
                  animate={{ opacity: 1, y: 0 }}
                  className="rounded-xl border p-3 bg-white"
                  style={{ borderColor: 'var(--accent)' }}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2 mb-1.5">
                    <span className="font-heading font-semibold text-sm">{t('swarm:finalAnswer')}</span>
                    <div className="flex gap-1.5">
                      <button
                        type="button"
                        onClick={() => navigator.clipboard?.writeText(sw.synthesis!.text)}
                        className="min-h-[36px] text-xs font-heading rounded-lg px-2.5 py-1 border border-ink/20"
                      >
                        {t('common:actions.copy')}
                      </button>
                      <button
                        type="button"
                        onClick={() => useStore.setState({ reportOpen: true } as any)}
                        className="min-h-[36px] text-xs font-heading rounded-lg px-2.5 py-1 text-white"
                        style={{ background: 'var(--accent)' }}
                      >
                        PDF
                      </button>
                    </div>
                  </div>
                  <div className="flex gap-1 flex-wrap mb-2">
                    {sw.synthesis.source_idea_ids.map((iid) => (
                      <span key={iid} className="text-[11px] font-mono px-1.5 py-0.5 rounded" style={{ background: 'var(--accent-soft)' }}>
                        {iid}
                      </span>
                    ))}
                  </div>
                  <p lang="en" dir="auto" className="text-xs font-body leading-relaxed text-ink/85 whitespace-pre-line line-clamp-[12] rg-wrap">
                    {sw.synthesis.text}
                  </p>
                </motion.div>
              )}
            </AnimatePresence>
          </div>
        </motion.aside>
      )}
    </AnimatePresence>
  );
}

/** Left roster: collapsible, grouped by role. */
export function SwarmRoster() {
  const { t } = useTranslation('swarm');
  const sw = useStore((s) => s.swarm);
  const [open, setOpen] = useState(true);
  const groups = useMemo(() => {
    const g = new Map<string, string[]>();
    for (const a of Object.values(sw.agents)) {
      const k = a.department ?? 'other';
      g.set(k, [...(g.get(k) ?? []), a.id]);
    }
    return [...g.entries()];
  }, [sw.agents]);
  return (
    <aside className="hidden md:flex w-56 shrink-0 border-r border-ink/10 bg-paper blueprint-grid flex-col relative z-10">
      <button
        type="button"
        onClick={() => setOpen(!open)}
        className="min-h-[44px] flex items-center gap-1.5 px-3 py-2.5 text-xs font-heading border-b border-ink/10"
      >
        <Icon d={I.chevron} size={14} className={open ? '' : '-rotate-90'} />
        <span>{t('roster')}</span>
        <span className="font-mono text-xs text-ink/65 ml-auto">{formatNumber(Object.keys(sw.agents).length)}</span>
      </button>
      {open && (
        <div className="flex-1 overflow-auto p-2 space-y-2">
          {groups.map(([role, ids]) => (
            <div key={role}>
              <div className="flex items-center gap-1.5 px-1 mb-0.5">
                <span aria-hidden="true" className="w-2 h-2 rounded-full" style={{ background: roleCss(role) }} />
                <span className="text-xs font-mono text-ink/70">
                  {role === 'moderator' ? t('moderator') : roleDef(role).label}
                </span>
              </div>
              {ids.map((id) => {
                const a = sw.agents[id];
                const rt = swarmDirector.rt(id);
                return (
                  <button
                    key={id}
                    type="button"
                    onClick={() => useStore.setState({ selected: id, inspectorOpen: true, drawerOpen: false } as any)}
                    className="w-full min-h-[36px] flex items-center gap-1.5 rounded px-2 py-1 text-left hover:bg-ink/5"
                  >
                    <span aria-hidden="true" className="w-2 h-2 rounded-full" style={{ background: rt?.think ? '#7c5cd6' : '#737373' }} />
                    <span className="text-xs font-body truncate">{a.name}</span>
                  </button>
                );
              })}
            </div>
          ))}
          {!groups.length && <div className="text-xs font-body text-ink/70 p-2">{t('hallEmpty')}</div>}
        </div>
      )}
    </aside>
  );
}

const Stat = ({ label, value }: { label: string; value: number }) => (
  <div className="rounded-xl border border-ink/15 bg-white/70 p-2">
    <div className="text-[11px] font-mono text-ink/70">{label}</div>
    <div className="font-mono text-base tabular">{formatNumber(value)}</div>
  </div>
);
