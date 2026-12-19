import { motion, AnimatePresence } from 'framer-motion';
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useStore } from '@/state/store';
import { Icon, I } from './Icons';
import { fmtEffort } from '@/state/events';
import { deptColorRT } from '@/state/departments';

const deptCss = (id: string) => `#${deptColorRT(id).getHexString()}`;

export function TriageBanner() {
  const { t } = useTranslation('office');
  const triage = useStore((s) => s.triage);
  const [expanded, setExpanded] = useState(true);

  useEffect(() => {
    if (triage) { setExpanded(true); const timer = setTimeout(() => setExpanded(false), 10000); return () => clearTimeout(timer); }
  }, [triage]);

  return (
    <AnimatePresence>
      {triage && (
        <motion.button
          type="button"
          initial={{ y: -14, opacity: 0 }} animate={{ y: 0, opacity: 1 }} exit={{ y: -14, opacity: 0 }}
          className="hidden md:flex absolute top-16 left-1/2 -translate-x-1/2 z-10 rounded-xl border border-ink/15 bg-paper/95 backdrop-blur px-4 py-2.5 shadow-lg items-center gap-3 flex-wrap max-w-[90%] text-left"
          onClick={() => setExpanded(!expanded)}
        >
          <span className="text-xs font-mono px-2 py-0.5 rounded-full text-white whitespace-nowrap"
            style={{ background: 'var(--accent)' }}>{t('triage.badge')}</span>
          <span className="font-heading text-sm font-semibold capitalize whitespace-nowrap">
            {triage.task_class.replace(/_/g, ' ')} · {triage.intensity}
          </span>
          {expanded && (
            <>
              <span className="text-xs font-mono text-ink/75 tabular whitespace-nowrap">
                ~{fmtEffort(triage.est_effort_s)} ·{' '}
                {triage.est_workers === 0 ? t('triage.solo') : t('triage.workers', { count: triage.est_workers })}
              </span>
              <span className="flex items-center gap-1.5 text-xs font-body text-ink/80 whitespace-nowrap">
                {triage.break_policy.pace === 'sprint' && <><Icon d={I.flow} size={12} /> {t('triage.sprint')}</>}
                {triage.break_policy.pace === 'normal' && <><Icon d={I.coffee} size={12} /> {t('triage.normal')}</>}
                {triage.break_policy.pace === 'workday' && <><Icon d={I.coffee} size={12} /> {triage.break_policy.meals ? t('triage.workdayMeals') : t('triage.workday')}</>}
              </span>
              <span lang="en" dir="auto" className="text-xs font-body text-ink/70 truncate max-w-[220px]" title={triage.rationale}>
                “{triage.rationale}”
              </span>
              <span className="flex gap-1 flex-wrap">
                {triage.departments.map((d) => (
                  <span key={d.id} className="text-xs font-heading px-1.5 py-0.5 rounded"
                    style={{ background: deptCss(d.id), color: '#fff' }}>{d.name}</span>
                ))}
              </span>
            </>
          )}
        </motion.button>
      )}
    </AnimatePresence>
  );
}
