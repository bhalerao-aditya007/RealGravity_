import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { mapEventToAlert, mapRiskToSeverity } from '@/alerts/eventMap';
import { useAlerts } from '@/alerts/alertStore';
import { setCustomTonePlayer, AlertSeverity } from '@/audio/cues';
import { findVoiceForLanguage, resetSpeechStateForTests, speakAlert } from '@/audio/speech';
import { formatDurationCompact, formatNumber } from '@/i18n/format';
import { normalizeLang } from '@/i18n/languages';
import type { Envelope } from '@/api/types';

function makeEnv(type: string, payload: Record<string, unknown> = {}, overrides: Partial<Envelope> = {}): Envelope {
  return {
    seq: 1,
    run_id: 'run_r5_test',
    ts_real: '2026-12-19T12:00:00Z',
    ts_sim: '09:05',
    type,
    payload,
    ...overrides,
  } as Envelope;
}

describe('R5 Alerts — Event mapping & severity rules', () => {
  it('maps permission risk levels to exact severity tiers', () => {
    expect(mapRiskToSeverity('low')).toBe('info');
    expect(mapRiskToSeverity('medium')).toBe('warning');
    expect(mapRiskToSeverity('high')).toBe('danger');
    expect(mapRiskToSeverity('critical')).toBe('critical');
  });

  it('maps permission.requested as sticky approval with risk-based severity', () => {
    const draft = mapEventToAlert(makeEnv('permission.requested', { risk_level: 'critical', command: 'rm -rf /' }));
    expect(draft).not.toBeNull();
    expect(draft!.severity).toBe('critical');
    expect(draft!.kind).toBe('approval');
    expect(draft!.sticky).toBe(true);
    expect(draft!.titleKey).toBe('alerts:permission.title');
    expect(draft!.rawDetail).toBe('rm -rf /');
  });

  it('maps PRIVACY_INCIDENT watchdog to critical sticky alert', () => {
    const draft = mapEventToAlert(makeEnv('swarm.watchdog', { type: 'PRIVACY_INCIDENT', subject: 'canary leak' }));
    expect(draft!.severity).toBe('critical');
    expect(draft!.sticky).toBe(true);
    expect(draft!.bodyKey).toBe('alerts:watchdog.privacyBody');
  });

  it('maps gate.state only when backoff_active is true', () => {
    expect(mapEventToAlert(makeEnv('gate.state', { backoff_active: false }))).toBeNull();
    const active = mapEventToAlert(makeEnv('gate.state', { backoff_active: true }));
    expect(active!.kind).toBe('rate_limit');
    expect(active!.severity).toBe('warning');
  });

  it('never silently drops unknown event types', () => {
    const draft = mapEventToAlert(makeEnv('future.custom_event', { message: 'hello' }));
    expect(draft).not.toBeNull();
    expect(draft!.titleKey).toBe('alerts:generic.title');
    expect(draft!.params?.type).toBe('future.custom_event');
  });
});

describe('R5 Alerts — Dedupe, tone cues, and critical buzzer loop', () => {
  const played: AlertSeverity[] = [];

  beforeEach(() => {
    vi.useFakeTimers();
    played.length = 0;
    useAlerts.getState().resetAll();
    setCustomTonePlayer(async (sev) => {
      played.push(sev);
    });
  });

  afterEach(() => {
    useAlerts.getState().resetAll();
    setCustomTonePlayer(null);
    vi.useRealTimers();
  });

  it('deduplicates repeated non-critical alerts within 3 seconds', () => {
    const first = useAlerts.getState().addAlert({
      severity: 'warning',
      kind: 'test_fail',
      titleKey: 'alerts:tests.failed',
      runId: 'r1',
      agentId: 'a1',
      sticky: false,
    });
    const second = useAlerts.getState().addAlert({
      severity: 'warning',
      kind: 'test_fail',
      titleKey: 'alerts:tests.failed',
      runId: 'r1',
      agentId: 'a1',
      sticky: false,
    });
    expect(first).not.toBeNull();
    expect(second).toBeNull();
    expect(played).toEqual(['warning']);
  });

  it('repeats critical buzzer every 8s until acknowledged', () => {
    const alert = useAlerts.getState().addAlert({
      severity: 'critical',
      kind: 'security',
      titleKey: 'alerts:watchdog.title',
      runId: 'r1',
      sticky: true,
    });
    expect(alert).not.toBeNull();
    expect(played).toEqual(['critical']);

    vi.advanceTimersByTime(8_000);
    expect(played).toEqual(['critical', 'critical']);

    vi.advanceTimersByTime(8_000);
    expect(played).toEqual(['critical', 'critical', 'critical']);

    useAlerts.getState().acknowledgeAlert(alert!.id);
    vi.advanceTimersByTime(24_000);
    expect(played).toHaveLength(3);
  });
});

describe('R5 Audio Speech — strict language voice matching', () => {
  const origWindow = (globalThis as any).window;
  const origUtter = (globalThis as any).SpeechSynthesisUtterance;

  afterEach(() => {
    resetSpeechStateForTests();
    (globalThis as any).window = origWindow;
    (globalThis as any).SpeechSynthesisUtterance = origUtter;
  });

  it('never uses a Hindi voice to read Telugu text', () => {
    const speakSpy = vi.fn();
    const cancelSpy = vi.fn();
    (globalThis as any).SpeechSynthesisUtterance = class {
      text: string;
      lang = '';
      voice: any = null;
      rate = 1;
      constructor(t: string) { this.text = t; }
    };
    (globalThis as any).window = {
      speechSynthesis: {
        getVoices: () => [{ name: 'Hindi Voice', lang: 'hi-IN', localService: true, default: false }],
        speak: speakSpy,
        cancel: cancelSpy,
        addEventListener: () => {},
      },
    };
    resetSpeechStateForTests();

    expect(findVoiceForLanguage('te')).toBeNull();
    expect(speakAlert('మీ ఆమోదం కావాలి', 'te', { force: true })).toBe(false);
    expect(speakSpy).not.toHaveBeenCalled();

    expect(findVoiceForLanguage('hi')?.name).toBe('Hindi Voice');
    expect(speakAlert('आपकी मंज़ूरी चाहिए', 'hi', { force: true })).toBe(true);
    expect(speakSpy).toHaveBeenCalledTimes(1);
    expect(speakSpy.mock.calls[0][0].lang).toBe('hi-IN');
  });
});

describe('R5 i18n helpers & formatting', () => {
  it('normalizes language codes safely', () => {
    expect(normalizeLang('te-IN')).toBe('te');
    expect(normalizeLang('hi_IN')).toBe('hi');
    expect(normalizeLang('fr-FR')).toBe('en');
    expect(normalizeLang(undefined)).toBe('en');
  });

  it('formats numbers with Latin digits by default', () => {
    expect(formatNumber(1234, { lang: 'te', nativeDigits: false })).toMatch(/1,234/);
    expect(formatNumber(1234, { lang: 'hi', nativeDigits: false })).toMatch(/1,234/);
    expect(formatDurationCompact(3720, 'en')).toBe('1h 2m');
  });
});
