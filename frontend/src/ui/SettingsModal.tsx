import { useState } from 'react';
import { motion } from 'framer-motion';
import { useTranslation } from 'react-i18next';
import { useStore } from '@/state/store';
import { Icon, I } from './Icons';
import { sfx } from '@/sim/sound';
import TeamStudio from './TeamStudio';
import { LanguageSwitcher } from './LanguageSwitcher';
import { VoiceSettingsSection } from './VoiceSettingsSection';
import { setNativeDigits, useNativeDigits } from '@/i18n/format';

export function SettingsModal() {
  const { t } = useTranslation(['settings', 'common', 'onboarding']);
  const open = useStore((s) => s.settingsOpen);
  const st = useStore((s) => s.settings);
  const models = useStore((s) => s.models);
  const modelId = useStore((s) => s.modelId);
  const [tab, setTab] = useState<'general' | 'team'>('general');
  const [nativeDigitsOn, setNativeDigitsOn] = useState<boolean>(() => useNativeDigits());
  if (!open) return null;

  const set = (patch: Partial<typeof st>) => useStore.setState({ settings: { ...st, ...patch } });

  return (
    <div
      className="fixed inset-0 z-40 bg-ink/45 backdrop-blur-sm flex items-center justify-center p-2 sm:p-4"
      onClick={(e) => e.target === e.currentTarget && useStore.setState({ settingsOpen: false })}
    >
      <motion.div
        role="dialog"
        aria-modal="true"
        aria-labelledby="settings-modal-title"
        initial={{ scale: 0.96, opacity: 0 }}
        animate={{ scale: 1, opacity: 1 }}
        className="w-full max-w-[480px] max-h-[90dvh] flex flex-col rounded-2xl bg-paper border border-ink/15 shadow-2xl p-4 sm:p-6"
      >
        <div className="flex items-center justify-between mb-2">
          <h2 id="settings-modal-title" className="font-heading font-bold text-lg flex items-center gap-2">
            <Icon d={I.settings} size={18} /> {t('settings:title')}
          </h2>
          <button
            type="button"
            onClick={() => useStore.setState({ settingsOpen: false })}
            aria-label={t('common:actions.close')}
            className="min-h-[44px] min-w-[44px] flex items-center justify-center rounded-xl text-ink/70 hover:bg-ink/5"
          >
            <Icon d={I.x} size={18} />
          </button>
        </div>

        <div className="flex gap-2 mb-4 border-b border-ink/15" role="tablist">
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'general'}
            onClick={() => setTab('general')}
            className={`min-h-[44px] px-3 pb-2 text-sm font-heading ${
              tab === 'general' ? 'border-b-2 border-[var(--accent)] text-ink font-bold' : 'text-ink/70'
            }`}
          >
            {t('settings:tabGeneral')}
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'team'}
            onClick={() => setTab('team')}
            className={`min-h-[44px] px-3 pb-2 text-sm font-heading ${
              tab === 'team' ? 'border-b-2 border-[var(--accent)] text-ink font-bold' : 'text-ink/70'
            }`}
          >
            {t('settings:tabTeam')}
          </button>
        </div>

        <div className="flex-1 overflow-y-auto min-h-0 pr-1 pb-2">
          {tab === 'general' ? (
            <div className="space-y-4 text-sm font-body">
              <div className="space-y-2">
                <span className="text-ink/80 font-medium block">{t('common:language.label')}</span>
                <LanguageSwitcher />
              </div>

              <Row label={t('settings:model')}>
                <select
                  aria-label={t('settings:model')}
                  value={modelId}
                  onChange={(e) => useStore.setState({ modelId: e.target.value })}
                  className="min-h-[44px] rounded-lg border border-ink/25 bg-white px-2 text-sm max-w-[200px]"
                >
                  {models.map((m) => <option key={m.id} value={m.id}>{m.label}</option>)}
                </select>
              </Row>

              <Row label={t('settings:concurrency')}>
                <input
                  type="range"
                  aria-label={t('settings:concurrency')}
                  min={1}
                  max={8}
                  value={st.concurrency}
                  onChange={(e) => set({ concurrency: +e.target.value })}
                />
                <span className="font-mono text-xs w-6 text-right">{st.concurrency}</span>
              </Row>

              <Row label={t('settings:autoApprovePlans')}>
                <div className="flex flex-col items-end gap-1">
                  <Toggle
                    label={t('settings:autoApprovePlans')}
                    on={(st as any).autoApprovePlans || false}
                    onClick={() => set({ autoApprovePlans: !(st as any).autoApprovePlans } as any)}
                  />
                  <span className="text-xs text-ink/65">{t('settings:autoApproveHint')}</span>
                </div>
              </Row>

              <Row label={t('settings:shadowQuality')}>
                <div className="flex rounded-lg border border-ink/20 overflow-hidden text-xs bg-white">
                  {([
                    ['low', t('settings:qualityLow')],
                    ['med', t('settings:qualityMed')],
                    ['high', t('settings:qualityHigh')],
                  ] as const).map(([q, label]) => (
                    <button
                      key={q}
                      type="button"
                      onClick={() => set({ shadows: q })}
                      className={`min-h-[44px] px-3 py-1 ${st.shadows === q ? 'text-white font-semibold' : 'text-ink/80'}`}
                      style={st.shadows === q ? { background: 'var(--accent)' } : undefined}
                    >
                      {label}
                    </button>
                  ))}
                </div>
              </Row>

              <Row label={t('settings:filmicGrade')}>
                <Toggle label={t('settings:filmicGrade')} on={st.post} onClick={() => set({ post: !st.post })} />
              </Row>

              <Row label={t('settings:sound')}>
                <Toggle
                  label={t('settings:sound')}
                  on={st.sound}
                  onClick={() => {
                    set({ sound: !st.sound });
                    sfx.setEnabled(!st.sound);
                  }}
                />
              </Row>

              <Row label={t('settings:nativeDigits')}>
                <div className="flex flex-col items-end gap-1">
                  <Toggle
                    label={t('settings:nativeDigits')}
                    on={nativeDigitsOn}
                    onClick={() => {
                      const next = !nativeDigitsOn;
                      setNativeDigitsOn(next);
                      setNativeDigits(next);
                    }}
                  />
                  <span className="text-xs text-ink/65">{t('settings:nativeDigitsHint')}</span>
                </div>
              </Row>

              <Row label={t('settings:reducedMotion')}>
                <Toggle
                  label={t('settings:reducedMotion')}
                  on={st.reducedMotion}
                  onClick={() => set({ reducedMotion: !st.reducedMotion })}
                />
              </Row>

              <Row label={t('settings:lodDistance', { distance: st.lodDist })}>
                <input
                  type="range"
                  aria-label={t('settings:lodDistance', { distance: st.lodDist })}
                  min={10}
                  max={60}
                  value={st.lodDist}
                  onChange={(e) => set({ lodDist: +e.target.value })}
                />
              </Row>

              <div className="pt-2 border-t border-ink/15">
                <VoiceSettingsSection />
              </div>

              <div className="pt-2 border-t border-ink/15">
                <button
                  type="button"
                  onClick={() => useStore.setState({ settingsOpen: false, onboardingOpen: true })}
                  className="w-full min-h-[44px] rounded-xl border border-ink/25 bg-white hover:bg-ink/5 px-4 py-2 text-sm font-heading font-semibold text-ink flex items-center justify-center gap-2"
                >
                  <Icon d={I.help} size={16} />
                  <span>{t('onboarding:replay')}</span>
                </button>
              </div>

              <p className="text-xs text-ink/65 font-body leading-relaxed">{t('settings:footerNote')}</p>
            </div>
          ) : (
            <TeamStudio onClose={() => setTab('general')} />
          )}
        </div>
      </motion.div>
    </div>
  );
}

const Row = ({ label, children }: { label: string; children: React.ReactNode }) => (
  <div className="flex flex-wrap items-center justify-between gap-3">
    <span className="text-ink/85 font-medium">{label}</span>
    <div className="flex items-center gap-2">{children}</div>
  </div>
);

const Toggle = ({ label, on, onClick }: { label: string; on: boolean; onClick: () => void }) => (
  <button
    type="button"
    role="switch"
    aria-checked={on}
    aria-label={label}
    onClick={onClick}
    className={`w-12 h-7 rounded-full relative transition-colors shrink-0 ${on ? '' : 'bg-ink/30'}`}
    style={on ? { background: 'var(--accent)' } : undefined}
  >
    <span
      className={`absolute top-1 w-5 h-5 rounded-full bg-white shadow transition-all ${on ? 'left-[24px]' : 'left-1'}`}
    />
  </button>
);
