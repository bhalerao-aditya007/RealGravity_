import { create } from 'zustand';
import { announce, i18n } from '@/i18n';
import { normalizeLang } from '@/i18n/languages';
import { AlertSeverity, playSeverityCue } from '@/audio/cues';
import { speakAlert } from '@/audio/speech';

export type AlertKind =
  | 'approval'
  | 'error'
  | 'test_fail'
  | 'test_pass'
  | 'rework'
  | 'paused'
  | 'rate_limit'
  | 'done'
  | 'security'
  | 'info';

export interface RgAlertAction {
  labelKey: string;
  onClick: () => void;
  variant: 'primary' | 'secondary' | 'danger';
}

export interface RgAlert {
  id: string;
  severity: AlertSeverity;
  kind: AlertKind;
  titleKey: string;
  bodyKey?: string;
  params?: Record<string, unknown>;
  rawDetail?: string;
  runId?: string;
  agentId?: string;
  actions?: RgAlertAction[];
  sticky: boolean;
  acknowledged?: boolean;
  dismissed?: boolean;
  createdAt: number;
}

interface AlertStore {
  alerts: RgAlert[];
  historyOpen: boolean;
  soundChipVisible: boolean;
  addAlert: (draft: Omit<RgAlert, 'id' | 'createdAt'> & { id?: string }) => RgAlert | null;
  acknowledgeAlert: (id: string) => void;
  dismissAlert: (id: string) => void;
  clearDismissed: () => void;
  setHistoryOpen: (open: boolean) => void;
  setSoundChipVisible: (visible: boolean) => void;
  resetAll: () => void;
}

const dedupeMap = new Map<string, number>();
const criticalTimers = new Map<string, ReturnType<typeof setInterval>>();
let seqCounter = 0;

function stopCriticalLoop(id: string): void {
  const timer = criticalTimers.get(id);
  if (timer) {
    clearInterval(timer);
    criticalTimers.delete(id);
  }
}

function stopAllCriticalLoops(): void {
  for (const timer of criticalTimers.values()) clearInterval(timer);
  criticalTimers.clear();
}

function speakAndAnnounce(alert: RgAlert): void {
  const title = i18n.t(alert.titleKey, alert.params ?? {});
  const body = alert.bodyKey ? i18n.t(alert.bodyKey, alert.params ?? {}) : '';
  const spoken = body && body.split(/\s+/).length <= 10 ? `${title}. ${body}` : title;
  const lang = normalizeLang(i18n.resolvedLanguage || i18n.language);

  announce(spoken, alert.severity === 'danger' || alert.severity === 'critical' ? 'assertive' : 'polite');
  void playSeverityCue(alert.severity);
  speakAlert(spoken, lang, { critical: alert.severity === 'critical' });
}

export const useAlerts = create<AlertStore>((set, get) => ({
  alerts: [],
  historyOpen: false,
  soundChipVisible: false,

  addAlert: (draft) => {
    const now = Date.now();
    const dedupeKey = `${draft.kind}:${draft.runId ?? ''}:${draft.agentId ?? ''}`;
    const last = dedupeMap.get(dedupeKey) ?? 0;
    const throttleMs =
      draft.kind === 'test_pass' ? 5_000 : draft.kind === 'rate_limit' ? 10_000 : 3_000;
    if (draft.severity !== 'critical' && draft.kind !== 'approval' && now - last < throttleMs) {
      return null;
    }
    dedupeMap.set(dedupeKey, now);

    const alert: RgAlert = {
      ...draft,
      id: draft.id ?? `rg-alert-${++seqCounter}-${now}`,
      createdAt: now,
      acknowledged: false,
      dismissed: false,
    };

    set((s) => ({
      alerts: [alert, ...s.alerts].slice(0, 60),
    }));

    speakAndAnnounce(alert);

    if (alert.severity === 'critical') {
      stopCriticalLoop(alert.id);
      const timer = setInterval(() => {
        const cur = get().alerts.find((a) => a.id === alert.id);
        if (!cur || cur.acknowledged || cur.dismissed) {
          stopCriticalLoop(alert.id);
          return;
        }
        void playSeverityCue('critical');
      }, 8_000);
      criticalTimers.set(alert.id, timer);
    }

    return alert;
  },

  acknowledgeAlert: (id) => {
    stopCriticalLoop(id);
    set((s) => ({
      alerts: s.alerts.map((a) => (a.id === id ? { ...a, acknowledged: true, dismissed: true } : a)),
    }));
  },

  dismissAlert: (id) => {
    stopCriticalLoop(id);
    set((s) => ({
      alerts: s.alerts.map((a) => (a.id === id ? { ...a, dismissed: true } : a)),
    }));
  },

  clearDismissed: () => {
    set((s) => ({
      alerts: s.alerts.filter((a) => !a.dismissed || a.sticky),
    }));
  },

  setHistoryOpen: (historyOpen) => set({ historyOpen }),
  setSoundChipVisible: (soundChipVisible) => set({ soundChipVisible }),

  resetAll: () => {
    stopAllCriticalLoops();
    dedupeMap.clear();
    set({ alerts: [], historyOpen: false });
  },
}));
