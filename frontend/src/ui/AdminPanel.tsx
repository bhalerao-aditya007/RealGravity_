import { useCallback, useEffect, useState } from 'react';
import { apiFetch } from '@/auth/apiFetch';
import { AppRole, useAuthStore } from '@/auth/authStore';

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
  const role = useAuthStore((s) => s.role);
  const [users, setUsers] = useState<UserRow[]>([]);
  const [entries, setEntries] = useState<AuditRow[]>([]);
  const [actionFilter, setActionFilter] = useState('');
  const [verifyRes, setVerifyRes] = useState<{ ok: boolean; count: number; head_hash: string; broken_seq: number | null; error: string | null } | null>(null);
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
      setErr(e?.message ?? 'Failed to load admin data');
    }
  }, [actionFilter]);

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
      setErr(e?.message ?? 'Update failed');
    }
  };

  const runVerify = async () => {
    setErr(null);
    try {
      const res = await apiFetch('/api/audit/verify');
      setVerifyRes(res);
      await loadAll();
    } catch (e: any) {
      setErr(e?.message ?? 'Verification failed');
    }
  };

  if (role !== 'admin') {
    return (
      <div className="rounded-2xl bg-white border border-ink/15 shadow-lg p-4 text-xs space-y-2">
        <div className="flex justify-between items-center">
          <h3 className="font-heading font-bold text-sm">Admin & Audit</h3>
          {onClose && <button onClick={onClose}>✕</button>}
        </div>
        <div className="text-ink/60">Admin role required (current role: {role ?? 'unknown'}).</div>
      </div>
    );
  }

  return (
    <div className="rounded-2xl bg-white border border-ink/15 shadow-xl p-4 text-xs space-y-4 max-h-[80vh] overflow-auto">
      <div className="flex items-center justify-between">
        <h3 className="font-heading font-bold text-sm">Admin · Users & Audit Chain</h3>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={runVerify}
            className="rounded-lg px-3 py-1.5 font-heading font-semibold text-white"
            style={{ background: 'var(--accent)' }}
          >
            Verify chain
          </button>
          {onClose && <button type="button" onClick={onClose} className="px-1 text-ink/50 hover:text-ink">✕</button>}
        </div>
      </div>

      {err && <div className="rounded-lg bg-red-50 border border-red-200 px-2.5 py-1.5 text-red-700">{err}</div>}

      {verifyRes && (
        <div
          className={`rounded-xl border p-2.5 font-mono text-[11px] ${
            verifyRes.ok ? 'bg-emerald-50 border-emerald-200 text-emerald-800' : 'bg-red-50 border-red-200 text-red-800'
          }`}
        >
          ok={String(verifyRes.ok)} · count={verifyRes.count} · head={verifyRes.head_hash.slice(0, 16)}
          {verifyRes.broken_seq != null ? ` · broken_seq=${verifyRes.broken_seq}` : ''}
          {verifyRes.error ? ` · ${verifyRes.error}` : ''}
        </div>
      )}

      <div className="space-y-1.5">
        <div className="font-heading font-semibold text-[11px] uppercase text-ink/60">Users ({users.length})</div>
        <table className="w-full text-left border-collapse">
          <thead>
            <tr className="border-b border-ink/10 text-[10px] text-ink/50">
              <th className="py-1 pr-2">Email / UID</th>
              <th className="py-1 pr-2">Role</th>
              <th className="py-1">Status</th>
            </tr>
          </thead>
          <tbody>
            {users.map((u) => (
              <tr key={u.uid} className="border-b border-ink/5">
                <td className="py-1.5 pr-2 font-mono text-[11px]">{u.email ?? u.uid}</td>
                <td className="py-1.5 pr-2">
                  <select
                    value={u.role}
                    onChange={(e) => updateUser(u.uid, { role: e.target.value as AppRole })}
                    className="rounded border border-ink/20 px-1.5 py-0.5 text-[11px]"
                  >
                    <option value="developer">developer</option>
                    <option value="reviewer">reviewer</option>
                    <option value="admin">admin</option>
                  </select>
                </td>
                <td className="py-1.5">
                  <button
                    type="button"
                    onClick={() => updateUser(u.uid, { disabled: !Boolean(u.disabled) })}
                    className={`rounded px-2 py-0.5 text-[10px] border ${
                      u.disabled ? 'bg-red-50 border-red-200 text-red-700' : 'bg-emerald-50 border-emerald-200 text-emerald-700'
                    }`}
                  >
                    {u.disabled ? 'Disabled' : 'Active'}
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="space-y-1.5">
        <div className="flex items-center justify-between gap-2">
          <div className="font-heading font-semibold text-[11px] uppercase text-ink/60">Audit Log ({entries.length})</div>
          <input
            value={actionFilter}
            onChange={(e) => setActionFilter(e.target.value)}
            placeholder="filter action (e.g. authz.denied)"
            className="rounded-lg border border-ink/20 px-2 py-1 text-[11px] font-mono w-56"
          />
        </div>
        <div className="max-h-60 overflow-auto border border-ink/10 rounded-xl">
          <table className="w-full text-left border-collapse text-[10px] font-mono">
            <thead className="sticky top-0 bg-paper border-b border-ink/10 text-ink/60">
              <tr>
                <th className="p-1.5">#</th>
                <th className="p-1.5">Action</th>
                <th className="p-1.5">Actor</th>
                <th className="p-1.5">Outcome</th>
                <th className="p-1.5">Resource</th>
              </tr>
            </thead>
            <tbody>
              {entries.map((a) => (
                <tr key={a.seq} className="border-b border-ink/5">
                  <td className="p-1.5">{a.seq}</td>
                  <td className="p-1.5">{a.action}</td>
                  <td className="p-1.5">{a.role}:{a.actor_uid.slice(0, 8)}</td>
                  <td className={`p-1.5 ${a.outcome === 'denied' ? 'text-red-700 font-semibold' : ''}`}>{a.outcome}</td>
                  <td className="p-1.5 truncate max-w-[160px]">{a.resource}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
