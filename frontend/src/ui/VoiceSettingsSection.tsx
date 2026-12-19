import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  getSoundMode,
  getSoundVolume,
  playSeverityCue,
  setSoundMode,
  setSoundVolume,
  SoundMode,
  unlockAudio,
} from '@/audio/cues';
import { getVoiceAvailability, speakAlert, waitForVoices } from '@/audio/speech';
import { getLanguageMeta, normalizeLang } from '@/i18n/languages';
import { Icon, I } from './Icons';

export function VoiceSettingsSection({ compact = false }: { compact?: boolean }) {
  const { t, i18n } = useTranslation(['settings', 'alerts', 'onboarding']);
  const lang = normalizeLang(i18n.resolvedLanguage || i18n.language);
  const langMeta = getLanguageMeta(lang);

  const [mode, setModeState] = useState<SoundMode>(() => getSoundMode());
  const [volume, setVolumeState] = useState<number>(() => getSoundVolume());
  const [voiceAvail, setVoiceAvail] = useState(() => getVoiceAvailability(lang));

  useEffect(() => {
    let active = true;
    const check = () => {
      if (active) setVoiceAvail(getVoiceAvailability(lang));
    };
    check();
    void waitForVoices(1200).then(check);
    return () => { active = false; };
  }, [lang]);

  const changeMode = (next: SoundMode) => {
    setModeState(next);
    setSoundMode(next);
    void unlockAudio();
  };

  const changeVolume = (next: number) => {
    setVolumeState(next);
    setSoundVolume(next);
  };

  const handleTestVoice = () => {
    void unlockAudio();
    void playSeverityCue('info', true);
    speakAlert(t('onboarding:voice.sample'), lang, { force: true });
  };

  return (
    <div className="space-y-3 text-sm font-body">
      <div className="space-y-1.5">
        <span className="font-medium text-ink block">{t('settings:soundMode')}</span>
        <div className="grid grid-cols-2 gap-1.5" role="radiogroup" aria-label={t('settings:soundMode')}>
          {(['on', 'buzzer', 'voice', 'off'] as const).map((m) => (
            <button
              key={m}
              type="button"
              role="radio"
              aria-checked={mode === m}
              onClick={() => changeMode(m)}
              className={`min-h-[44px] px-2.5 py-1.5 rounded-xl border text-xs font-heading font-medium transition-colors ${
                mode === m ? 'text-white border-transparent font-semibold' : 'bg-white text-ink border-ink/20 hover:bg-ink/5'
              }`}
              style={mode === m ? { background: 'var(--accent)' } : undefined}
            >
              {t(`alerts:soundMode.${m}`)}
            </button>
          ))}
        </div>
      </div>

      {!compact && (
        <label className="flex items-center justify-between gap-3">
          <span className="text-ink/85 font-medium">{t('settings:volume')}</span>
          <input
            type="range"
            min={0}
            max={1}
            step={0.05}
            value={volume}
            onChange={(e) => changeVolume(Number(e.target.value))}
            className="w-36"
          />
        </label>
      )}

      <div
        role="status"
        className={`rounded-xl border p-3 text-xs space-y-2 ${
          voiceAvail.available
            ? 'bg-emerald-50 border-emerald-300 text-emerald-950'
            : 'bg-amber-50 border-amber-400 text-amber-950'
        }`}
      >
        <div className="flex items-start gap-2">
          <Icon d={voiceAvail.available ? I.checkCircle : I.warn} size={18} className="shrink-0 mt-0.5" />
          <div className="space-y-1 flex-1 min-w-0">
            <div className="font-semibold">
              {voiceAvail.available
                ? t('onboarding:voice.available', { language: langMeta.native })
                : t('onboarding:voice.missingTitle', { language: langMeta.native })}
            </div>
            {!voiceAvail.available && (
              <p className="leading-relaxed opacity-90">{t('onboarding:voice.missingBody')}</p>
            )}
          </div>
        </div>

        <button
          type="button"
          onClick={handleTestVoice}
          className="min-h-[44px] w-full rounded-xl bg-white border border-ink/25 px-3 py-2 text-xs font-heading font-semibold text-ink hover:bg-ink/5 flex items-center justify-center gap-2"
        >
          <Icon d={I.volume} size={16} />
          <span>{t('onboarding:voice.testButton')}</span>
        </button>
      </div>
    </div>
  );
}
