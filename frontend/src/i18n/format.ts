import { getLanguageMeta, LANG_STORAGE_KEY, NATIVE_DIGITS_STORAGE_KEY, normalizeLang } from './languages';

export function useNativeDigits(): boolean {
  try {
    return typeof localStorage !== 'undefined' && localStorage.getItem(NATIVE_DIGITS_STORAGE_KEY) === 'true';
  } catch {
    return false;
  }
}

export function setNativeDigits(enabled: boolean): void {
  try {
    localStorage.setItem(NATIVE_DIGITS_STORAGE_KEY, enabled ? 'true' : 'false');
  } catch {
    /* ignore storage errors */
  }
}

export function getCurrentLang(): 'en' | 'te' | 'hi' {
  try {
    if (typeof document !== 'undefined' && document.documentElement.lang) {
      return normalizeLang(document.documentElement.lang);
    }
    if (typeof localStorage !== 'undefined') {
      return normalizeLang(localStorage.getItem(LANG_STORAGE_KEY));
    }
  } catch {
    /* ignore */
  }
  return 'en';
}

function resolveNumberingSystem(lang: 'en' | 'te' | 'hi', nativeDigits?: boolean): string {
  const wantNative = nativeDigits ?? useNativeDigits();
  if (!wantNative) return 'latn';
  if (lang === 'te') return 'telu';
  if (lang === 'hi') return 'deva';
  return 'latn';
}

export function formatNumber(
  value: number,
  options?: Intl.NumberFormatOptions & { lang?: string; nativeDigits?: boolean },
): string {
  const lang = normalizeLang(options?.lang ?? getCurrentLang());
  const meta = getLanguageMeta(lang);
  const { lang: _l, nativeDigits, ...intlOpts } = options ?? {};
  try {
    return new Intl.NumberFormat(meta.intl, {
      ...intlOpts,
      numberingSystem: resolveNumberingSystem(lang, nativeDigits),
    } as Intl.NumberFormatOptions).format(value);
  } catch {
    return String(value);
  }
}

export function formatDateTime(
  value: Date | number | string,
  options?: Intl.DateTimeFormatOptions & { lang?: string; nativeDigits?: boolean },
): string {
  const lang = normalizeLang(options?.lang ?? getCurrentLang());
  const meta = getLanguageMeta(lang);
  const { lang: _l, nativeDigits, ...intlOpts } = options ?? {};
  const d = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(d.getTime())) return String(value);
  try {
    return new Intl.DateTimeFormat(meta.intl, {
      ...intlOpts,
      numberingSystem: resolveNumberingSystem(lang, nativeDigits),
    } as Intl.DateTimeFormatOptions).format(d);
  } catch {
    return d.toISOString();
  }
}

export function formatRelativeTime(
  value: number,
  unit: Intl.RelativeTimeFormatUnit,
  langInput?: string,
): string {
  const lang = normalizeLang(langInput ?? getCurrentLang());
  const meta = getLanguageMeta(lang);
  try {
    return new Intl.RelativeTimeFormat(meta.intl, {
      numeric: 'auto',
      numberingSystem: resolveNumberingSystem(lang),
    } as Intl.RelativeTimeFormatOptions).format(value, unit);
  } catch {
    return `${value} ${unit}`;
  }
}

export function formatDurationCompact(seconds: number, langInput?: string): string {
  const s = Math.max(0, Math.round(seconds));
  const h = Math.floor(s / 3600);
  const m = Math.round((s % 3600) / 60);
  const n = (v: number) => formatNumber(v, { lang: langInput });
  if (h > 0) return `${n(h)}h ${n(m)}m`;
  if (m > 0) return `${n(m)}m`;
  return `${n(s)}s`;
}

export function formatClock(seconds: number, langInput?: string): string {
  const total = Math.max(0, Math.floor(seconds));
  const mins = Math.floor(total / 60);
  const secs = total % 60;
  return `${formatNumber(mins, { lang: langInput })}:${String(secs).padStart(2, '0')}`;
}
