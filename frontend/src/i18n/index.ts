import i18n from 'i18next';
import { initReactI18next } from 'react-i18next';
import LanguageDetector from 'i18next-browser-languagedetector';
import HttpBackend from 'i18next-http-backend';
import { getLanguageMeta, LANG_STORAGE_KEY, normalizeLang, SUPPORTED_LANGS } from './languages';

export const NAMESPACES = [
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
] as const;

export type Namespace = (typeof NAMESPACES)[number];

type AnnounceFn = (message: string, priority?: 'polite' | 'assertive') => void;

let announcer: AnnounceFn | null = null;
export function registerLiveAnnouncer(fn: AnnounceFn | null): void {
  announcer = fn;
}

export function announce(message: string, priority: 'polite' | 'assertive' = 'polite'): void {
  if (announcer && message) announcer(message, priority);
}

function applyDocumentLang(lng: string): void {
  if (typeof document === 'undefined') return;
  const code = normalizeLang(lng);
  document.documentElement.lang = code;
  const titleKey = 'common:meta.title';
  const translatedTitle = i18n.t(titleKey, { defaultValue: '' });
  if (translatedTitle && translatedTitle !== titleKey && translatedTitle !== 'meta.title') {
    document.title = translatedTitle;
  }
}

export function initI18n() {
  if (i18n.isInitialized) return i18n;

  i18n
    .use(HttpBackend)
    .use(LanguageDetector)
    .use(initReactI18next)
    .init({
      fallbackLng: 'en',
      supportedLngs: SUPPORTED_LANGS,
      load: 'languageOnly',
      ns: ['common', 'onboarding'],
      defaultNS: 'common',
      fallbackNS: 'common',
      preload: ['en'],
      backend: {
        loadPath: '/locales/{{lng}}/{{ns}}.json',
      },
      detection: {
        order: ['querystring', 'localStorage', 'navigator'],
        lookupQuerystring: 'lng',
        lookupLocalStorage: LANG_STORAGE_KEY,
        caches: ['localStorage'],
      },
      interpolation: {
        escapeValue: false,
      },
      react: {
        useSuspense: false,
      },
      returnEmptyString: false,
      parseMissingKeyHandler: (key) => key,
    });

  i18n.on('languageChanged', (lng) => {
    const norm = normalizeLang(lng);
    try {
      if (typeof localStorage !== 'undefined') localStorage.setItem(LANG_STORAGE_KEY, norm);
    } catch {
      /* ignore */
    }
    if (typeof document !== 'undefined') {
      document.documentElement.lang = norm;
    }
    const meta = getLanguageMeta(norm);
    const finishAnnounce = () => {
      applyDocumentLang(norm);
      const msg = i18n.t('common:language.changed', {
        language: meta.native,
        defaultValue: `Language changed to ${meta.native}`,
      });
      announce(msg, 'polite');
    };
    if (i18n.hasResourceBundle(norm, 'common')) {
      finishAnnounce();
    } else {
      void i18n.loadNamespaces(['common', 'onboarding']).then(finishAnnounce, finishAnnounce);
    }
  });

  if (typeof document !== 'undefined') {
    i18n.on('loaded', () => applyDocumentLang(i18n.language || 'en'));
    applyDocumentLang(i18n.language || 'en');
  }

  return i18n;
}

export async function ensureNamespaces(namespaces: Namespace[]): Promise<void> {
  if (!i18n.isInitialized) initI18n();
  await i18n.loadNamespaces(namespaces);
}

export { i18n };
export default i18n;
