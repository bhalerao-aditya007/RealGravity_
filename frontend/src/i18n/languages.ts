export type LangCode = 'en' | 'te' | 'hi';

export interface LanguageMeta {
  code: LangCode;
  label: string;
  native: string;
  speech: string;
  intl: string;
}

export const LANGUAGES: LanguageMeta[] = [
  { code: 'en', label: 'English', native: 'English', speech: 'en-IN', intl: 'en-IN' },
  { code: 'te', label: 'Telugu', native: 'తెలుగు', speech: 'te-IN', intl: 'te-IN' },
  { code: 'hi', label: 'Hindi', native: 'हिन्दी', speech: 'hi-IN', intl: 'hi-IN' },
];

export const SUPPORTED_LANGS: LangCode[] = LANGUAGES.map((l) => l.code);

export const LANG_STORAGE_KEY = 'rg.lang';
export const NATIVE_DIGITS_STORAGE_KEY = 'rg.nativeDigits';

export function normalizeLang(input?: string | null): LangCode {
  if (!input) return 'en';
  const base = input.toLowerCase().replace('_', '-').split('-')[0];
  if (base === 'te') return 'te';
  if (base === 'hi') return 'hi';
  return 'en';
}

export function getLanguageMeta(code?: string | null): LanguageMeta {
  const norm = normalizeLang(code);
  return LANGUAGES.find((l) => l.code === norm) ?? LANGUAGES[0];
}
