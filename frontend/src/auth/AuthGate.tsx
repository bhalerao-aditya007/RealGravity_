import { FormEvent, ReactNode, useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useAuthStore } from './authStore';
import { signInEmail, signInWithGoogle, signUpEmail, firebaseConfigured } from './firebase';
import { USE_MOCK } from '@/config/env';
import { LanguageSwitcher } from '@/ui/LanguageSwitcher';

export function AuthGate({ children }: { children: ReactNode }) {
  const { t } = useTranslation('common');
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
      <div className="min-h-[100dvh] w-full flex flex-col items-center justify-center gap-4 bg-paper text-ink p-4">
        <LanguageSwitcher compact />
        <div role="status" className="text-sm font-heading opacity-80">
          {t('auth.verifying')}
        </div>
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
      setLocalErr(err?.message ?? t('auth.signInFailed'));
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
      setLocalErr(err?.message ?? t('auth.googleFailed'));
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="min-h-[100dvh] w-full flex flex-col items-center justify-center bg-paper p-4">
      <div className="w-full max-w-md space-y-4">
        <div className="flex justify-center">
          <LanguageSwitcher />
        </div>
        <div className="w-full rounded-2xl bg-white border border-ink/15 shadow-xl p-5 sm:p-6 space-y-5">
          <div>
            <h1 className="font-heading font-bold text-xl text-ink">{t('auth.title')}</h1>
            <p className="font-body text-sm text-ink/75 mt-1 leading-relaxed">
              {t('auth.subtitle')}
            </p>
          </div>

          {(localErr || error) && (
            <div role="alert" className="rounded-xl bg-red-50 border border-red-200 px-3 py-2 text-sm text-red-800 rg-wrap">
              {localErr || error}
            </div>
          )}

          <button
            type="button"
            disabled={busy || !firebaseConfigured}
            onClick={onGoogle}
            className="w-full min-h-[44px] rounded-xl border border-ink/25 bg-white hover:bg-ink/5 disabled:opacity-50 px-4 py-2.5 text-sm font-heading font-semibold text-ink transition"
          >
            {t('auth.continueGoogle')}
          </button>

          <div className="flex items-center gap-2 text-xs text-ink/65">
            <div className="h-px flex-1 bg-ink/15" />
            <span>{t('auth.orEmail')}</span>
            <div className="h-px flex-1 bg-ink/15" />
          </div>

          <form onSubmit={onSubmit} className="space-y-3">
            <div className="space-y-1">
              <label htmlFor="auth-email" className="block text-sm font-medium text-ink">
                {t('auth.emailLabel')}
              </label>
              <input
                id="auth-email"
                type="email"
                required
                autoComplete="email"
                inputMode="email"
                enterKeyHint="next"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder={t('auth.emailPlaceholder')}
                className="w-full min-h-[44px] rounded-xl border border-ink/25 px-3 py-2 text-base focus:border-ink/60"
              />
            </div>
            <div className="space-y-1">
              <label htmlFor="auth-password" className="block text-sm font-medium text-ink">
                {t('auth.passwordLabel')}
              </label>
              <input
                id="auth-password"
                type="password"
                required
                minLength={6}
                autoComplete={isSignUp ? 'new-password' : 'current-password'}
                enterKeyHint="done"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder={t('auth.passwordPlaceholder')}
                className="w-full min-h-[44px] rounded-xl border border-ink/25 px-3 py-2 text-base focus:border-ink/60"
              />
            </div>
            <button
              type="submit"
              disabled={busy || !firebaseConfigured}
              className="w-full min-h-[44px] rounded-xl px-4 py-2.5 text-sm font-heading font-semibold text-white disabled:opacity-50"
              style={{ background: 'var(--accent)' }}
            >
              {busy ? t('auth.signingIn') : isSignUp ? t('actions.signUp') : t('actions.signIn')}
            </button>
          </form>

          <button
            type="button"
            onClick={() => setIsSignUp((v) => !v)}
            className="w-full min-h-[44px] text-center text-sm text-ink/75 hover:text-ink underline"
          >
            {isSignUp ? t('auth.haveAccount') : t('auth.needAccount')}
          </button>
        </div>
      </div>
    </main>
  );
}
