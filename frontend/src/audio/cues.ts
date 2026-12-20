export type AlertSeverity = 'info' | 'success' | 'warning' | 'danger' | 'critical';
export type SoundMode = 'on' | 'voice' | 'buzzer' | 'off';

export const SOUND_MODE_KEY = 'rg.sound';
export const SOUND_VOL_KEY = 'rg.sound.volume';

let audioCtx: AudioContext | null = null;
let unlocked = false;
let customTonePlayer: ((severity: AlertSeverity) => Promise<void>) | null = null;

export function setCustomTonePlayer(fn: ((severity: AlertSeverity) => Promise<void>) | null): void {
  customTonePlayer = fn;
}

export function getSoundMode(): SoundMode {
  try {
    const v = typeof localStorage !== 'undefined' ? localStorage.getItem(SOUND_MODE_KEY) : null;
    if (v === 'on' || v === 'voice' || v === 'buzzer' || v === 'off') return v;
  } catch {
    /* ignore */
  }
  return 'on';
}

export function setSoundMode(mode: SoundMode): void {
  try {
    localStorage.setItem(SOUND_MODE_KEY, mode);
  } catch {
    /* ignore */
  }
}

export function getSoundVolume(): number {
  try {
    const raw = typeof localStorage !== 'undefined' ? localStorage.getItem(SOUND_VOL_KEY) : null;
    if (raw !== null) {
      const n = Number(raw);
      if (Number.isFinite(n)) return Math.max(0, Math.min(1, n));
    }
  } catch {
    /* ignore */
  }
  return 0.8;
}

export function setSoundVolume(vol: number): void {
  const clamped = Math.max(0, Math.min(1, vol));
  try {
    localStorage.setItem(SOUND_VOL_KEY, String(clamped));
  } catch {
    /* ignore */
  }
}

export function isBuzzerEnabled(mode: SoundMode = getSoundMode()): boolean {
  return mode === 'on' || mode === 'buzzer';
}

export function isVoiceEnabled(mode: SoundMode = getSoundMode()): boolean {
  return mode === 'on' || mode === 'voice';
}

export function isAudioUnlocked(): boolean {
  return unlocked && audioCtx?.state === 'running';
}

function getOrCreateContext(): AudioContext | null {
  if (typeof window === 'undefined') return null;
  const Ctor = window.AudioContext || (window as any).webkitAudioContext;
  if (!Ctor) return null;
  if (!audioCtx) {
    try {
      audioCtx = new Ctor();
    } catch {
      return null;
    }
  }
  return audioCtx;
}

/** Unlock Web Audio API on the first user gesture (click/tap/keydown). */
export async function unlockAudio(): Promise<boolean> {
  const ctx = getOrCreateContext();
  if (!ctx) return false;
  try {
    if (ctx.state === 'suspended') {
      await ctx.resume();
    }
    unlocked = ctx.state === 'running';
    return unlocked;
  } catch {
    return false;
  }
}

const VIBRATE_PATTERNS: Record<AlertSeverity, number[]> = {
  info: [],
  success: [80],
  warning: [100, 80, 100],
  danger: [120, 70, 120, 70, 120],
  critical: [300, 100, 300, 100, 400],
};

function vibrateFor(severity: AlertSeverity): void {
  try {
    if (typeof navigator !== 'undefined' && typeof navigator.vibrate === 'function') {
      const ua = (navigator as Navigator & { userActivation?: { hasBeenActive?: boolean } }).userActivation;
      if (ua && !ua.hasBeenActive) return;
      const pattern = VIBRATE_PATTERNS[severity];
      if (pattern.length > 0) navigator.vibrate(pattern);
    }
  } catch {
    /* ignore */
  }
}

interface ToneSpec {
  freq: number;
  type: OscillatorType;
  start: number;
  duration: number;
  gain: number;
}

function getToneSpecs(severity: AlertSeverity): ToneSpec[] {
  switch (severity) {
    case 'info':
      return [{ freq: 520, type: 'sine', start: 0, duration: 0.09, gain: 0.12 }];
    case 'success':
      return [
        { freq: 523.25, type: 'sine', start: 0, duration: 0.12, gain: 0.16 },
        { freq: 783.99, type: 'sine', start: 0.12, duration: 0.18, gain: 0.18 },
      ];
    case 'warning':
      return [
        { freq: 440, type: 'triangle', start: 0, duration: 0.14, gain: 0.2 },
        { freq: 440, type: 'triangle', start: 0.22, duration: 0.14, gain: 0.2 },
      ];
    case 'danger':
      return [
        { freq: 240, type: 'sawtooth', start: 0, duration: 0.22, gain: 0.22 },
        { freq: 190, type: 'sawtooth', start: 0.28, duration: 0.26, gain: 0.24 },
      ];
    case 'critical':
      return [
        { freq: 195, type: 'square', start: 0, duration: 0.24, gain: 0.28 },
        { freq: 215, type: 'square', start: 0.34, duration: 0.24, gain: 0.28 },
        { freq: 195, type: 'square', start: 0.68, duration: 0.32, gain: 0.3 },
      ];
  }
}

export async function playSeverityCue(severity: AlertSeverity, force = false): Promise<void> {
  if (!force && !isBuzzerEnabled()) return;
  if (!force) vibrateFor(severity);
  if (customTonePlayer) {
    await customTonePlayer(severity);
    return;
  }

  const ctx = getOrCreateContext();
  if (!ctx) return;
  if (ctx.state === 'suspended') {
    try {
      await ctx.resume();
    } catch {
      return;
    }
  }
  unlocked = ctx.state === 'running';

  const vol = getSoundVolume();
  const specs = getToneSpecs(severity);
  const now = ctx.currentTime;
  let maxEnd = 0;

  for (const sp of specs) {
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    const peak = Math.min(0.3, sp.gain * vol);
    const t0 = now + sp.start;
    const t1 = t0 + sp.duration;
    osc.type = sp.type;
    osc.frequency.setValueAtTime(sp.freq, t0);

    // Smooth short attack & release envelope to avoid audible clicks
    gain.gain.setValueAtTime(0.0001, t0);
    gain.gain.linearRampToValueAtTime(Math.max(0.0001, peak), t0 + 0.015);
    gain.gain.setValueAtTime(Math.max(0.0001, peak), Math.max(t0 + 0.02, t1 - 0.03));
    gain.gain.exponentialRampToValueAtTime(0.0001, t1);

    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start(t0);
    osc.stop(t1 + 0.01);
    maxEnd = Math.max(maxEnd, sp.start + sp.duration);
  }

  await new Promise<void>((resolve) => setTimeout(resolve, Math.ceil(maxEnd * 1000) + 20));
}
