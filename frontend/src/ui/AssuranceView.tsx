import { useEffect, useState } from 'react';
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
        if (!cancelled) setError(err instanceof Error ? err.message : 'Unable to load assurance case');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => { cancelled = true; };
  }, [resolvedRunId, ready]);

  if (USE_MOCK) {
    return (
      <div className="rounded-xl border border-dashed border-ink/20 p-6 text-center text-xs text-ink/60 font-body">
        Cryptographic Assurance Cases and ed25519 attestations are generated only during LIVE runs (disabled in SIMULATION mode).
      </div>
    );
  }

  if (loading) {
    return <div className="py-10 text-center text-xs font-mono text-ink/50">Loading signed Assurance Case...</div>;
  }

  if (error || !parsed) {
    return (
      <div className="rounded-xl border border-dashed border-ink/20 p-6 text-center text-xs text-ink/60 font-body">
        {error ? `No signed assurance case available yet (${error}).` : 'No assurance case recorded for this run yet.'}
      </div>
    );
  }

  return (
    <div className="space-y-5 text-sm font-body">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-ink/12 bg-white/70 p-4">
        <div>
          <div className="flex items-center gap-2">
            <span
              className={`px-2 py-0.5 rounded font-mono text-xs font-bold ${
                parsed.passed ? 'bg-[#2f9e6e]/15 text-[#20714f]' : 'bg-[#d9483b]/15 text-[#a62d22]'
              }`}
            >
              {parsed.verdict}
            </span>
            <span className="font-heading font-semibold text-base">Run `{parsed.run_id}`</span>
          </div>
          <p className="text-xs text-ink/60 mt-1 font-mono">
            Attestations: {parsed.attestation_count ?? 0} chained steps · Head `{String(parsed.attestation_head_hash || '').slice(0, 16)}...`
          </p>
        </div>
        <div className="text-right text-[11px] font-mono text-ink/60">
          <div>Ed25519 Sig: `{signatureB64.slice(0, 20)}...`</div>
          {parsed.metrics?.mean_mutation_score != null && (
            <div>Mutation Score: {(parsed.metrics.mean_mutation_score * 100).toFixed(0)}%</div>
          )}
        </div>
      </div>

      <div>
        <h3 className="font-heading font-bold text-sm mb-2">
          Assurance Claims ({parsed.claims.filter((c) => c.verified).length}/{parsed.claims.length} verified)
        </h3>
        <div className="space-y-2">
          {parsed.claims.map((c) => (
            <div key={c.id} className="rounded-lg border border-ink/10 bg-white/60 p-3 flex items-start justify-between gap-3">
              <div>
                <div className="font-mono text-xs font-semibold">{c.id}</div>
                <div className="text-xs text-ink/80 mt-0.5">{c.statement}</div>
              </div>
              <span
                className={`shrink-0 px-2 py-0.5 rounded font-mono text-[10px] ${
                  c.verified ? 'bg-[#2f9e6e]/15 text-[#20714f]' : 'bg-[#d9483b]/15 text-[#a62d22]'
                }`}
              >
                {c.verified ? 'VERIFIED' : 'FAILED'}
              </span>
            </div>
          ))}
        </div>
      </div>

      <div>
        <h3 className="font-heading font-bold text-sm mb-2">Open Defeaters ({parsed.defeaters.length})</h3>
        {parsed.defeaters.length === 0 ? (
          <p className="text-xs text-ink/55">None — all checks passed and critical objections were resolved.</p>
        ) : (
          <div className="space-y-2">
            {parsed.defeaters.map((d) => (
              <div key={d.id} className="rounded-lg border border-[#d9483b]/25 bg-[#d9483b]/5 p-3">
                <div className="font-mono text-xs font-semibold text-[#a62d22]">
                  {d.id} · {d.kind}
                </div>
                <div className="text-xs text-ink/80 mt-0.5">{d.description}</div>
              </div>
            ))}
          </div>
        )}
      </div>

      {parsed.residual_risks.length > 0 && (
        <div>
          <h3 className="font-heading font-bold text-sm mb-2">Pre-Mortem Residual Risks</h3>
          <ul className="list-disc ml-5 space-y-1 text-xs text-ink/75">
            {parsed.residual_risks.map((r, i) => (
              <li key={i}>{r}</li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
