import { useState, useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import { AnimatePresence, motion } from 'framer-motion';
import { useStore } from '@/state/store';
import { DagView } from './DagView';
import { Icon, I } from './Icons';
import { STATUS_COLORS, deptStyle } from './deptUtils';
import { cameraCtl } from '@/three/cameraCtl';
import { director } from '@/sim/director';
import { formatNumber } from '@/i18n/format';

type Tab = 'org' | 'dag' | 'board';

export function LeftPanel() {
  const { t } = useTranslation('office');
  const [tab, setTab] = useState<Tab>('dag');
  const [collapsed, setCollapsed] = useState(false);

  return (
    <aside
      aria-label={t('tabs.org')}
      className={`hidden md:flex shrink-0 border-r border-ink/10 bg-[#FAF7F2]/95 backdrop-blur-md flex-col relative z-10 transition-all duration-300 shadow-sm ${
        collapsed ? 'w-14' : 'w-72 lg:w-80'
      }`}
    >
      <div className="flex items-center border-b border-ink/10 bg-white/70 px-2 py-1.5 justify-between gap-1">
        {!collapsed && (
          <div className="flex gap-1 flex-1 min-w-0" role="tablist">
            {([
              ['dag', t('tabs.dag'), I.chart],
              ['org', t('tabs.org'), I.users],
              ['board', t('tabs.board'), I.pin],
            ] as [Tab, string, string][]).map(([key, label, icon]) => (
              <button
                key={key}
                type="button"
                role="tab"
                aria-selected={tab === key}
                onClick={() => setTab(key)}
                className={`flex-1 min-w-0 min-h-[40px] py-1.5 px-1.5 text-[11px] font-heading font-medium rounded-lg flex items-center justify-center gap-1 transition-all ${
                  tab === key
                    ? 'bg-white text-ink shadow-xs border border-ink/15'
                    : 'text-ink/70 hover:text-ink hover:bg-white/50'
                }`}
              >
                <Icon d={icon} size={13} />
                <span className="truncate">{label}</span>
              </button>
            ))}
          </div>
        )}
        <button
          type="button"
          onClick={() => setCollapsed(!collapsed)}
          title={collapsed ? t('tabs.expand') : t('tabs.collapse')}
          aria-label={collapsed ? t('tabs.expand') : t('tabs.collapse')}
          className="min-h-[40px] min-w-[36px] flex items-center justify-center rounded-lg text-ink/70 hover:text-ink hover:bg-white/80 transition-colors shrink-0"
        >
          <Icon d={collapsed ? I.chevronRight : I.chevronLeft} size={14} />
        </button>
      </div>

      {!collapsed && (
        <div className="flex-1 overflow-auto p-1">
          {tab === 'org' && <OrgChart />}
          {tab === 'dag' && <DagView />}
          {tab === 'board' && <Blackboard />}
        </div>
      )}

      {collapsed && (
        <div className="flex flex-col items-center gap-2 py-3">
          {([
            ['dag', t('tabs.dag'), I.chart],
            ['org', t('tabs.org'), I.users],
            ['board', t('tabs.board'), I.pin],
          ] as [Tab, string, string][]).map(([key, label, icon]) => (
            <button
              key={key}
              type="button"
              onClick={() => {
                setCollapsed(false);
                setTab(key);
              }}
              className={`min-h-[44px] min-w-[44px] flex items-center justify-center rounded-lg ${
                tab === key ? 'bg-white shadow-xs text-ink border border-ink/15' : 'text-ink/70'
              }`}
              title={label}
              aria-label={label}
            >
              <Icon d={icon} size={16} />
            </button>
          ))}
        </div>
      )}
    </aside>
  );
}

export function StatusDot({ status }: { status: string }) {
  const color = STATUS_COLORS[status] ?? '#737373';
  const isWorking = status === 'WORKING' || status === 'RUNNING';
  const isDone = status === 'COMPLETE' || status === 'DONE';
  const isFailed = status === 'FAILED';
  return (
    <span aria-hidden="true" className="relative flex items-center justify-center w-4 h-4 shrink-0">
      {isWorking && (
        <span
          className="absolute inline-flex h-full w-full rounded-full opacity-60 animate-ping"
          style={{ background: color }}
        />
      )}
      {isDone ? (
        <Icon d={I.checkCircle} size={14} className="text-[#1a5c40]" />
      ) : isFailed ? (
        <Icon d={I.octagonX} size={14} className="text-[#991b1b]" />
      ) : (
        <span className="relative inline-block w-2.5 h-2.5 rounded-full" style={{ background: color }} />
      )}
    </span>
  );
}

export function OrgChart() {
  const { t } = useTranslation('office');
  const agents = useStore((s) => s.agents);
  const order = useStore((s) => s.order);
  const selected = useStore((s) => s.selected);

  const mgr = order.map((id) => agents[id]).find((a) => a?.role === 'manager');
  if (!mgr) {
    return (
      <div className="p-6 text-center text-sm font-body text-ink/70">
        {t('org.empty')}
      </div>
    );
  }

  const leads = order.map((id) => agents[id]).filter((a) => a?.role === 'lead');

  return (
    <div className="p-2 space-y-2">
      <AgentRow a={mgr} selected={selected} />
      <div className="space-y-1.5 pt-1">
        {leads.map((l) => {
          const team = order.map((id) => agents[id]).filter((a) => a?.parent_id === l.id);
          return (
            <div key={l.id} className="rounded-xl border border-ink/10 bg-white/60 p-1.5 shadow-2xs">
              <AgentRow a={l} selected={selected} />
              {team.length > 0 && (
                <div className="ml-4 mt-1 border-l-2 border-ink/15 pl-1.5 space-y-1">
                  {team.map((w) => (
                    <AgentRow key={w.id} a={w} selected={selected} />
                  ))}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}

function AgentRow({ a, selected }: { a: any; selected: string | null }) {
  const { t } = useTranslation('office');
  const tasks = useStore((s) => s.tasks);
  const agents = useStore((s) => s.agents);
  const order = useStore((s) => s.order);

  const progressPct = useMemo(() => {
    if (!a) return 0;
    if (a.role === 'manager') {
      const allTasks = Object.values(tasks);
      if (!allTasks.length) return 0;
      const totalPct = allTasks.reduce(
        (acc, tk) => acc + (tk.progress_pct ?? (tk.status === 'done' ? 100 : 0)),
        0,
      );
      return Math.round(totalPct / allTasks.length);
    }
    if (a.role === 'lead') {
      const team = order.map((id) => agents[id]).filter((w) => w?.parent_id === a.id);
      if (team.length) {
        const teamPct = team.reduce((acc, w) => {
          const wt = w?.current_task_id ? tasks[w.current_task_id] : null;
          return acc + (wt?.progress_pct ?? (w?.status === 'DONE' || (w?.done ?? 0) > 0 ? 100 : 0));
        }, 0);
        return Math.round(teamPct / team.length);
      }
      const ownTask = a.current_task_id ? tasks[a.current_task_id] : null;
      return ownTask?.progress_pct ?? (a.status === 'DONE' || (a.done ?? 0) > 0 ? 100 : 0);
    }
    const task = a.current_task_id ? tasks[a.current_task_id] : null;
    return task?.progress_pct ?? (a.status === 'DONE' || (a.done ?? 0) > 0 ? 100 : 0);
  }, [a, tasks, agents, order]);

  const jump = () => {
    useStore.setState({ selected: a.id, inspectorOpen: true, drawerOpen: false });
    const rt = director.rt(a.id);
    if (rt) cameraCtl.flyTo([rt.x + 8, 7, rt.z + 8], [rt.x, 1, rt.z]);
  };

  const roleLabel =
    a.id === 'L_critic'
      ? t('org.critic')
      : a.role === 'manager'
      ? t('org.manager')
      : a.role === 'lead'
      ? t('org.lead')
      : a.department || t('org.worker');

  return (
    <button
      type="button"
      onClick={jump}
      className={`w-full min-h-[44px] flex items-center gap-2 rounded-lg px-2 py-2 text-left transition-all hover:bg-white/90 ${
        selected === a.id ? 'bg-white shadow-xs ring-1 ring-ink/30' : 'bg-transparent'
      }`}
    >
      <span
        aria-hidden="true"
        className="w-1.5 self-stretch rounded-full shrink-0"
        style={{ background: a.department ? deptStyle(a.department) : 'var(--accent)' }}
      />
      <StatusDot status={a.status} />
      <div className="flex-1 min-w-0">
        <div className="flex items-center justify-between gap-1">
          <span className="text-xs font-heading font-medium truncate text-ink">{a.name}</span>
          <span
            className="text-[11px] font-mono px-1.5 py-0.5 rounded shrink-0"
            style={{
              background: a.role === 'manager' ? '#2B2B2E' : 'rgba(43,43,46,0.1)',
              color: a.role === 'manager' ? '#FAF7F2' : '#2B2B2E',
            }}
          >
            {roleLabel}
          </span>
        </div>
        <div className="h-1.5 rounded-full bg-ink/10 mt-1 overflow-hidden">
          <div
            className="h-full rounded-full transition-all duration-300"
            style={{
              width: `${progressPct}%`,
              background: progressPct >= 100 ? '#15803d' : 'var(--accent)',
            }}
          />
        </div>
      </div>
      <span
        className={`font-mono text-xs tabular shrink-0 ${
          progressPct >= 100 ? 'text-[#15803d] font-bold' : 'text-ink/75'
        }`}
      >
        {formatNumber(progressPct)}%
      </span>
    </button>
  );
}

export function Blackboard() {
  const { t } = useTranslation('office');
  const notes = useStore((s) => s.notes);
  const agents = useStore((s) => s.agents);
  const pulse = useStore((s) => s.notePulse);

  return (
    <div className="p-2 space-y-2">
      {!notes.length && (
        <div className="text-sm font-body text-ink/70 p-4 text-center">
          {t('board.empty')}
        </div>
      )}
      <AnimatePresence>
        {notes.map((n) => (
          <motion.div
            key={n.id}
            initial={{ opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            className="rounded-xl border border-ink/15 bg-white/95 p-3 shadow-xs"
          >
            <div className="flex flex-wrap items-center justify-between gap-1 mb-1.5">
              <span
                className="text-xs font-mono px-1.5 py-0.5 rounded font-semibold"
                style={{ background: 'var(--accent-soft)', color: '#2B2B2E' }}
              >
                {n.topic}
              </span>
              <span className="text-xs font-mono text-ink/65">
                {agents[n.author_agent_id]?.name ?? n.author_agent_id} | {n.ts}
              </span>
            </div>
            <p lang="en" dir="auto" className="text-xs font-body text-ink/85 leading-relaxed rg-wrap">
              {n.note}
            </p>
            {pulse && (
              <motion.div
                className="mt-1.5 h-0.5 rounded"
                style={{ background: 'var(--accent)' }}
                initial={{ scaleX: 0 }}
                animate={{ scaleX: 1 }}
                transition={{ duration: 0.5 }}
              />
            )}
          </motion.div>
        ))}
      </AnimatePresence>
    </div>
  );
}
