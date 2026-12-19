import { useCallback, useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { apiFetch } from '@/auth/apiFetch';
import { useAuthStore } from '@/auth/authStore';
import { useStore } from '@/state/store';
import { Icon, I } from './Icons';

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
  const { t } = useTranslation(['run', 'common']);
  const role = useAuthStore((s) => s.role);
  const runEvents = useStore((s) => s.runEvents);
  const [pr, setPr] = useState<PrRunRec | null>(null);
  const [rounds, setRounds] = useState<CiRoundRec[]>([]);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!runId || runId === 'local') return;
    try {
      const data = await apiFetch<{ pr: PrRunRec | null; ci_rounds: CiRoundRec[] }>(
        `/api/runs/${encodeURIComponent(runId)}/pr`,
      );
      setPr(data.pr);
      setRounds(data.ci_rounds ?? []);
    } catch (err: any) {
      setMsg(err?.message ?? t('run:pr.loadFailed'));
    }
  }, [runId, t]);

  useEffect(() => {
    load();
  }, [load]);

  const canOpenPr = role === 'developer' || role === 'admin';
  const canMerge = role === 'reviewer' || role === 'admin';
  const canApprove = role === 'reviewer' || role === 'admin';

  const rateEvents = runEvents.filter((e) => e.type === 'github.rate_limited').slice(-5);
  const fixEvents = runEvents.filter((e) => e.type === 'ci.fix_round').slice(-5);

  const openPr = async () => {
    setBusy(true);
    setMsg(null);
    try {
      await apiFetch(`/api/runs/${encodeURIComponent(runId)}/pr`, { method: 'POST' });
      setMsg(t('run:pr.startedMsg'));
      await load();
    } catch (err: any) {
      setMsg(err?.message ?? t('run:pr.openFailed'));
    } finally {
      setBusy(false);
    }
  };

  const mergePr = async () => {
    setBusy(true);
    setMsg(null);
    try {
      await apiFetch(`/api/runs/${encodeURIComponent(runId)}/pr/merge`, { method: 'POST' });
      setMsg(t('run:pr.mergedMsg'));
      await load();
    } catch (err: any) {
      setMsg(err?.message ?? t('run:pr.mergeRefused'));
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
      setMsg(t('run:pr.approvedMsg'));
    } catch (err: any) {
      setMsg(err?.message ?? t('run:pr.approveRefused'));
    } finally {
      setBusy(false);
    }
  };

  const badgeColor =
    pr?.state === 'CI_PASSED' || pr?.state === 'MERGED'
      ? 'bg-emerald-100 text-emerald-900 border-emerald-300'
      : pr?.state === 'CI_FAILED' || pr?.state === 'CI_STUCK' || pr?.state === 'ERROR'
        ? 'bg-red-100 text-red-900 border-red-300'
        : 'bg-amber-100 text-amber-900 border-amber-300';

  return (
    <div className="rounded-2xl bg-white border border-ink/20 shadow-xl p-4 space-y-3 text-sm max-h-[80dvh] overflow-y-auto">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <h3 className="font-heading font-bold text-base text-ink">{t('run:pr.title')}</h3>
          <div className="text-xs text-ink/70 font-mono rg-wrap">{runId}</div>
        </div>
        <div className="flex items-center gap-1 shrink-0">
          <span className="rounded-full px-2 py-0.5 border border-ink/20 bg-ink/5 text-xs font-heading">
            {t('run:pr.roleBadge', { role: role ?? '—' })}
          </span>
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

      {msg && (
        <div role="status" className="rounded-lg bg-ink/5 border border-ink/15 px-3 py-2 text-xs text-ink rg-wrap">
          {msg}
        </div>
      )}

      {pr ? (
        <div className="space-y-2 rounded-xl bg-paper p-3 border border-ink/15">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className={`rounded-full px-2 py-0.5 border text-xs font-semibold ${badgeColor}`}>
              {pr.state}
            </span>
            <span className="font-mono text-xs text-ink/75 rg-wrap">{pr.branch}</span>
          </div>
          {pr.pr_url && (
            <a
              href={pr.pr_url}
              target="_blank"
              rel="noreferrer"
              className="block text-xs font-semibold underline text-indigo-800 rg-wrap"
            >
              {t('run:pr.headLabel', { sha: `PR #${pr.pr_number} · ${pr.repo}` })}
            </a>
          )}
          {pr.head_sha && (
            <div className="font-mono text-xs text-ink/70">{t('run:pr.headLabel', { sha: pr.head_sha.slice(0, 12) })}</div>
          )}
        </div>
      ) : (
        <div className="rounded-xl bg-paper p-3 text-xs text-ink/75 border border-ink/15">
          {t('run:pr.noneYet')}
        </div>
      )}

      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          disabled={busy}
          title={canOpenPr ? t('run:pr.openPrTitle') : t('run:pr.needsDevRole')}
          onClick={openPr}
          className={`min-h-[44px] rounded-xl px-3 py-2 text-xs font-heading font-semibold text-white ${canOpenPr ? '' : 'opacity-65'}`}
          style={{ background: 'var(--accent)' }}
        >
          {t('run:pr.openPr')}
        </button>
        <button
          type="button"
          disabled={busy || (canMerge && pr?.state !== 'CI_PASSED')}
          title={canMerge ? t('run:pr.mergePrTitle') : t('run:pr.needsReviewerRole')}
          onClick={mergePr}
          className="min-h-[44px] rounded-xl px-3 py-2 text-xs font-heading font-semibold border border-emerald-700 text-emerald-800 hover:bg-emerald-50 disabled:opacity-45"
        >
          {t('run:pr.mergePr')}
        </button>
        <button
          type="button"
          disabled={busy}
          title={canApprove ? t('run:pr.approvePlanTitle') : t('run:pr.needsReviewerRole')}
          onClick={approvePlan}
          className={`min-h-[44px] rounded-xl px-3 py-2 text-xs font-heading font-semibold border border-ink/25 text-ink hover:bg-ink/5 ${canApprove ? '' : 'opacity-65'}`}
        >
          {t('run:pr.approvePlan')}
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={load}
          className="min-h-[44px] rounded-xl px-3 py-2 text-xs border border-ink/20 text-ink/80 hover:bg-ink/5"
        >
          {t('common:actions.refresh')}
        </button>
      </div>

      {rounds.length > 0 && (
        <div className="space-y-1.5">
          <div className="font-heading font-semibold text-xs text-ink/80">{t('run:pr.ciRounds')}</div>
          {rounds.map((r) => (
            <div key={r.round} className="rounded-lg border border-ink/15 p-2.5 bg-paper space-y-1">
              <div className="flex flex-wrap justify-between gap-1 font-mono text-xs">
                <span>{t('run:pr.roundLabel', { round: r.round, sha: r.head_sha.slice(0, 8) })}</span>
                <span className="font-semibold">{r.conclusion ?? t('run:pr.pending')}</span>
              </div>
              {r.fix_commit_sha && (
                <div className="text-xs text-emerald-800 font-mono">
                  {t('run:pr.fixCommit', { sha: r.fix_commit_sha.slice(0, 8) })}
                </div>
              )}
              {r.summary && (
                <pre lang="en" dir="auto" className="text-xs whitespace-pre-wrap text-ink/80 max-h-24 overflow-auto rg-wrap">
                  {r.summary}
                </pre>
              )}
            </div>
          ))}
        </div>
      )}

      {fixEvents.length > 0 && (
        <div className="space-y-1">
          <div className="font-heading font-semibold text-xs text-ink/80">{t('run:pr.fixRoundFiles')}</div>
          {fixEvents.map((e, i) => (
            <div key={i} className="text-xs font-mono text-ink/80 rg-wrap">
              r{(e.payload as any)?.round}: {((e.payload as any)?.files ?? []).join(', ')}
            </div>
          ))}
        </div>
      )}

      {rateEvents.length > 0 && (
        <div className="rounded-lg bg-amber-50 border border-amber-300 p-2.5 space-y-1">
          <div className="font-heading font-semibold text-xs text-amber-900">{t('run:pr.rateRetries')}</div>
          {rateEvents.map((e, i) => (
            <div key={i} className="text-xs font-mono text-amber-900 rg-wrap">
              #{(e.payload as any)?.attempt}: {(e.payload as any)?.reason} ({(e.payload as any)?.wait_s}s)
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
