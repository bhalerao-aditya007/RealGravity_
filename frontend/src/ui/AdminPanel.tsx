import { useCallback, useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { apiFetch } from '@/auth/apiFetch';
import { AppRole, useAuthStore } from '@/auth/authStore';
import { Icon, I } from './Icons';

interface UserRow {
  uid: string;
  email: string | null;
  display_name: string | null;
  role: AppRole;
  disabled: number | boolean;
  last_login_at: string | null;
}

interface AuditRow {
  seq: number;
  ts: string;
  actor_uid: string;
  role: string;
  action: string;
  resource: string;
  run_id: string | null;
  outcome: string;
  entry_hash: string;
}

export function AdminPanel({ onClose }: { onClose?: () => void }) {
  const { t } = useTranslation(['run', 'common']);
  const role = useAuthStore((s) => s.role);
  const [users, setUsers] = useState<UserRow[]>([]);
  const [entries, setEntries] = useState<AuditRow[]>([]);
  const [actionFilter, setActionFilter] = useState('');
  const [verifyRes, setVerifyRes] = useState<{
    ok: boolean; count: number; head_hash: string; broken_seq: number | null; error: string | null;
  } | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const loadAll = useCallback(async () => {
    setErr(null);
    try {
      const [uRes, aRes] = await Promise.all([
        apiFetch<{ users: UserRow[] }>('/api/admin/users'),
        apiFetch<{ entries: AuditRow[] }>(
          `/api/audit?limit=100${actionFilter ? `&action=${encodeURIComponent(actionFilter)}` : ''}`,
        ),
      ]);
      setUsers(uRes.users ?? []);
      setEntries(aRes.entries ?? []);
    } catch (e: any) {
      setErr(e?.message ?? t('run:admin.loadFailed'));
    }
  }, [actionFilter, t]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const updateUser = async (uid: string, patch: { role?: AppRole; disabled?: boolean }) => {
    setErr(null);
    try {
      await apiFetch(`/api/admin/users/${encodeURIComponent(uid)}`, {
        method: 'PATCH',
        body: JSON.stringify(patch),
      });
      await loadAll();
    } catch (e: any) {
      setErr(e?.message ?? t('run:admin.updateFailed'));
    }
  };

  const runVerify = async () => {
    setErr(null);
    try {
      const res = await apiFetch('/api/audit/verify');
      setVerifyRes(res);
      await loadAll();
    } catch (e: any) {
      setErr(e?.message ?? t('run:admin.verifyFailed'));
    }
  };

  if (role !== 'admin') {
    return (
      <div className="rounded-2xl bg-white border border-ink/20 shadow-lg p-4 text-sm space-y-2">
        <div className="flex justify-between items-center gap-2">
          <h3 className="font-heading font-bold text-base">{t('run:admin.shortTitle')}</h3>
          {onClose && (
            <button
              type="button"
              onClick={onClose}
              aria-label={t('common:actions.close')}
              className="min-h-[44px] min-w-[44px] flex items-center justify-center rounded-lg hover:bg-ink/5"
            >
              <Icon d={I.x} size={18} />
            </button>
          )}
        </div>
        <div className="text-ink/75">{t('run:admin.roleRequired', { role: role ?? '—' })}</div>
      </div>
    );
  }

  return (
    <div className="rounded-2xl bg-white border border-ink/20 shadow-xl p-4 text-sm space-y-4 max-h-[80dvh] overflow-y-auto">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="font-heading font-bold text-base">{t('run:admin.title')}</h3>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={runVerify}
            className="min-h-[44px] rounded-xl px-3 py-2 text-xs font-heading font-semibold text-white"
            style={{ background: 'var(--accent)' }}
          >
            {t('run:admin.verifyChain')}
          </button>
          {onClose && (
            <button
              type="button"
              onClick={onClose}
              aria-label={t('common:actions.close')}
              className="min-h-[44px] min-w-[44px] flex items-center justify-center rounded-lg text-ink/70 hover:bg-ink/5"
            >
              <Icon d={I.x} size={18} />
            </button>
          )}
        </div>
      </div>

      {err && (
        <div role="alert" className="rounded-lg bg-red-50 border border-red-200 px-3 py-2 text-xs text-red-800 rg-wrap">
          {err}
        </div>
      )}

      {verifyRes && (
        <div
          className={`rounded-xl border p-2.5 font-mono text-xs rg-wrap ${
            verifyRes.ok ? 'bg-emerald-50 border-emerald-300 text-emerald-900' : 'bg-red-50 border-red-300 text-red-900'
          }`}
        >
          ok={String(verifyRes.ok)} · count={verifyRes.count} · head={verifyRes.head_hash.slice(0, 16)}
          {verifyRes.broken_seq != null ? ` · broken_seq=${verifyRes.broken_seq}` : ''}
          {verifyRes.error ? ` · ${verifyRes.error}` : ''}
        </div>
      )}

      <div className="space-y-2">
        <div className="font-heading font-semibold text-xs text-ink/80">
          {t('run:admin.users', { count: users.length })}
        </div>

        {/* Mobile stacked cards (< 768px) */}
        <div className="md:hidden space-y-2">
          {users.map((u) => (
            <div key={u.uid} className="rounded-xl border border-ink/15 p-3 space-y-2 bg-paper">
              <div className="font-mono text-xs rg-wrap">{u.email ?? u.uid}</div>
              <div className="flex flex-wrap items-center gap-2">
                <select
                  aria-label={t('run:admin.role')}
                  value={u.role}
                  onChange={(e) => updateUser(u.uid, { role: e.target.value as AppRole })}
                  className="min-h-[44px] rounded-lg border border-ink/25 px-2 py-1 text-sm"
                >
                  <option value="developer">developer</option>
                  <option value="reviewer">reviewer</option>
                  <option value="admin">admin</option>
                </select>
                <button
                  type="button"
                  onClick={() => updateUser(u.uid, { disabled: !Boolean(u.disabled) })}
                  className={`min-h-[44px] rounded-lg px-3 py-1 text-xs font-semibold border ${
                    u.disabled ? 'bg-red-50 border-red-300 text-red-800' : 'bg-emerald-50 border-emerald-300 text-emerald-900'
                  }`}
                >
                  {u.disabled ? t('run:admin.disabled') : t('run:admin.active')}
                </button>
              </div>
            </div>
          ))}
        </div>

        {/* Desktop table (>= 768px) */}
        <div className="hidden md:block overflow-x-auto" tabIndex={0} aria-label={t('run:admin.users', { count: users.length })}>
          <table className="w-full text-left border-collapse">
            <thead>
              <tr className="border-b border-ink/15 text-xs text-ink/70">
                <th className="py-1.5 pr-2">{t('run:admin.emailUid')}</th>
                <th className="py-1.5 pr-2">{t('run:admin.role')}</th>
                <th className="py-1.5">{t('run:admin.status')}</th>
              </tr>
            </thead>
            <tbody>
              {users.map((u) => (
                <tr key={u.uid} className="border-b border-ink/10">
                  <td className="py-2 pr-2 font-mono text-xs">{u.email ?? u.uid}</td>
                  <td className="py-2 pr-2">
                    <select
                      aria-label={t('run:admin.role')}
                      value={u.role}
                      onChange={(e) => updateUser(u.uid, { role: e.target.value as AppRole })}
                      className="rounded border border-ink/25 px-1.5 py-1 text-xs"
                    >
                      <option value="developer">developer</option>
                      <option value="reviewer">reviewer</option>
                      <option value="admin">admin</option>
                    </select>
                  </td>
                  <td className="py-2">
                    <button
                      type="button"
                      onClick={() => updateUser(u.uid, { disabled: !Boolean(u.disabled) })}
                      className={`rounded px-2 py-1 text-xs border ${
                        u.disabled ? 'bg-red-50 border-red-300 text-red-800' : 'bg-emerald-50 border-emerald-300 text-emerald-900'
                      }`}
                    >
                      {u.disabled ? t('run:admin.disabled') : t('run:admin.active')}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div className="space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="font-heading font-semibold text-xs text-ink/80">
            {t('run:admin.auditLog', { count: entries.length })}
          </div>
          <label htmlFor="admin-action-filter" className="sr-only">{t('run:admin.filterAction')}</label>
          <input
            id="admin-action-filter"
            value={actionFilter}
            onChange={(e) => setActionFilter(e.target.value)}
            placeholder={t('run:admin.filterAction')}
            className="min-h-[44px] rounded-lg border border-ink/25 px-3 py-1.5 text-sm font-mono w-full sm:w-56"
          />
        </div>

        {/* Mobile stacked cards */}
        <div className="md:hidden space-y-2 max-h-60 overflow-y-auto">
          {entries.map((a) => (
            <div key={a.seq} className="rounded-lg border border-ink/15 p-2.5 text-xs font-mono bg-paper space-y-0.5 rg-wrap">
              <div className="flex justify-between gap-2">
                <span className="font-bold">#{a.seq} {a.action}</span>
                <span className={a.outcome === 'denied' ? 'text-red-800 font-semibold' : ''}>{a.outcome}</span>
              </div>
              <div className="text-ink/70">{a.role}:{a.actor_uid.slice(0, 8)}</div>
              <div className="text-ink/80">{a.resource}</div>
            </div>
          ))}
        </div>

        {/* Desktop scrollable table */}
        <div className="hidden md:block max-h-60 overflow-auto border border-ink/15 rounded-xl" tabIndex={0}>
          <table className="w-full text-left border-collapse text-xs font-mono">
            <thead className="sticky top-0 bg-paper border-b border-ink/15 text-ink/75">
              <tr>
                <th className="p-2">#</th>
                <th className="p-2">{t('run:admin.colAction')}</th>
                <th className="p-2">{t('run:admin.colActor')}</th>
                <th className="p-2">{t('run:admin.colOutcome')}</th>
                <th className="p-2">{t('run:admin.colResource')}</th>
              </tr>
            </thead>
            <tbody>
              {entries.map((a) => (
                <tr key={a.seq} className="border-b border-ink/10">
                  <td className="p-2">{a.seq}</td>
                  <td className="p-2">{a.action}</td>
                  <td className="p-2">{a.role}:{a.actor_uid.slice(0, 8)}</td>
                  <td className={`p-2 ${a.outcome === 'denied' ? 'text-red-800 font-semibold' : ''}`}>{a.outcome}</td>
                  <td className="p-2 truncate max-w-[160px]">{a.resource}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
