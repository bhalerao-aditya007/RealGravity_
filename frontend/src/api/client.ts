import { Envelope } from './types';
import { API_URL, USE_MOCK } from '@/config/env';
import { apiFetch } from '@/auth/apiFetch';
import { useAuthStore } from '@/auth/authStore';
import { useStore } from '@/state/store';

export { USE_MOCK, API_URL };

// Legacy no-op exports kept only for call-site compatibility (tokens live in Firebase SDK IndexedDB).
export function getAuthToken(): string {
  return '';
}

export function setAuthToken(_token: string): void {
  // no-op: Firebase SDK manages ID token persistence
}

export interface ApiClient {
  createTask(goal: string, model?: string, options?: Record<string, unknown>): Promise<{ task_id: string; run_id: string }>;
  getTask(id: string): Promise<any>;
  cancelTask(id: string): Promise<{ ok: boolean }>;
  cancelAll(): Promise<{ ok: boolean }>;
  getDag(id: string): Promise<{ nodes: any[]; edges: { from: string; to: string }[] }>;
  getResult(id: string): Promise<any>;
  getOrg(): Promise<any>;
  getAgent(id: string): Promise<any>;
  getAgentOutputs(id: string): Promise<any[]>;
  getBlackboard(runId?: string): Promise<any[]>;
  getMetrics(runId?: string): Promise<any>;
  getModels(): Promise<any[]>;
  getConfig(): Promise<any>;
  patchConfig(patch: any): Promise<any>;
  getRuns(): Promise<any[]>;
  getEvents(runId: string, sinceSeq: number, limit: number): Promise<{ events: Envelope[]; next_seq: number }>;
  getSwarmEstimate(n: number, kind?: string): Promise<any>;
  getDeliverables(runIdOrDir: string, mode?: 'run_id' | 'dir'): Promise<{ files: Record<string, string> }>;
  getAssuranceCase(runId: string): Promise<any>;
  sendDirective(runId: string, prompt: string, system?: string): Promise<{ reply: string }>;
  editPlan(runId: string, edits: Record<string, unknown>): Promise<any>;
  replan(runId: string, feedback: string): Promise<any>;
  runControl(runId: string, action: 'merge_branch' | 'discard_branch', branch: string): Promise<any>;
  getProvidersHealth(): Promise<{ buckets: any[] }>;
  profileProviders(): Promise<any>;
  getTelemetry(): Promise<any>;
  setTelemetryBudget(budgetCapUsd: number): Promise<any>;
  health(): Promise<boolean>;
}

export interface EventStream {
  start(runId: string, sinceSeq: number, onEvent: (e: Envelope) => void): void;
  stop(): void;
  setSpeed(f: number): void;
  send(msg: any): void;
}

export class UnauthorizedError extends Error {
  constructor(path: string) {
    super(`Unauthorized (401) calling ${path}. Configure a valid bridge bearer token.`);
    this.name = 'UnauthorizedError';
  }
}

let unauthorizedHandler: ((path: string) => void) | null = null;
export function setUnauthorizedHandler(fn: ((path: string) => void) | null): void {
  unauthorizedHandler = fn;
}

export class HttpClient implements ApiClient {
  private base = API_URL;
  private req(path: string, init?: RequestInit) {
    return apiFetch(path, init);
  }
  createTask(goal: string, model?: string, options?: any) {
    return this.req('/api/tasks', { method: 'POST', body: JSON.stringify({ goal, model, options }) });
  }
  getTask(id: string) { return this.req(`/api/tasks/${id}`); }
  cancelTask(id: string) { return this.req(`/api/tasks/${id}/cancel`, { method: 'POST' }); }
  cancelAll() { return this.req('/api/tasks/cancel_all', { method: 'POST' }); }
  getDag(id: string) { return this.req(`/api/tasks/${id}/dag`); }
  getResult(id: string) { return this.req(`/api/tasks/${id}/result`); }
  getOrg() { return this.req('/api/org'); }
  getAgent(id: string) { return this.req(`/api/agents/${id}`); }
  getAgentOutputs(id: string) { return this.req(`/api/agents/${id}/outputs`); }
  getBlackboard(runId?: string) { return this.req(`/api/blackboard?run_id=${encodeURIComponent(runId ?? '')}`); }
  getMetrics(runId?: string) { return this.req(`/api/metrics?run_id=${encodeURIComponent(runId ?? '')}`); }
  getModels() { return this.req('/api/models'); }
  getConfig() { return this.req('/api/config'); }
  patchConfig(patch: any) { return this.req('/api/config', { method: 'PATCH', body: JSON.stringify(patch) }); }
  getRuns() { return this.req('/api/runs'); }
  getEvents(runId: string, sinceSeq: number, limit: number) {
    return this.req(`/api/runs/${encodeURIComponent(runId)}/events?since_seq=${sinceSeq}&limit=${limit}`);
  }
  getSwarmEstimate(n: number, kind = 'deliberative') {
    return this.req(`/api/swarm/estimate?n=${n}&kind=${encodeURIComponent(kind)}`);
  }
  getDeliverables(runIdOrDir: string, mode?: 'run_id' | 'dir') {
    const param = mode ?? (/^run_[A-Za-z0-9_-]+$/.test(runIdOrDir) ? 'run_id' : 'dir');
    return this.req(`/api/deliverables?${param}=${encodeURIComponent(runIdOrDir)}`);
  }
  getAssuranceCase(runId: string) {
    return this.req(`/api/assurance/${encodeURIComponent(runId)}`);
  }
  sendDirective(runId: string, prompt: string, system?: string) {
    return this.req(`/api/runs/${encodeURIComponent(runId)}/directive`, {
      method: 'POST',
      body: JSON.stringify({ prompt, system }),
    });
  }
  editPlan(runId: string, edits: Record<string, unknown>) {
    return this.req(`/api/runs/${encodeURIComponent(runId)}/plan/edit`, {
      method: 'POST',
      body: JSON.stringify({ edits }),
    });
  }
  replan(runId: string, feedback: string) {
    return this.req(`/api/runs/${encodeURIComponent(runId)}/plan/replan`, {
      method: 'POST',
      body: JSON.stringify({ feedback }),
    });
  }
  selectPremortem(runId: string, selections: string[]) {
    return this.req(`/api/runs/${encodeURIComponent(runId)}/premortem/select`, {
      method: 'POST',
      body: JSON.stringify({ selections }),
    });
  }
  runControl(runId: string, action: 'merge_branch' | 'discard_branch', branch: string) {
    return this.req(`/api/runs/${encodeURIComponent(runId)}/control`, {
      method: 'POST',
      body: JSON.stringify({ action, branch }),
    });
  }
  getProvidersHealth() {
    return this.req('/api/providers/health');
  }
  profileProviders() {
    return this.req('/api/providers/profile', { method: 'POST' });
  }
  getTelemetry() {
    return this.req('/api/telemetry');
  }
  setTelemetryBudget(budgetCapUsd: number) {
    return this.req('/api/telemetry/budget', {
      method: 'POST',
      body: JSON.stringify({ budget_cap_usd: budgetCapUsd }),
    });
  }
  async health() {
    try {
      const r = await fetch(this.base + '/api/health');
      return r.ok;
    } catch {
      return false;
    }
  }
}

export class HttpStream implements EventStream {
  private ws: WebSocket | null = null;
  private onEvent: ((e: Envelope) => void) | null = null;
  private lastSeq = 0;
  private retry = 0;
  private closed = false;
  start(runId: string, sinceSeq: number, onEvent: (e: Envelope) => void) {
    this.onEvent = onEvent; this.lastSeq = sinceSeq; this.closed = false;
    this.connect(runId, sinceSeq);
  }
  private async connect(runId: string, sinceSeq: number, forceRefresh = false) {
    const token = await useAuthStore.getState().getIdToken(forceRefresh);
    if (this.closed) return;
    const tokenParam = token ? `&token=${encodeURIComponent(token)}` : '';
    const url = API_URL.replace(/^http/, 'ws') + `/ws/events?run_id=${encodeURIComponent(runId)}&since_seq=${sinceSeq}${tokenParam}`;
    this.ws = new WebSocket(url);
    this.ws.onopen = () => { this.retry = 0; this.send({ type: 'subscribe', run_id: runId }); };
    this.ws.onmessage = (m) => {
      try {
        const d = JSON.parse(m.data);
        if (d.type === 'heartbeat') return;
        if (d.type === 'error' && d.code === 403) {
          useStore.setState({ toast: `403 Forbidden: requires "${d.required ?? 'higher role'}" (role: ${d.role ?? 'unknown'})` });
          return;
        }
        if (d.seq != null) { if (d.seq <= this.lastSeq) return; this.lastSeq = d.seq; }
        this.onEvent?.(d as Envelope);
      } catch { /* ignore */ }
    };
    this.ws.onclose = (ev) => {
      if (this.closed) return;
      if (ev.code === 4403) {
        this.closed = true;
        useStore.setState({ toast: '403 Forbidden: no access to this run' });
        return;
      }
      const needRefresh = ev.code === 4401;
      this.retry = Math.min(this.retry + 1, 6);
      setTimeout(() => !this.closed && this.connect(runId, this.lastSeq, needRefresh), 300 * 2 ** this.retry);
    };
  }
  stop() { this.closed = true; this.ws?.close(); this.ws = null; }
  setSpeed(f: number) { this.send({ type: 'set_speed', factor: f }); }
  send(msg: any) { if (this.ws?.readyState === WebSocket.OPEN) this.ws.send(JSON.stringify(msg)); }
}
