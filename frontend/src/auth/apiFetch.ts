import { API_URL } from '@/config/env';
import { useAuthStore } from '@/auth/authStore';
import { useStore } from '@/state/store';
import { i18n } from '@/i18n';

export class ApiError extends Error {
  status: number;
  detail: any;
  constructor(status: number, message: string, detail?: any) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
  }
}

function showToast(msg: string) {
  useStore.setState({ toast: msg });
}

export async function apiFetch<T = any>(path: string, init?: RequestInit, _retried = false): Promise<T> {
  const token = await useAuthStore.getState().getIdToken(false);
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...(init?.headers as Record<string, string> | undefined),
  };
  if (token) headers.Authorization = `Bearer ${token}`;

  const r = await fetch(API_URL + path, { ...init, headers });

  if (r.status === 401 && !_retried) {
    const fresh = await useAuthStore.getState().getIdToken(true);
    if (fresh) {
      return apiFetch<T>(path, init, true);
    }
  }

  if (r.status === 403) {
    let body: any = null;
    try { body = await r.json(); } catch { /* ignore */ }
    const d = body?.detail ?? body ?? {};
    const required = d.required ?? 'higher permission';
    const role = d.role ?? useAuthStore.getState().role ?? 'unknown';
    showToast(i18n.t('errors:forbidden', { required, role }));
    throw new ApiError(403, `Forbidden: requires ${required} (role: ${role})`, d);
  }

  if (r.status === 429) {
    const retryAfter = r.headers.get('Retry-After') ?? '60';
    showToast(i18n.t('errors:rateLimit', { seconds: retryAfter }));
    throw new ApiError(429, `Rate limit exceeded. Retry after ${retryAfter}s.`, { retry_after: retryAfter });
  }

  if (!r.ok) {
    let body: any = null;
    try { body = await r.json(); } catch { /* ignore */ }
    const detail = body?.detail ?? body;
    const msg = typeof detail === 'string' && detail.trim() ? detail : `${path} -> ${r.status}`;
    throw new ApiError(r.status, msg, detail);
  }

  return r.json();
}
