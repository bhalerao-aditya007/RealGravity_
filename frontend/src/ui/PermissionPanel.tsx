import { useState, useEffect, useRef } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { useTranslation } from 'react-i18next';
import { useStore } from '@/state/store';
import { engine } from '@/state/engine';
import { Icon, I } from './Icons';
import { PermissionRequest } from '@/api/types';

function riskVisual(level?: string) {
  switch ((level ?? '').toLowerCase()) {
    case 'critical':
      return {
        border: 'border-red-800 border-4 rg-critical-pulse',
        headerBg: 'bg-red-800 text-white',
        badgeBg: 'bg-white text-red-900',
        icon: I.stopHand,
        labelKey: 'alerts:risk.critical',
      };
    case 'high':
      return {
        border: 'border-red-600 border-2',
        headerBg: 'bg-red-700 text-white',
        badgeBg: 'bg-white text-red-800',
        icon: I.octagonX,
        labelKey: 'alerts:risk.high',
      };
    case 'medium':
      return {
        border: 'border-amber-600 border-2 border-dashed',
        headerBg: 'bg-amber-100 text-amber-950',
        badgeBg: 'bg-amber-700 text-white',
        icon: I.warn,
        labelKey: 'alerts:risk.medium',
      };
    default:
      return {
        border: 'border-blue-600 border',
        headerBg: 'bg-blue-50 text-blue-950',
        badgeBg: 'bg-blue-700 text-white',
        icon: I.info,
        labelKey: 'alerts:risk.low',
      };
  }
}

export function PermissionPanel() {
  const { t } = useTranslation(['alerts', 'common']);
  const pending = useStore((s) => s.pendingPermissions);
  const [confirmingId, setConfirmingId] = useState<string | null>(null);
  const rejectBtnRef = useRef<HTMLButtonElement>(null);

  const active = pending[0] as PermissionRequest | undefined;

  const handleDecision = (requestId: string, decision: 'once' | 'always' | 'reject') => {
    setConfirmingId(null);
    engine.respondPermission(requestId, decision);
    useStore.setState({
      pendingPermissions: useStore.getState().pendingPermissions.filter((x) => x.request_id !== requestId),
    });
  };

  useEffect(() => {
    if (!active) return;
    const prev = document.activeElement as HTMLElement | null;
    const risk = (active.risk_level ?? '').toLowerCase();
    if (risk === 'danger' || risk === 'high' || risk === 'critical') {
      rejectBtnRef.current?.focus();
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        e.stopPropagation();
        handleDecision(active.request_id, 'reject');
      }
    };
    window.addEventListener('keydown', onKey, true);
    return () => {
      window.removeEventListener('keydown', onKey, true);
      prev?.focus?.();
    };
  }, [active?.request_id]);

  if (!active) return null;

  const risk = (active.risk_level ?? 'low').toLowerCase();
  const isCritical = risk === 'critical';
  const isRisky = risk === 'high' || isCritical;
  const vis = riskVisual(risk);

  const onApproveClick = (decision: 'once' | 'always') => {
    if (decision === 'always' && isCritical) return;
    if (isRisky && confirmingId !== `${active.request_id}:${decision}`) {
      setConfirmingId(`${active.request_id}:${decision}`);
      return;
    }
    handleDecision(active.request_id, decision);
  };

  return (
    <AnimatePresence>
      <div className="fixed inset-x-0 bottom-0 md:inset-0 z-[60] flex items-end md:items-center justify-center bg-black/55 backdrop-blur-xs p-0 md:p-4 pointer-events-auto">
        <motion.div
          key={active.request_id}
          role="alertdialog"
          aria-modal="true"
          aria-labelledby={`perm-title-${active.request_id}`}
          aria-describedby={`perm-desc-${active.request_id}`}
          initial={{ y: 40, opacity: 0 }}
          animate={{ y: 0, opacity: 1 }}
          exit={{ y: 40, opacity: 0 }}
          className={`w-full md:max-w-lg max-h-[90dvh] flex flex-col rounded-t-2xl md:rounded-2xl bg-white shadow-2xl overflow-hidden rg-safe-bottom ${vis.border}`}
        >
          <div className={`px-4 py-3 flex items-center gap-3 select-none ${vis.headerBg}`}>
            <Icon d={vis.icon} size={32} className="shrink-0" />
            <div className="min-w-0 flex-1">
              <h2 id={`perm-title-${active.request_id}`} className="font-heading text-base font-bold leading-tight">
                {t('alerts:permission.title')}
              </h2>
              <p className="text-xs opacity-90">
                {t('alerts:permission.waiting', { agent: active.agent_name ?? active.agent_id })}
              </p>
            </div>
            <span className={`px-2 py-1 rounded-md text-xs font-bold shrink-0 ${vis.badgeBg}`}>
              {t(vis.labelKey)}
            </span>
          </div>

          <div id={`perm-desc-${active.request_id}`} className="px-4 py-3 overflow-y-auto space-y-3 text-sm text-ink">
            <div className="text-xs font-mono text-ink/75 flex flex-wrap items-center gap-2">
              <span>{active.action}</span>
              {active.effect && <span>· {active.effect}</span>}
              {pending.length > 1 && (
                <span className="ml-auto font-semibold">
                  {t('alerts:center.moreCount', { count: pending.length - 1 })}
                </span>
              )}
            </div>

            {active.action_summary && (
              <div lang="en" dir="auto" className="text-sm font-semibold text-ink rg-wrap">
                {active.action_summary}
              </div>
            )}

            {active.command ? (
              <div>
                <div className="text-xs text-ink/70 font-mono mb-1">{t('alerts:permission.commandLabel')}</div>
                <pre lang="en" tabIndex={0} className="text-xs font-mono bg-ink/5 border border-ink/15 rounded-xl p-3 overflow-auto whitespace-pre-wrap text-ink font-semibold rg-wrap">
                  {active.command}
                </pre>
              </div>
            ) : (
              <div>
                <div className="text-xs text-ink/70 font-mono mb-1">{t('alerts:permission.resourceLabel')}</div>
                <pre lang="en" tabIndex={0} className="text-xs font-mono bg-ink/5 rounded-xl p-3 max-h-36 overflow-auto whitespace-pre-wrap text-ink font-semibold rg-wrap">
                  {active.resource}
                </pre>
              </div>
            )}

            {active.agent_reason && (
              <div className="text-sm text-ink/85 italic border-l-2 border-ink/30 pl-3">
                <span className="text-xs text-ink/65 not-italic font-mono block mb-0.5">
                  {t('alerts:permission.agentSays')} ({t('common:originalLanguage')})
                </span>
                <span lang="en" dir="auto" className="rg-wrap">“{active.agent_reason}”</span>
              </div>
            )}

            {active.risk_factors && active.risk_factors.length > 0 && (
              <details className="rounded-xl border border-ink/15 bg-paper px-3 py-2">
                <summary className="min-h-[36px] flex items-center justify-between text-xs font-heading font-semibold cursor-pointer">
                  <span>{t('alerts:permission.riskFactors')} ({active.risk_factors.length})</span>
                  <span className="text-xs font-normal text-ink/65">{t('alerts:permission.heuristic')}</span>
                </summary>
                <ul lang="en" dir="auto" className="text-xs text-ink/85 pl-4 list-disc space-y-1 mt-1 pb-1 rg-wrap">
                  {active.risk_factors.map((rf, i) => <li key={i}>{rf}</li>)}
                </ul>
              </details>
            )}

            {active.preview && (
              <pre lang="en" tabIndex={0} className="text-xs font-mono rounded-xl p-3 max-h-36 overflow-auto" style={{ background: '#0f1a0f', color: '#9fe8b8' }}>
                {active.preview}
              </pre>
            )}

            {isRisky && confirmingId && (
              <div role="status" className="rounded-xl bg-red-50 border border-red-300 px-3 py-2 text-xs font-semibold text-red-900">
                {t('alerts:permission.holdToApprove')}
              </div>
            )}
          </div>

          <div
            className="flex flex-wrap sm:flex-nowrap gap-2 p-3 border-t border-ink/15 bg-paper"
            onPointerDown={(e) => e.stopPropagation()}
          >
            <button
              ref={rejectBtnRef}
              type="button"
              onClick={() => handleDecision(active.request_id, 'reject')}
              className="flex-1 min-h-[48px] rounded-xl border-2 border-[#b91c1c] bg-white text-[#b91c1c] hover:bg-red-50 px-3 py-2 text-sm font-heading font-bold flex items-center justify-center gap-1.5"
            >
              <Icon d={I.x} size={16} />
              <span>{t('alerts:permission.rejectAll')}</span>
            </button>

            <button
              type="button"
              onClick={() => onApproveClick('once')}
              className="flex-1 min-h-[48px] rounded-xl border border-ink/25 bg-white text-ink hover:bg-ink/5 px-3 py-2 text-sm font-heading font-semibold flex items-center justify-center gap-1.5"
            >
              <Icon d={I.check} size={16} />
              <span>
                {confirmingId === `${active.request_id}:once`
                  ? t('alerts:permission.confirmApprove')
                  : t('alerts:permission.approveOnce')}
              </span>
            </button>

            <button
              type="button"
              disabled={isCritical}
              title={isCritical ? t('alerts:permission.alwaysDisabledCritical') : t('alerts:permission.approveAlways')}
              onClick={() => onApproveClick('always')}
              className="flex-1 min-h-[48px] rounded-xl px-3 py-2 text-sm font-heading font-semibold text-white disabled:opacity-40 disabled:cursor-not-allowed flex items-center justify-center gap-1.5"
              style={{ background: isCritical ? '#6b7280' : 'var(--accent)' }}
            >
              <span>
                {confirmingId === `${active.request_id}:always`
                  ? t('alerts:permission.confirmApprove')
                  : t('alerts:permission.approveAlways')}
              </span>
            </button>
          </div>
        </motion.div>
      </div>
    </AnimatePresence>
  );
}
