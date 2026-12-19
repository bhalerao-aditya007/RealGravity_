import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useStore } from '@/state/store';
import { useAuthStore } from '@/auth/authStore';
import { LanguageSwitcher } from './LanguageSwitcher';
import { VoiceSettingsSection } from './VoiceSettingsSection';
import { ConfirmDialog } from './ConfirmDialog';
import { Icon, I } from './Icons';
import { AlertSeverity, playSeverityCue, unlockAudio } from '@/audio/cues';
import { speakAlert, stopSpeech } from '@/audio/speech';
import { normalizeLang } from '@/i18n/languages';
import { severityStyle } from '@/alerts/AlertCenter';

const TOTAL_STEPS = 5;
export const ONBOARDING_STORAGE_KEY = 'rg.onboarding.done';

export function getOnboardingStorageKey(uid?: string | null): string {
  return uid ? `${ONBOARDING_STORAGE_KEY}.${uid}` : ONBOARDING_STORAGE_KEY;
}

export function isOnboardingDone(uid?: string | null): boolean {
  try {
    if (typeof localStorage === 'undefined') return true;
    return localStorage.getItem(getOnboardingStorageKey(uid)) === '1' || localStorage.getItem(ONBOARDING_STORAGE_KEY) === '1';
  } catch {
    return true;
  }
}

export function markOnboardingDone(uid?: string | null): void {
  try {
    localStorage.setItem(ONBOARDING_STORAGE_KEY, '1');
    if (uid) localStorage.setItem(getOnboardingStorageKey(uid), '1');
  } catch {
    /* ignore */
  }
}

const ALERT_PREVIEW_SEVERITIES: AlertSeverity[] = ['info', 'success', 'warning', 'danger', 'critical'];

export function OnboardingTour() {
  const { t, i18n } = useTranslation(['onboarding', 'common', 'alerts']);
  const open = useStore((s) => s.onboardingOpen);
  const uid = useAuthStore((s) => s.user?.uid ?? null);
  const [step, setStep] = useState(1);
  const [confirmSkip, setConfirmSkip] = useState(false);
  const headingRef = useRef<HTMLHeadingElement>(null);

  // Auto-open on first visit if not completed
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    if (params.get('tour') === '1') {
      setStep(1);
      useStore.setState({ onboardingOpen: true });
      return;
    }
    if (!isOnboardingDone(uid)) {
      setStep(1);
      useStore.setState({ onboardingOpen: true });
    }
  }, [uid]);

  // Reset to step 1 whenever reopened
  useEffect(() => {
    if (open) {
      setStep(1);
      setConfirmSkip(false);
      requestAnimationFrame(() => headingRef.current?.focus());
    }
  }, [open]);

  // Keyboard navigation (Esc = skip confirm or finish)
  useEffect(() => {
    if (!open || confirmSkip) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        e.stopPropagation();
        if (step < TOTAL_STEPS) setConfirmSkip(true);
        else finish();
      }
    };
    window.addEventListener('keydown', onKey, true);
    return () => window.removeEventListener('keydown', onKey, true);
  }, [open, step, confirmSkip]);

  const finish = () => {
    stopSpeech();
    markOnboardingDone(uid);
    setConfirmSkip(false);
    useStore.setState({ onboardingOpen: false });
  };

  const readCurrentStep = () => {
    const lang = normalizeLang(i18n.resolvedLanguage || i18n.language);
    void unlockAudio();
    speakAlert(
      `${t(`onboarding:steps.${step}.title`)}. ${t(`onboarding:steps.${step}.body`)}`,
      lang,
      { force: true },
    );
  };

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-[80] bg-black/60 backdrop-blur-sm flex items-center justify-center p-0 sm:p-4">
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="rg-onboarding-title"
        className="w-full h-full sm:h-auto sm:max-w-lg sm:max-h-[90dvh] bg-paper text-ink sm:rounded-2xl shadow-2xl border border-ink/20 flex flex-col overflow-hidden rg-safe-bottom"
      >
        {/* Header with progress dots */}
        <div className="px-4 sm:px-6 pt-4 pb-3 border-b border-ink/15 space-y-2 bg-white/80">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-mono text-ink/75">
              {t('onboarding:progress', { step, total: TOTAL_STEPS })}
            </span>
            <div className="flex items-center gap-1">
              <button
                type="button"
                onClick={readCurrentStep}
                aria-label={t('onboarding:readStep')}
                title={t('onboarding:readStep')}
                className="min-h-[44px] min-w-[44px] flex items-center justify-center rounded-xl border border-ink/20 bg-white hover:bg-ink/5"
              >
                <Icon d={I.volume} size={18} />
              </button>
              <button
                type="button"
                onClick={() => (step < TOTAL_STEPS ? setConfirmSkip(true) : finish())}
                aria-label={t('common:actions.skip')}
                className="min-h-[44px] px-3 rounded-xl text-xs font-heading font-semibold text-ink/80 hover:bg-ink/5"
              >
                {t('common:actions.skip')}
              </button>
            </div>
          </div>
          <div className="flex items-center gap-2" aria-hidden="true">
            {Array.from({ length: TOTAL_STEPS }).map((_, i) => {
              const n = i + 1;
              return (
                <span
                  key={n}
                  className={`h-2 flex-1 rounded-full transition-colors ${
                    n < step ? 'bg-emerald-700' : n === step ? '' : 'bg-ink/15'
                  }`}
                  style={n === step ? { background: 'var(--accent)' } : undefined}
                />
              );
            })}
          </div>
        </div>

        {/* Step Content */}
        <div className="flex-1 overflow-y-auto p-5 sm:p-6 space-y-4">
          <h2
            id="rg-onboarding-title"
            ref={headingRef}
            tabIndex={-1}
            className="font-heading font-bold text-xl leading-snug focus:outline-none"
          >
            {t(`onboarding:steps.${step}.title`)}
          </h2>
          <p className="font-body text-sm text-ink/85 leading-relaxed">
            {t(`onboarding:steps.${step}.body`)}
          </p>

          {step === 1 && (
            <div className="space-y-4 pt-1">
              <div className="space-y-2">
                <span className="text-xs font-heading font-semibold text-ink/80 block">
                  {t('common:language.label')}
                </span>
                <LanguageSwitcher />
              </div>
              <VoiceSettingsSection compact />
            </div>
          )}

          {step === 2 && (
            <div className="rounded-2xl border border-ink/15 bg-white p-5 flex flex-col items-center gap-3">
              <svg aria-hidden="true" width="160" height="80" viewBox="0 0 160 80" className="max-w-full">
                <rect x="8" y="16" width="144" height="44" rx="12" fill="#FAF7F2" stroke="#2B2B2E" strokeWidth="2" />
                <rect x="20" y="34" width="84" height="8" rx="4" fill="#c2410c" />
                <circle cx="128" cy="38" r="12" fill="#E4572E" />
                <path d="M124 38h8m-4-4v8" stroke="#fff" strokeWidth="2" strokeLinecap="round" />
              </svg>
              <span className="text-xs font-mono text-ink/70 text-center">
                {t('onboarding:title')}
              </span>
            </div>
          )}

          {step === 3 && (
            <div className="grid grid-cols-2 gap-2.5 pt-1">
              {([
                ['working', '#2f9e6e', I.flow],
                ['waiting', '#b45309', I.warn],
                ['done', '#15803d', I.checkCircle],
                ['failed', '#b91c1c', I.octagonX],
              ] as const).map(([key, color, icon]) => (
                <div
                  key={key}
                  className="rounded-xl border border-ink/15 bg-white p-3 flex items-center gap-2.5"
                >
                  <span style={{ color }} aria-hidden="true">
                    <Icon d={icon} size={22} />
                  </span>
                  <span className="text-sm font-heading font-medium text-ink">
                    {t(`onboarding:legend.${key}`)}
                  </span>
                </div>
              ))}
            </div>
          )}

          {step === 4 && (
            <div className="space-y-2 pt-1">
              {ALERT_PREVIEW_SEVERITIES.map((sev) => {
                const st = severityStyle(sev);
                return (
                  <button
                    key={sev}
                    type="button"
                    onClick={() => {
                      void unlockAudio();
                      void playSeverityCue(sev, true);
                    }}
                    className={`w-full min-h-[48px] px-3 py-2 flex items-center gap-3 text-left ${st.container}`}
                  >
                    <span className={`p-1 rounded-md shrink-0 ${st.badge}`} aria-hidden="true">
                      <Icon d={st.icon} size={20} />
                    </span>
                    <span className="font-heading font-semibold text-sm flex-1">
                      {t(`alerts:severity.${sev}`)}
                    </span>
                    <Icon d={I.volume} size={18} />
                  </button>
                );
              })}
            </div>
          )}

          {step === 5 && (
            <div className="rounded-2xl border border-emerald-300 bg-emerald-50 p-4 space-y-2 text-emerald-950">
              <div className="flex items-center gap-2 font-heading font-bold text-sm">
                <Icon d={I.checkCircle} size={22} />
                <span>{t('onboarding:startFirstTask')}</span>
              </div>
              <p className="text-xs leading-relaxed">{t('onboarding:replayNote')}</p>
            </div>
          )}
        </div>

        {/* Footer controls */}
        <div className="p-4 border-t border-ink/15 bg-white/90 flex items-center justify-between gap-2">
          <button
            type="button"
            disabled={step === 1}
            onClick={() => {
              stopSpeech();
              setStep((s) => Math.max(1, s - 1));
            }}
            className="min-h-[48px] min-w-[44px] rounded-xl border border-ink/25 bg-white px-4 py-2 text-sm font-heading font-semibold text-ink disabled:opacity-35"
          >
            {t('common:actions.back')}
          </button>

          {step < TOTAL_STEPS ? (
            <button
              type="button"
              onClick={() => {
                void unlockAudio();
                stopSpeech();
                setStep((s) => Math.min(TOTAL_STEPS, s + 1));
              }}
              className="min-h-[48px] flex-1 sm:flex-none rounded-xl px-6 py-2 text-sm font-heading font-semibold text-white shadow-sm"
              style={{ background: 'var(--accent)' }}
            >
              {t('common:actions.next')}
            </button>
          ) : (
            <button
              type="button"
              onClick={finish}
              className="min-h-[48px] flex-1 sm:flex-none rounded-xl px-6 py-2 text-sm font-heading font-semibold text-white shadow-sm"
              style={{ background: 'var(--accent)' }}
            >
              {t('onboarding:startFirstTask')}
            </button>
          )}
        </div>
      </div>

      <ConfirmDialog
        open={confirmSkip}
        title={t('onboarding:skipConfirmTitle')}
        body={t('onboarding:skipConfirmBody')}
        confirmLabel={t('common:actions.skip')}
        cancelLabel={t('onboarding:stay')}
        onConfirm={finish}
        onCancel={() => setConfirmSkip(false)}
      />
    </div>
  );
}
