import { getLanguageMeta, normalizeLang } from '@/i18n/languages';
import { isVoiceEnabled } from './cues';

export interface VoiceAvailability {
  available: boolean;
  voiceName: string | null;
  lang: string;
}

interface QueueItem {
  text: string;
  lang: 'en' | 'te' | 'hi';
  critical: boolean;
  enqueuedAt: number;
}

const voiceCache = new Map<string, SpeechSynthesisVoice | null>();
let queue: QueueItem[] = [];
let lastSpokenAt = 0;
let speakingTimer: ReturnType<typeof setTimeout> | null = null;
let listenersBound = false;

function normTag(tag: string): string {
  return tag.toLowerCase().replace('_', '-');
}

function getSpeechApi(): SpeechSynthesis | null {
  if (typeof window === 'undefined' || !('speechSynthesis' in window)) return null;
  return window.speechSynthesis;
}

function bindVoicesChanged(): void {
  if (listenersBound) return;
  const api = getSpeechApi();
  if (!api) return;
  listenersBound = true;
  const clear = () => voiceCache.clear();
  if (typeof api.addEventListener === 'function') {
    api.addEventListener('voiceschanged', clear);
  } else if ('onvoiceschanged' in api) {
    api.onvoiceschanged = clear;
  }
}

export function findVoiceForLanguage(langInput: string): SpeechSynthesisVoice | null {
  const api = getSpeechApi();
  if (!api) return null;
  bindVoicesChanged();

  const lang = normalizeLang(langInput);
  if (voiceCache.has(lang)) return voiceCache.get(lang) ?? null;

  const voices = api.getVoices() || [];
  if (voices.length === 0) return null;

  const target = normTag(getLanguageMeta(lang).speech);
  const scoreVoice = (v: SpeechSynthesisVoice): number => {
    const vl = normTag(v.lang || '');
    let score = 0;
    if (vl === target) score = 100;
    else if (vl.startsWith(lang + '-')) score = 80;
    else if (vl === lang) score = 75;
    else if (lang === 'en' && vl.startsWith('en-us')) score = 50;
    else if (lang === 'en' && vl.startsWith('en')) score = 40;
    else return 0; // Never read Telugu with Hindi voice or vice-versa!
    if (v.localService) score += 10;
    if (v.default) score += 2;
    return score;
  };

  let best: SpeechSynthesisVoice | null = null;
  let bestScore = 0;
  for (const v of voices) {
    const sc = scoreVoice(v);
    if (sc > bestScore) {
      bestScore = sc;
      best = v;
    }
  }

  voiceCache.set(lang, best);
  return best;
}

export function getVoiceAvailability(langInput: string): VoiceAvailability {
  const lang = normalizeLang(langInput);
  const speechTag = getLanguageMeta(lang).speech;
  const voice = findVoiceForLanguage(lang);
  return {
    available: Boolean(voice),
    voiceName: voice?.name ?? null,
    lang: speechTag,
  };
}

export async function waitForVoices(timeoutMs = 1500): Promise<SpeechSynthesisVoice[]> {
  const api = getSpeechApi();
  if (!api) return [];
  const current = api.getVoices();
  if (current.length > 0) return current;
  return new Promise((resolve) => {
    const timer = setTimeout(() => resolve(api.getVoices()), timeoutMs);
    const onChange = () => {
      clearTimeout(timer);
      voiceCache.clear();
      resolve(api.getVoices());
    };
    if (typeof api.addEventListener === 'function') {
      api.addEventListener('voiceschanged', onChange, { once: true });
    } else {
      setTimeout(() => resolve(api.getVoices()), 300);
    }
  });
}

function flushQueue(): void {
  const api = getSpeechApi();
  if (!api || queue.length === 0) return;

  const now = Date.now();
  // Drop stale non-critical items older than 10 seconds
  queue = queue.filter((item) => item.critical || now - item.enqueuedAt <= 10_000);
  if (queue.length === 0) return;

  const next = queue[0];
  const elapsed = now - lastSpokenAt;
  if (!next.critical && elapsed < 3_000) {
    if (!speakingTimer) {
      speakingTimer = setTimeout(() => {
        speakingTimer = null;
        flushQueue();
      }, 3_000 - elapsed);
    }
    return;
  }

  queue.shift();
  const voice = findVoiceForLanguage(next.lang);
  if (!voice) {
    // Graceful fallback: never read Telugu with a wrong-language voice!
    flushQueue();
    return;
  }

  const utterance = new SpeechSynthesisUtterance(next.text);
  utterance.lang = getLanguageMeta(next.lang).speech;
  utterance.voice = voice;
  utterance.rate = next.lang === 'en' ? 1.0 : 0.95;
  lastSpokenAt = now;
  api.speak(utterance);

  if (queue.length > 0) {
    if (speakingTimer) clearTimeout(speakingTimer);
    speakingTimer = setTimeout(() => {
      speakingTimer = null;
      flushQueue();
    }, 3_000);
  }
}

export function speakAlert(
  text: string,
  langInput: string,
  opts?: { critical?: boolean; force?: boolean },
): boolean {
  if (!text || !text.trim()) return false;
  if (!opts?.force && !isVoiceEnabled()) return false;

  const api = getSpeechApi();
  if (!api) return false;

  const lang = normalizeLang(langInput);
  const voice = findVoiceForLanguage(lang);
  if (!voice && typeof SpeechSynthesisUtterance === 'undefined') return false;
  if (!voice) return false;

  const critical = Boolean(opts?.critical);
  if (critical || opts?.force) {
    api.cancel();
    queue = [{ text, lang, critical: true, enqueuedAt: Date.now() }];
    flushQueue();
    return true;
  }

  queue.push({ text, lang, critical: false, enqueuedAt: Date.now() });
  flushQueue();
  return true;
}

export function speakSummary(text: string, langInput: string): boolean {
  const clean = text.replace(/[#*`>_]/g, '').trim();
  const firstParagraph = clean.split(/\n\s*\n/)[0]?.slice(0, 320) ?? '';
  if (!firstParagraph) return false;
  return speakAlert(firstParagraph, langInput, { force: true });
}

export function stopSpeech(): void {
  queue = [];
  if (speakingTimer) {
    clearTimeout(speakingTimer);
    speakingTimer = null;
  }
  const api = getSpeechApi();
  api?.cancel();
}

export function resetSpeechStateForTests(): void {
  stopSpeech();
  voiceCache.clear();
  lastSpokenAt = 0;
}
