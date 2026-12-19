import { create } from 'zustand';
import { onIdTokenChanged, User } from 'firebase/auth';
import { auth, firebaseConfigured, signOut as fbSignOut } from './firebase';
import { API_URL, USE_MOCK } from '@/config/env';

export type AppRole = 'developer' | 'reviewer' | 'admin';

export interface AuthState {
  status: 'loading' | 'anon' | 'authed';
  user: { uid: string; email: string | null; displayName: string | null } | null;
  role: AppRole | null;
  error: string | null;
  init(): () => void;
  getIdToken(forceRefresh?: boolean): Promise<string | null>;
  logout(): Promise<void>;
}

let _unsubscribe: (() => void) | null = null;

async function syncSession(fbUser: User): Promise<{ role: AppRole; displayName: string | null }> {
  const token = await fbUser.getIdToken();
  const r = await fetch(`${API_URL}/api/auth/session`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${token}`,
    },
  });
  if (!r.ok) {
    let msg = `Session sync failed (${r.status})`;
    try {
      const data = await r.json();
      if (data?.detail) msg = typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail);
    } catch { /* ignore */ }
    throw new Error(msg);
  }
  const data = await r.json();
  return { role: data.role as AppRole, displayName: data.display_name ?? fbUser.displayName ?? null };
}

export const useAuthStore = create<AuthState>((set) => ({
  status: USE_MOCK ? 'authed' : 'loading',
  user: USE_MOCK ? { uid: 'demo-local', email: 'demo@local', displayName: 'Local Simulation' } : null,
  role: USE_MOCK ? 'admin' : null,
  error: null,

  init() {
    if (USE_MOCK) return () => {};
    if (_unsubscribe) return _unsubscribe;
    if (!firebaseConfigured || !auth) {
      set({
        status: 'anon',
        user: null,
        role: null,
        error: 'Firebase not configured. Set VITE_FIREBASE_* in frontend/.env.local.',
      });
      return () => {};
    }
    _unsubscribe = onIdTokenChanged(auth, async (fbUser) => {
      if (!fbUser) {
        set({ status: 'anon', user: null, role: null, error: null });
        return;
      }
      try {
        const session = await syncSession(fbUser);
        set({
          status: 'authed',
          user: { uid: fbUser.uid, email: fbUser.email, displayName: session.displayName },
          role: session.role,
          error: null,
        });
      } catch (err: any) {
        set({ status: 'anon', user: null, role: null, error: err?.message ?? 'Auth session failed' });
      }
    });
    return () => {
      if (_unsubscribe) {
        _unsubscribe();
        _unsubscribe = null;
      }
    };
  },

  async getIdToken(forceRefresh = false) {
    if (USE_MOCK || !auth?.currentUser) return null;
    try {
      return await auth.currentUser.getIdToken(forceRefresh);
    } catch {
      return null;
    }
  },

  async logout() {
    await fbSignOut();
    set({ status: 'anon', user: null, role: null, error: null });
  },
}));
