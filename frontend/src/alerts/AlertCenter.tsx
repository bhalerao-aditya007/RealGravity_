import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useAlerts, RgAlert } from './alertStore';
import { AlertSeverity, isAudioUnlocked, playSeverityCue, unlockAudio, getSoundMode } from '@/audio/cues';
import { speakAlert } from '@/audio/speech';
import { Icon, I } from '@/ui/Icons';
import { normalizeLang } from '@/i18n/languages';

export function severityStyle(severity: AlertSeverity) {
  switch (severity) {
    case 'critical':
      return {
        icon: I.stopHand,
        container: 'bg-red-950 text-white border-4 border-red-400 rg-critical-pulse rounded-none sm:rounded-2xl',
        badge: 'bg-white text-red-950',
        btn: 'bg-white text-red-950 hover:bg-red-100',
        role: 'alert' as const,
      };
    case 'danger':
      return {
        icon: I.octagonX,
        container: 'bg-red-50 text-red-950 border-2 border-red-700 rounded-xl',
        badge: 'bg-red-700 text-white',
        btn: 'bg-red-700 text-white hover:bg-red-800',
        role: 'alert' as const,
      };
    case 'warning':
      return {
        icon: I.warn,
        container: 'bg-amber-50 text-amber-950 border-2 border-dashed border-amber-700 rounded-xl',
        badge: 'bg-amber-700 text-white',
        btn: 'bg-amber-700 text-white hover:bg-amber-800',
        role: 'alert' as const,
      };
    case 'success':
      return {
        icon: I.checkCircle,
        container: 'bg-emerald-50 text-emerald-950 border border-emerald-700 border-l-8 rounded-xl',
        badge: 'bg-emerald-700 text-white',
        btn: 'bg-emerald-700 text-white hover:bg-emerald-800',
        role: 'status' as const,
      };
    default:
      return {
        icon: I.info,
        container: 'bg-blue-50 text-blue-950 border border-blue-600 rounded-xl',
        badge: 'bg-blue-700 text-white',
        btn: 'bg-blue-700 text-white hover:bg-blue-800',
        role: 'status' as const,
      };
  }
}

function AlertCard({ alert, onReplay, onAck }: { alert: RgAlert; onReplay: (a: RgAlert) => void; onAck: (id: string) => void }) {
  const { t } = useTranslation(['alerts', 'common']);
  const [paused, setPaused] = useState(false);
  const st = severityStyle(alert.severity);

  useEffect(() => {
    if (alert.sticky || alert.dismissed || paused) return;
    const timer = setTimeout(() => onAck(alert.id), 3500);
    return () => clearTimeout(timer);
  }, [alert.id, alert.sticky, alert.dismissed, paused, onAck]);

  return (
    <div
      role={st.role}
      onMouseEnter={() => setPaused(true)}
      onMouseLeave={() => setPaused(false)}
      onFocus={() => setPaused(true)}
      onBlur={() => setPaused(false)}
      className={`shadow-xl p-2.5 space-y-1.5 pointer-events-auto ${st.container}`}
    >
      <div className="flex items-start gap-3">
        <span className={`p-1.5 rounded-lg shrink-0 ${st.badge}`} aria-hidden="true">
          <Icon d={st.icon} size={28} />
        </span>
        <div className="flex-1 min-w-0">
          <div className="font-heading font-bold text-sm leading-snug">
            {t(alert.titleKey, alert.params ?? {})}
          </div>
          {alert.bodyKey && (
            <div className="text-xs font-body opacity-90 mt-0.5 leading-snug rg-wrap">
              {t(alert.bodyKey, alert.params ?? {})}
            </div>
          )}
        </div>
      </div>

      {alert.rawDetail && (
        <details className="text-xs rounded-lg bg-black/5 px-2.5 py-1.5">
          <summary className="cursor-pointer font-semibold min-h-[32px] flex items-center">
            {t('common:actions.details')}
          </summary>
          <pre lang="en" dir="auto" className="mt-1 whitespace-pre-wrap font-mono text-[11px] max-h-28 overflow-auto rg-wrap">
            {alert.rawDetail}
          </pre>
        </details>
      )}

      <div className="flex flex-wrap items-center gap-2 pt-0.5">
        <button
          type="button"
          onClick={() => onReplay(alert)}
          aria-label={t('common:voice.replay')}
          className="min-h-[44px] px-3 py-1.5 rounded-lg border border-current/25 text-xs font-heading font-semibold flex items-center gap-1.5 hover:bg-black/5"
        >
          <Icon d={I.volume} size={15} />
          <span>{t('common:voice.replay')}</span>
        </button>

        {alert.actions?.map((act, idx) => (
          <button
            key={idx}
            type="button"
            onClick={() => { act.onClick(); onAck(alert.id); }}
            className={`min-h-[44px] px-3 py-1.5 rounded-lg text-xs font-heading font-semibold ${st.btn}`}
          >
            {t(act.labelKey)}
          </button>
        ))}

        <button
          type="button"
          onClick={() => onAck(alert.id)}
          className={`ml-auto min-h-[44px] px-3 py-1.5 rounded-lg text-xs font-heading font-semibold ${st.btn}`}
        >
          {alert.sticky ? t('alerts:center.acknowledge') : t('common:actions.dismiss')}
        </button>
      </div>
    </div>
  );
}

export function AlertCenter() {
  const { t, i18n } = useTranslation(['alerts', 'common']);
  const alerts = useAlerts((s) => s.alerts);
  const historyOpen = useAlerts((s) => s.historyOpen);
  const acknowledge = useAlerts((s) => s.acknowledgeAlert);
  const setHistoryOpen = useAlerts((s) => s.setHistoryOpen);
  const clearDismissed = useAlerts((s) => s.clearDismissed);
  const [audioReady, setAudioReady] = useState<boolean>(() => isAudioUnlocked());

  useEffect(() => {
    const onFirstGesture = () => {
      void unlockAudio().then((ok) => {
        if (ok) setAudioReady(true);
      });
    };
    window.addEventListener('pointerdown', onFirstGesture, { once: true });
    window.addEventListener('keydown', onFirstGesture, { once: true });
    return () => {
      window.removeEventListener('pointerdown', onFirstGesture);
      window.removeEventListener('keydown', onFirstGesture);
    };
  }, []);

  const activeAlerts = alerts.filter((a) => !a.dismissed);
  const criticalAlert = activeAlerts.find((a) => a.severity === 'critical');
  // Keep routine rate-limit retries in the Alerts history drawer instead of spamming toasts.
  const popupAlerts = activeAlerts.filter(
    (a) => a.id !== criticalAlert?.id && (a.sticky || a.kind !== 'rate_limit'),
  );
  // Show at most 1 non-critical toast at a time to keep the workspace uncluttered.
  const visibleToasts = popupAlerts.slice(0, 1);
  const hiddenCount = Math.max(0, popupAlerts.length - visibleToasts.length);

  const replay = (alert: RgAlert) => {
    const lang = normalizeLang(i18n.resolvedLanguage || i18n.language);
    const title = t(alert.titleKey, alert.params ?? {});
    const body = alert.bodyKey ? t(alert.bodyKey, alert.params ?? {}) : '';
    void unlockAudio().then(() => setAudioReady(true));
    void playSeverityCue(alert.severity, true);
    speakAlert(body ? `${title}. ${body}` : title, lang, { force: true, critical: alert.severity === 'critical' });
  };

  const showUnlockChip = !audioReady && getSoundMode() !== 'off' && activeAlerts.length > 0;

  return (
    <>
      {/* One-time audio unlock chip if autoplay policy blocked sound */}
      {showUnlockChip && (
        <div className="fixed top-16 left-1/2 -translate-x-1/2 z-[65]">
          <button
            type="button"
            onClick={() => void unlockAudio().then((ok) => setAudioReady(ok))}
            className="min-h-[44px] rounded-full bg-ink text-paper px-4 py-2 text-xs font-heading font-semibold shadow-lg flex items-center gap-2"
          >
            <Icon d={I.volume} size={15} />
            <span>{t('common:actions.enableSound')}</span>
          </button>
        </div>
      )}

      {/* Critical full-width bottom sheet */}
      {criticalAlert && (
        <div className="fixed inset-x-0 bottom-0 md:inset-x-4 md:bottom-4 z-[68] pointer-events-none max-w-2xl md:mx-auto rg-safe-bottom">
          <AlertCard alert={criticalAlert} onReplay={replay} onAck={acknowledge} />
        </div>
      )}

      {/* Single compact toast (bottom-right, below modals so nothing is occluded) */}
      {visibleToasts.length > 0 && (
        <div
          aria-label={t('common:nav.alerts')}
          className="fixed bottom-16 inset-x-2 md:inset-x-auto md:right-4 md:w-80 z-30 space-y-1.5 pointer-events-none"
        >
          {visibleToasts.map((a) => (
            <AlertCard key={a.id} alert={a} onReplay={replay} onAck={acknowledge} />
          ))}
          {hiddenCount > 0 && (
            <button
              type="button"
              onClick={() => setHistoryOpen(true)}
              className="pointer-events-auto w-full min-h-[40px] rounded-xl bg-ink text-paper text-xs font-heading font-semibold shadow-md px-3 py-1.5"
            >
              {t('alerts:center.moreCount', { count: hiddenCount })}
            </button>
          )}
        </div>
      )}

      {/* Alert History Drawer */}
      {historyOpen && (
        <div
          className="fixed inset-0 z-[62] bg-black/45 backdrop-blur-xs flex justify-end"
          onClick={(e) => e.target === e.currentTarget && setHistoryOpen(false)}
        >
          <aside
            role="dialog"
            aria-modal="true"
            aria-label={t('alerts:center.openHistory', { count: alerts.length })}
            className="w-full sm:w-96 h-full bg-paper shadow-2xl border-l border-ink/15 flex flex-col rg-safe-bottom"
          >
            <div className="flex items-center justify-between p-4 border-b border-ink/15">
              <h2 className="font-heading font-bold text-base">
                {t('alerts:center.openHistory', { count: alerts.length })}
              </h2>
              <button
                type="button"
                onClick={() => setHistoryOpen(false)}
                aria-label={t('common:actions.close')}
                className="min-h-[44px] min-w-[44px] flex items-center justify-center rounded-xl hover:bg-ink/5"
              >
                <Icon d={I.x} size={18} />
              </button>
            </div>
            <div className="flex-1 overflow-y-auto p-3 space-y-2">
              {alerts.length === 0 ? (
                <div className="text-center text-sm text-ink/70 py-10">{t('alerts:center.empty')}</div>
              ) : (
                alerts.map((a) => {
                  const st = severityStyle(a.severity);
                  return (
                    <div key={a.id} className={`p-3 border rounded-xl text-xs space-y-1.5 ${a.dismissed ? 'opacity-70 bg-white' : st.container}`}>
                      <div className="flex items-center gap-2 font-heading font-bold">
                        <Icon d={st.icon} size={18} />
                        <span className="flex-1">{t(a.titleKey, a.params ?? {})}</span>
                        <button
                          type="button"
                          onClick={() => replay(a)}
                          aria-label={t('common:voice.replay')}
                          className="min-h-[36px] min-w-[36px] flex items-center justify-center rounded-lg hover:bg-black/5"
                        >
                          <Icon d={I.volume} size={15} />
                        </button>
                      </div>
                      {a.bodyKey && <div className="text-xs opacity-90">{t(a.bodyKey, a.params ?? {})}</div>}
                      {a.rawDetail && (
                        <details className="text-xs rounded-lg bg-black/5 px-2 py-1 mt-1">
                          <summary className="cursor-pointer font-semibold">
                            {t('common:actions.details')}
                          </summary>
                          <pre lang="en" dir="auto" className="mt-1 whitespace-pre-wrap font-mono text-[11px] max-h-28 overflow-auto rg-wrap">
                            {a.rawDetail}
                          </pre>
                        </details>
                      )}
                    </div>
                  );
                })
              )}
            </div>
            <div className="p-3 border-t border-ink/15">
              <button
                type="button"
                onClick={clearDismissed}
                className="w-full min-h-[44px] rounded-xl border border-ink/20 bg-white text-xs font-heading font-semibold hover:bg-ink/5"
              >
                {t('alerts:center.clearAll')}
              </button>
            </div>
          </aside>
        </div>
      )}
    </>
  );
}
