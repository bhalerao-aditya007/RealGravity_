import { FormEvent, ReactNode, useEffect, useState } from 'react';
import { useAuthStore } from './authStore';
import { signInEmail, signInWithGoogle, signUpEmail, firebaseConfigured } from './firebase';
import { USE_MOCK } from '@/config/env';

export function AuthGate({ children }: { children: ReactNode }) {
  const status = useAuthStore((s) => s.status);
  const error = useAuthStore((s) => s.error);
  const init = useAuthStore((s) => s.init);

  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [isSignUp, setIsSignUp] = useState(false);
  const [localErr, setLocalErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => init(), [init]);

  if (USE_MOCK || status === 'authed') {
    return <>{children}</>;
  }

  if (status === 'loading') {
    return (
      <div className="h-screen w-screen flex items-center justify-center bg-paper text-ink">
        <div className="text-sm font-heading tracking-wide opacity-70">Verifying session…</div>
      </div>
    );
  }

  const onSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setLocalErr(null);
    setBusy(true);
    try {
      if (isSignUp) await signUpEmail(email.trim(), password);
      else await signInEmail(email.trim(), password);
    } catch (err: any) {
      setLocalErr(err?.message ?? 'Sign-in failed');
    } finally {
      setBusy(false);
    }
  };

  const onGoogle = async () => {
    setLocalErr(null);
    setBusy(true);
    try {
      await signInWithGoogle();
    } catch (err: any) {
      setLocalErr(err?.message ?? 'Google sign-in failed');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="h-screen w-screen flex items-center justify-center bg-paper p-4">
      <div className="w-full max-w-md rounded-2xl bg-white border border-ink/15 shadow-xl p-6 space-y-5">
        <div>
          <h1 className="font-heading font-bold text-xl text-ink">RealGravity Control Plane</h1>
          <p className="font-body text-xs text-ink/60 mt-1">
            Sign in with Firebase Auth to access runs, pull requests, and audit controls.
            RealGravity stores zero passwords; roles are enforced server-side.
          </p>
        </div>

        {(localErr || error) && (
          <div className="rounded-xl bg-red-50 border border-red-200 px-3 py-2 text-xs text-red-700">
            {localErr || error}
          </div>
        )}

        <button
          type="button"
          disabled={busy || !firebaseConfigured}
          onClick={onGoogle}
          className="w-full rounded-xl border border-ink/20 bg-white hover:bg-ink/5 disabled:opacity-50 px-4 py-2.5 text-sm font-heading font-semibold text-ink transition"
        >
          Continue with Google
        </button>

        <div className="flex items-center gap-2 text-[10px] uppercase tracking-wider text-ink/40">
          <div className="h-px flex-1 bg-ink/10" />
          or email
          <div className="h-px flex-1 bg-ink/10" />
        </div>

        <form onSubmit={onSubmit} className="space-y-3">
          <input
            type="email"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="you@example.com"
            className="w-full rounded-xl border border-ink/20 px-3 py-2 text-sm outline-none focus:border-ink/50"
          />
          <input
            type="password"
            required
            minLength={6}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder="Password"
            className="w-full rounded-xl border border-ink/20 px-3 py-2 text-sm outline-none focus:border-ink/50"
          />
          <button
            type="submit"
            disabled={busy || !firebaseConfigured}
            className="w-full rounded-xl px-4 py-2.5 text-sm font-heading font-semibold text-white disabled:opacity-50"
            style={{ background: 'var(--accent)' }}
          >
            {busy ? 'Signing in…' : isSignUp ? 'Create account' : 'Sign in'}
          </button>
        </form>

        <button
          type="button"
          onClick={() => setIsSignUp((v) => !v)}
          className="w-full text-center text-xs text-ink/60 hover:text-ink underline"
        >
          {isSignUp ? 'Already have an account? Sign in' : 'Need an account? Sign up'}
        </button>
      </div>
    </div>
  );
}
