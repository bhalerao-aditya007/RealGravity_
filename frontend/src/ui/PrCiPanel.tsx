import { useCallback, useEffect, useState } from 'react';
import { apiFetch } from '@/auth/apiFetch';
import { useAuthStore } from '@/auth/authStore';
import { useStore } from '@/state/store';

interface PrRunRec {
  run_id: string;
  repo: string;
  branch: string;
  base_branch: string;
  pr_number?: number | null;
  pr_url?: string | null;
  head_sha?: string | null;
  state: string;
  ci_round: number;
  updated_at: string;
}

interface CiRoundRec {
  run_id: string;
  round: number;
  head_sha: string;
  conclusion?: string | null;
  failure_fingerprint?: string | null;
  summary?: string | null;
  fix_commit_sha?: string | null;
}

export function PrCiPanel({ runId, onClose }: { runId: string; onClose?: () => void }) {
  const role = useAuthStore((s) => s.role);
  const runEvents = useStore((s) => s.runEvents);
  const [pr, setPr] = useState<PrRunRec | null>(null);
  const [rounds, setRounds] = useState<CiRoundRec[]>([]);
  const [ghStatus, setGhStatus] = useState<{ configured: boolean; auth_mode: string | null; repo: string | null; base_branch: string | null } | null>(null);
  const [repoInput, setRepoInput] = useState('');
  const [baseBranchInput, setBaseBranchInput] = useState('main');
  const [tokenInput, setTokenInput] = useState('');
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!runId || runId === 'local') return;
    try {
      const [data, st] = await Promise.all([
        apiFetch<{ pr: PrRunRec | null; ci_rounds: CiRoundRec[] }>(
          `/api/runs/${encodeURIComponent(runId)}/pr`,
        ),
        apiFetch<{ configured: boolean; auth_mode?: string | null; repo?: string | null; base_branch?: string | null }>(
          '/api/github/status',
        ).catch(() => null),
      ]);
      setPr(data.pr);
      setRounds(data.ci_rounds ?? []);
      if (st) {
        setGhStatus({
          configured: st.configured,
          auth_mode: st.auth_mode ?? null,
          repo: st.repo ?? null,
          base_branch: st.base_branch ?? 'main',
        });
        setRepoInput((prev) => prev || data.pr?.repo || st.repo || '');
        setBaseBranchInput((prev) => (prev && prev !== 'main') ? prev : (data.pr?.base_branch || st.base_branch || 'main'));
      }
    } catch (err: any) {
      setMsg(err?.message ?? 'Failed to load PR status');
    }
  }, [runId]);

  useEffect(() => {
    load();
  }, [load]);

  const canOpenPr = role === 'developer' || role === 'admin';
  const canMerge = role === 'reviewer' || role === 'admin';
  const canApprove = role === 'reviewer' || role === 'admin';

  const rateEvents = runEvents.filter((e) => e.type === 'github.rate_limited').slice(-5);
  const fixEvents = runEvents.filter((e) => e.type === 'ci.fix_round').slice(-5);

  const openPr = async () => {
    const trimmedRepo = repoInput.trim();
    const trimmedToken = tokenInput.trim();
    if (!trimmedRepo) {
      setMsg("Please enter the target GitHub repository (e.g. 'owner/repo' or full GitHub URL) before opening a PR.");
      return;
    }
    if (!trimmedToken && !ghStatus?.configured) {
      setMsg('Please paste a GitHub Personal Access Token (or configure GITHUB_TOKEN in bridge/.env).');
      return;
    }
    setBusy(true);
    setMsg(null);
    try {
      const payload: Record<string, string> = {
        repo: trimmedRepo,
        base_branch: baseBranchInput.trim() || 'main',
      };
      if (trimmedToken) payload.github_token = trimmedToken;
      await apiFetch(`/api/runs/${encodeURIComponent(runId)}/pr`, {
        method: 'POST',
        body: JSON.stringify(payload),
      });
      setMsg(`PR pipeline started for ${trimmedRepo} (${baseBranchInput.trim() || 'main'}).`);
      await load();
    } catch (err: any) {
      setMsg(err?.message ?? 'Failed to open PR');
    } finally {
      setBusy(false);
    }
  };

  const mergePr = async () => {
    setBusy(true);
    setMsg(null);
    try {
      const trimmedToken = tokenInput.trim();
      await apiFetch(`/api/runs/${encodeURIComponent(runId)}/pr/merge`, {
        method: 'POST',
        body: JSON.stringify(trimmedToken ? { github_token: trimmedToken } : {}),
      });
      setMsg('Pull request merged.');
      await load();
    } catch (err: any) {
      setMsg(err?.message ?? 'Merge refused');
    } finally {
      setBusy(false);
    }
  };

  const approvePlan = async () => {
    setBusy(true);
    setMsg(null);
    try {
      await apiFetch(`/api/runs/${encodeURIComponent(runId)}/plan/approve`, {
        method: 'POST',
        body: JSON.stringify({ approved: true }),
      });
      setMsg('Plan approved.');
    } catch (err: any) {
      setMsg(err?.message ?? 'Approval refused');
    } finally {
      setBusy(false);
    }
  };

  const badgeColor =
    pr?.state === 'CI_PASSED' || pr?.state === 'MERGED'
      ? 'bg-emerald-100 text-emerald-800 border-emerald-200'
      : pr?.state === 'CI_FAILED' || pr?.state === 'CI_STUCK' || pr?.state === 'ERROR'
        ? 'bg-red-100 text-red-800 border-red-200'
        : 'bg-amber-100 text-amber-800 border-amber-200';

  return (
    <div className="rounded-2xl bg-white border border-ink/15 shadow-lg p-4 space-y-3 text-xs">
      <div className="flex items-center justify-between">
        <div>
          <h3 className="font-heading font-bold text-sm text-ink">Pull Request & CI Loop</h3>
          <div className="text-[11px] text-ink/50 font-mono">{runId}</div>
        </div>
        <div className="flex items-center gap-2">
          <span className="rounded-full px-2 py-0.5 border border-ink/15 bg-ink/5 text-[10px] font-heading uppercase">
            role: {role ?? 'unknown'}
          </span>
          {onClose && (
            <button type="button" onClick={onClose} className="text-ink/50 hover:text-ink px-1">
              ✕
            </button>
          )}
        </div>
      </div>

      {msg && (
        <div className="rounded-lg bg-ink/5 border border-ink/10 px-2.5 py-1.5 text-[11px] text-ink">
          {msg}
        </div>
      )}

      {ghStatus && (
        <div
          className={`rounded-lg border px-2.5 py-1.5 text-[11px] ${
            ghStatus.configured
              ? 'bg-emerald-50 border-emerald-200 text-emerald-800'
              : 'bg-amber-50 border-amber-200 text-amber-800'
          }`}
        >
          {ghStatus.configured
            ? `GitHub connected (${ghStatus.auth_mode === 'app' ? 'GitHub App' : 'GITHUB_TOKEN'})`
            : 'GitHub token not set yet — add GITHUB_TOKEN (or GITHUB_APP_*) to bridge/.env.'}
        </div>
      )}

      <div className="space-y-2 rounded-xl bg-paper p-3 border border-ink/10">
        <div className="font-heading font-semibold text-[10px] uppercase text-ink/60">Target GitHub Repository & Token</div>
        <input
          type="text"
          value={repoInput}
          onChange={(e) => setRepoInput(e.target.value)}
          placeholder="owner/repo or https://github.com/owner/repo"
          className="w-full rounded-lg border border-ink/20 bg-white px-2.5 py-1.5 text-[11px] font-mono outline-none focus:border-ink/50"
        />
        <input
          type="password"
          value={tokenInput}
          onChange={(e) => setTokenInput(e.target.value)}
          autoComplete="off"
          placeholder={ghStatus?.configured ? 'GitHub token (optional — using .env default)' : 'GitHub token (ghp_... / github_pat_...)'}
          className="w-full rounded-lg border border-ink/20 bg-white px-2.5 py-1.5 text-[11px] font-mono outline-none focus:border-ink/50"
        />
        <div className="flex items-center gap-2">
          <span className="text-[10px] text-ink/60 whitespace-nowrap">Base branch:</span>
          <input
            type="text"
            value={baseBranchInput}
            onChange={(e) => setBaseBranchInput(e.target.value)}
            placeholder="main"
            className="flex-1 rounded-lg border border-ink/20 bg-white px-2 py-1 text-[11px] font-mono outline-none focus:border-ink/50"
          />
        </div>
        <div className="text-[10px] text-ink/50">
          Token is sent over the API for this PR request only — never saved to localStorage, database, or audit logs.
        </div>
      </div>

      {pr ? (
        <div className="space-y-2 rounded-xl bg-paper p-3 border border-ink/10">
          <div className="flex items-center justify-between gap-2">
            <span className={`rounded-full px-2 py-0.5 border text-[10px] font-semibold ${badgeColor}`}>
              {pr.state}
            </span>
            <span className="font-mono text-[11px] text-ink/60">{pr.branch}</span>
          </div>
          {pr.pr_url && (
            <a
              href={pr.pr_url}
              target="_blank"
              rel="noreferrer"
              className="block text-[11px] font-semibold underline text-indigo-700"
            >
              PR #{pr.pr_number} · {pr.repo}
            </a>
          )}
          {pr.head_sha && <div className="font-mono text-[10px] text-ink/50">head: {pr.head_sha.slice(0, 12)}</div>}
        </div>
      ) : (
        <div className="rounded-xl bg-paper p-3 text-ink/60 border border-ink/10">
          No pull request opened for this run yet.
        </div>
      )}

      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          disabled={busy}
          title={canOpenPr ? 'Push branch and open PR' : 'Requires developer or admin role (click to test 403)'}
          onClick={openPr}
          className={`rounded-lg px-3 py-1.5 font-heading font-semibold text-white ${canOpenPr ? '' : 'opacity-60'}`}
          style={{ background: 'var(--accent)' }}
        >
          Open PR
        </button>
        <button
          type="button"
          disabled={busy || (canMerge && pr?.state !== 'CI_PASSED')}
          title={canMerge ? 'Squash-merge verified PR (SHA-pinned)' : 'Requires reviewer or admin role (click to test 403)'}
          onClick={mergePr}
          className={`rounded-lg px-3 py-1.5 font-heading font-semibold border border-emerald-600 text-emerald-700 hover:bg-emerald-50 disabled:opacity-40`}
        >
          Merge PR
        </button>
        <button
          type="button"
          disabled={busy}
          title={canApprove ? 'Approve run plan' : 'Requires reviewer or admin role (click to test 403)'}
          onClick={approvePlan}
          className={`rounded-lg px-3 py-1.5 font-heading font-semibold border border-ink/20 text-ink hover:bg-ink/5 ${canApprove ? '' : 'opacity-60'}`}
        >
          Approve Plan
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={load}
          className="rounded-lg px-2.5 py-1.5 border border-ink/15 text-ink/70 hover:bg-ink/5"
        >
          Refresh
        </button>
      </div>

      {rounds.length > 0 && (
        <div className="space-y-1.5">
          <div className="font-heading font-semibold text-[11px] text-ink/70 uppercase">CI Rounds</div>
          {rounds.map((r) => (
            <div key={r.round} className="rounded-lg border border-ink/10 p-2 bg-paper space-y-0.5">
              <div className="flex justify-between font-mono text-[10px]">
                <span>Round {r.round} · {r.head_sha.slice(0, 8)}</span>
                <span className="font-semibold">{r.conclusion ?? 'pending'}</span>
              </div>
              {r.fix_commit_sha && (
                <div className="text-[10px] text-emerald-700 font-mono">fix commit: {r.fix_commit_sha.slice(0, 8)}</div>
              )}
              {r.summary && <pre className="text-[10px] whitespace-pre-wrap text-ink/70 max-h-20 overflow-auto">{r.summary}</pre>}
            </div>
          ))}
        </div>
      )}

      {fixEvents.length > 0 && (
        <div className="space-y-1">
          <div className="font-heading font-semibold text-[11px] text-ink/70 uppercase">Fix-Round Files</div>
          {fixEvents.map((e, i) => (
            <div key={i} className="text-[10px] font-mono text-ink/70">
              r{(e.payload as any)?.round}: {((e.payload as any)?.files ?? []).join(', ')}
            </div>
          ))}
        </div>
      )}

      {rateEvents.length > 0 && (
        <div className="rounded-lg bg-amber-50 border border-amber-200 p-2 space-y-0.5">
          <div className="font-heading font-semibold text-[10px] text-amber-800 uppercase">Rate-Limit Retries</div>
          {rateEvents.map((e, i) => (
            <div key={i} className="text-[10px] font-mono text-amber-800">
              attempt {(e.payload as any)?.attempt}: {(e.payload as any)?.reason} (wait {(e.payload as any)?.wait_s}s)
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
