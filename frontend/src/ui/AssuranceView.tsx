import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { HttpClient, USE_MOCK } from '@/api/client';
import { useStore } from '@/state/store';

interface AssuranceClaim {
  id: string;
  statement: string;
  verified: boolean;
  evidence?: Record<string, unknown>;
}

interface AssuranceDefeater {
  id: string;
  kind: string;
  description: string;
}

interface ParsedAssuranceCase {
  run_id: string;
  goal: string;
  verdict: 'PASS' | 'FAIL';
  passed: boolean;
  claims: AssuranceClaim[];
  defeaters: AssuranceDefeater[];
  residual_risks: string[];
  metrics?: {
    verified_cells?: number;
    total_cells?: number;
    mean_mutation_score?: number | null;
    unresolved_high_objections?: number;
  };
  attestation_head_hash?: string;
  attestation_count?: number;
  public_key_b64?: string;
}

export function AssuranceView({ runId }: { runId?: string }) {
  const { t } = useTranslation('result');
  const ready = useStore((s) => (s as any).assuranceReady);
  const runEvents = useStore((s) => s.runEvents);
  const resolvedRunId = runId || ready?.run_id || runEvents[0]?.run_id || '';

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [signatureB64, setSignatureB64] = useState<string>('');
  const [parsed, setParsed] = useState<ParsedAssuranceCase | null>(null);

  useEffect(() => {
    if (!resolvedRunId || USE_MOCK) {
      setParsed(null);
      return;
    }
    let cancelled = false;
    setLoading(true);
    setError(null);
    new HttpClient()
      .getAssuranceCase(resolvedRunId)
      .then((rec) => {
        if (cancelled || !rec) return;
        setSignatureB64(String(rec.signature_b64 || ''));
        const obj = typeof rec.case_json === 'string' ? JSON.parse(rec.case_json) : rec.case;
        setParsed(obj);
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : t('assurance.none'));
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => { cancelled = true; };
  }, [resolvedRunId, ready, t]);

  if (USE_MOCK) {
    return (
      <div className="rounded-xl border border-dashed border-ink/25 p-6 text-center text-sm text-ink/75 font-body">
        {t('assurance.mockNotice')}
      </div>
    );
  }

  if (loading) {
    return <div role="status" className="py-10 text-center text-sm font-mono text-ink/70">{t('assurance.loading')}</div>;
  }

  if (error || !parsed) {
    return (
      <div className="rounded-xl border border-dashed border-ink/25 p-6 text-center text-sm text-ink/75 font-body rg-wrap">
        {error ? t('assurance.noneWithError', { error }) : t('assurance.none')}
      </div>
    );
  }

  return (
    <div className="space-y-5 text-sm font-body">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-ink/15 bg-white/80 p-4">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <span
              className={`px-2 py-0.5 rounded font-mono text-xs font-bold ${
                parsed.passed ? 'bg-[#2f9e6e]/15 text-[#1a5c40]' : 'bg-[#d9483b]/15 text-[#991b1b]'
              }`}
            >
              {parsed.verdict}
            </span>
            <span className="font-heading font-semibold text-base rg-wrap">
              {t('assurance.runLabel', { id: parsed.run_id })}
            </span>
          </div>
          <p className="text-xs text-ink/75 mt-1 font-mono rg-wrap">
            {t('assurance.attestations', {
              count: parsed.attestation_count ?? 0,
              head: String(parsed.attestation_head_hash || '').slice(0, 16),
            })}
          </p>
        </div>
        <div className="text-left sm:text-right text-xs font-mono text-ink/75">
          <div className="rg-wrap">{t('assurance.sigLabel', { sig: signatureB64.slice(0, 20) })}</div>
          {parsed.metrics?.mean_mutation_score != null && (
            <div>{t('assurance.mutationScore', { score: (parsed.metrics.mean_mutation_score * 100).toFixed(0) })}</div>
          )}
        </div>
      </div>

      <div>
        <h3 className="font-heading font-bold text-sm mb-2">
          {t('assurance.claimsTitle', {
            verified: parsed.claims.filter((c) => c.verified).length,
            total: parsed.claims.length,
          })}
        </h3>
        <div className="space-y-2">
          {parsed.claims.map((c) => (
            <div key={c.id} className="rounded-lg border border-ink/15 bg-white/75 p-3 flex flex-wrap items-start justify-between gap-3">
              <div className="min-w-0 flex-1">
                <div className="font-mono text-xs font-semibold">{c.id}</div>
                <div lang="en" dir="auto" className="text-xs text-ink/85 mt-0.5 rg-wrap">{c.statement}</div>
              </div>
              <span
                className={`shrink-0 px-2 py-0.5 rounded font-mono text-xs font-semibold ${
                  c.verified ? 'bg-[#2f9e6e]/15 text-[#1a5c40]' : 'bg-[#d9483b]/15 text-[#991b1b]'
                }`}
              >
                {c.verified ? t('assurance.claimVerified') : t('assurance.claimFailed')}
              </span>
            </div>
          ))}
        </div>
      </div>

      <div>
        <h3 className="font-heading font-bold text-sm mb-2">
          {t('assurance.defeatersTitle', { count: parsed.defeaters.length })}
        </h3>
        {parsed.defeaters.length === 0 ? (
          <p className="text-sm text-ink/75">{t('assurance.defeatersEmpty')}</p>
        ) : (
          <div className="space-y-2">
            {parsed.defeaters.map((d) => (
              <div key={d.id} className="rounded-lg border border-[#d9483b]/30 bg-[#d9483b]/5 p-3">
                <div className="font-mono text-xs font-semibold text-[#991b1b]">
                  {d.id} · {d.kind}
                </div>
                <div lang="en" dir="auto" className="text-xs text-ink/85 mt-0.5 rg-wrap">{d.description}</div>
              </div>
            ))}
          </div>
        )}
      </div>

      {parsed.residual_risks.length > 0 && (
        <div>
          <h3 className="font-heading font-bold text-sm mb-2">{t('assurance.residualTitle')}</h3>
          <ul lang="en" dir="auto" className="list-disc ml-5 space-y-1 text-xs text-ink/85">
            {parsed.residual_risks.map((r, i) => (
              <li key={i} className="rg-wrap">{r}</li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
