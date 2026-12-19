import { useTranslation } from 'react-i18next';
import { LANGUAGES, normalizeLang } from '@/i18n/languages';
import { ensureNamespaces } from '@/i18n';

interface LanguageSwitcherProps {
  compact?: boolean;
  className?: string;
}

/**
 * Visible 3-segment radio group for English / తెలుగు / हिन्दी.
 * Enforces min 44×44 px touch targets, zero page reload, and full keyboard/SR support.
 */
export function LanguageSwitcher({ compact = false, className = '' }: LanguageSwitcherProps) {
  const { i18n, t } = useTranslation('common');
  const active = normalizeLang(i18n.resolvedLanguage || i18n.language);

  const selectLang = async (code: 'en' | 'te' | 'hi') => {
    if (code === active) return;
    await i18n.changeLanguage(code);
    await ensureNamespaces([
      'common',
      'onboarding',
      'alerts',
      'run',
      'swarm',
      'office',
      'plan',
      'result',
      'settings',
      'errors',
    ]);
  };

  return (
    <div
      role="radiogroup"
      aria-label={t('language.label')}
      className={`inline-flex items-stretch rounded-xl border border-ink/20 bg-white/90 p-0.5 shadow-sm max-w-full ${className}`}
    >
      {LANGUAGES.map((lang) => {
        const selected = active === lang.code;
        return (
          <button
            key={lang.code}
            type="button"
            role="radio"
            aria-checked={selected}
            lang={lang.code}
            onClick={() => void selectLang(lang.code)}
            className={`min-h-[44px] min-w-[44px] ${
              compact ? 'px-2 text-xs' : 'px-2.5 sm:px-3 text-xs sm:text-sm'
            } rounded-lg font-medium whitespace-nowrap transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#2B2B2E] ${
              selected
                ? 'text-white font-semibold'
                : 'text-ink hover:bg-ink/5'
            }`}
            style={selected ? { background: 'var(--accent)' } : undefined}
          >
            {lang.native}
          </button>
        );
      })}
    </div>
  );
}
