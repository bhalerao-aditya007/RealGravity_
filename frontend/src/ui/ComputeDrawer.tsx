import { useEffect, useState } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { useStore } from '@/state/store';
import { HttpClient } from '@/api/client';
import { USE_MOCK } from '@/config/env';
import { Icon, I } from './Icons';
import { deptStyle } from './deptUtils';

export function ComputeDrawer() {
  const open = useStore((s) => s.drawerOpen);
  const m = useStore((s) => s.metrics);
  const gate = useStore((s) => s.gate);
  const byRole = useStore((s) => s.llmByRole);
  const byModel = useStore((s) => s.llmByModel);
  const agents = useStore((s) => s.agents);
  const settings = useStore((s) => s.settings);
  const effort = useStore((s) => s.effortLogical);
  const departments = useStore((s) => s.departments);
  const [profiling, setProfiling] = useState(false);
  const [profileInfo, setProfileInfo] = useState<string>('');
  const [telemetry, setTelemetry] = useState<{ span_count: number; total_cost_usd: number; budget_cap_usd: number; budget_alert: boolean } | null>(null);

  useEffect(() => {
    if (!open || USE_MOCK) return;
    new HttpClient().getTelemetry()
      .then((t) => { if (t && typeof t.span_count === 'number') setTelemetry(t); })
      .catch(() => {});
  }, [open, m.llm_calls]);

  const handleProfile = async () => {
    setProfiling(true);
    try {
      const res = await new HttpClient().profileProviders();
      const healthy = (res?.buckets ?? []).filter((b: any) => b.state === 'healthy').length;
      setProfileInfo(`${healthy}/${(res?.buckets ?? []).length} lanes healthy`);
    } catch {
      setProfileInfo('profile unavailable');
    } finally {
      setProfiling(false);
    }
  };

  const total = m.llm_calls + m.tool_calls;
  const llmShare = total ? Math.round((m.llm_calls / total) * 100) : 0;
  const paidCost = ((m.tokens_in + m.tokens_out) / 1e6) * settings.pricePerM;
  const gaugeR = 26, circ = Math.PI * gaugeR; // half circle
  const deptIds = Object.keys(departments).length ? Object.keys(departments) : ['research', 'engineering', 'data', 'content'];

  return (
    <AnimatePresence>
      {open && (
        <motion.div initial={{ x: 340 }} animate={{ x: 0 }} exit={{ x: 340 }} transition={{ type: 'spring', damping: 26, stiffness: 240 }}
          className="absolute top-0 right-0 bottom-0 w-80 bg-paper/97 backdrop-blur border-l border-ink/10 z-30 p-4 space-y-5 overflow-y-auto">
          <div className="flex items-center justify-between">
            <h3 className="font-heading font-semibold flex items-center gap-2"><Icon d={I.chart} size={15} /> Compute & Cost</h3>
            <button onClick={() => useStore.setState({ drawerOpen: false })} className="text-ink/40 hover:text-ink"><Icon d={I.x} size={15} /></button>
          </div>

          <div className="grid grid-cols-2 gap-2">
            <Stat label="LLM calls" value={m.llm_calls} />
            <Stat label="Tool calls" value={m.tool_calls} />
            <Stat label="Tokens in" value={m.tokens_in} />
            <Stat label="Tokens out" value={m.tokens_out} />
          </div>

          <div>
            <div className="text-[10px] font-mono uppercase text-ink/45 mb-1">Concurrency gate</div>
            <div className="flex items-center gap-3">
              <svg width="70" height="42" viewBox="0 0 70 42">
                <path d={`M 8 36 A ${gaugeR} ${gaugeR} 0 0 1 62 36`} fill="none" stroke="#e8dfd0" strokeWidth="7" strokeLinecap="round" />
                <path d={`M 8 36 A ${gaugeR} ${gaugeR} 0 0 1 62 36`} fill="none"
                  stroke={gate.backoff_active ? '#d64545' : 'var(--accent)'} strokeWidth="7" strokeLinecap="round"
                  strokeDasharray={`${(Math.min(gate.in_flight, gate.limit) / gate.limit) * circ} ${circ}`} />
                <text x="35" y="34" textAnchor="middle" fontSize="13" fontFamily="JetBrains Mono" fill="#2B2B2E">
                  {gate.in_flight}/{gate.limit}
                </text>
              </svg>
              <div className="text-[11px] font-body text-ink/70 space-y-0.5">
                <div>queue <span className="font-mono tabular">{gate.queue_depth}</span></div>
                <div className={gate.backoff_active ? 'text-[#d64545]' : ''}>
                  {gate.backoff_active ? '429 backoff active' : 'no backoff'}
                </div>
              </div>
            </div>
          </div>

          {gate.by_provider && Object.keys(gate.by_provider).length > 0 && (
            <div>
              <div className="flex items-center justify-between mb-1.5">
                <div className="text-[10px] font-mono uppercase text-ink/45">Provider lanes</div>
                {!USE_MOCK && (
                  <button
                    onClick={handleProfile}
                    disabled={profiling}
                    className="text-[10px] font-mono px-1.5 py-0.5 rounded border border-ink/15 hover:bg-ink/5 disabled:opacity-50"
                  >
                    {profiling ? 'Probing…' : 'Profile'}
                  </button>
                )}
              </div>
              {profileInfo && <div className="text-[10px] font-mono text-ink/55 mb-1.5">{profileInfo}</div>}
              <div className="space-y-1.5">
                {Object.entries(gate.by_provider).map(([prov, st]) => {
                  const tpmPct = st.tpm ? Math.min(100, Math.round((st.tpm_used / st.tpm) * 100)) : Math.round((st.in_flight / Math.max(1, st.concurrency)) * 100);
                  return (
                    <div key={prov} className="rounded-lg border border-ink/10 p-2 bg-white/50">
                      <div className="flex items-center justify-between text-[11px] font-mono">
                        <span className="font-semibold">{prov}</span>
                        <span className={st.backoff_active ? 'text-[#d64545]' : 'text-ink/60'}>
                          {st.in_flight}/{st.concurrency} · q={st.queue_depth} · {Math.round(st.scale * 100)}%
                        </span>
                      </div>
                      <div className="h-1.5 rounded bg-ink/10 mt-1 overflow-hidden">
                        <div className="h-full transition-all" style={{ width: `${tpmPct}%`, background: st.backoff_active ? '#d64545' : 'var(--accent)' }} />
                      </div>
                      <div className="text-[9px] font-mono text-ink/45 mt-0.5 flex justify-between">
                        <span>{st.tpm ? `TPM ${st.tpm_used}/${Math.round(st.tpm)}` : `RPM ${Math.round(st.rpm)}`}</span>
                        <span>{st.daily_limit ? `daily ${st.daily_used}/${st.daily_limit}` : 'no daily cap'}</span>
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          <div>
            <div className="text-[10px] font-mono uppercase text-ink/45 mb-1">LLM vs tool work</div>
            <div className="h-3 rounded-full overflow-hidden flex">
              <div style={{ width: `${llmShare}%`, background: 'var(--accent)' }} />
              <div style={{ width: `${100 - llmShare}%`, background: '#2B2B2E22' }} />
            </div>
            <div className="text-[11px] font-body text-ink/60 mt-1">Only <b>{llmShare}%</b> of work used an LLM.</div>
          </div>

          <div>
            <div className="text-[10px] font-mono uppercase text-ink/45 mb-1">By role / model</div>
            <div className="space-y-1">
              {Object.entries(byRole).map(([r, c]) => <KV key={`r_${r}`} k={r} v={c} />)}
              {Object.entries(byModel).map(([mo, c]) => <KV key={`m_${mo}`} k={mo} v={c} dim />)}
            </div>
          </div>

          <div>
            <div className="text-[10px] font-mono uppercase text-ink/45 mb-1">Utilization by department</div>
            <div className="grid grid-cols-2 gap-2">
              {deptIds.map((d) => {
                const team = Object.values(agents).filter((a) => a.department === d);
                const avg = team.length ? team.reduce((s, a) => s + a.energy, 0) / team.length : 0;
                return (
                  <div key={d} className="rounded-lg border border-ink/10 p-2">
                    <div className="text-[10px] font-heading flex items-center gap-1">
                      <span className="w-2 h-2 rounded-full" style={{ background: deptStyle(d) }} />{departments[d]?.name ?? d}
                    </div>
                    <div className="h-1.5 rounded bg-ink/10 mt-1 overflow-hidden">
                      <div className="h-full" style={{ width: `${avg}%`, background: deptStyle(d) }} />
                    </div>
                    <div className="text-[9px] font-mono text-ink/40 mt-0.5">{team.length} agents · {Math.round(avg)}% energy</div>
                  </div>
                );
              })}
            </div>
          </div>

          <div className="rounded-xl border border-ink/10 p-3 space-y-2">
            <div className="font-mono text-sm">
              Estimated billed: <b>${telemetry && telemetry.total_cost_usd > 0 ? telemetry.total_cost_usd.toFixed(4) : '0.00'}</b>{' '}
              <span className="text-[10px] text-ink/50">(free-tier / open-weight)</span>
            </div>
            {((m as any).finops) && (
              <div className="text-[11px] font-mono text-ink/70 grid grid-cols-2 gap-1 pt-1 border-t border-ink/10">
                <span>Cache hits: {(m as any).finops.cache_hits ?? 0}</span>
                <span>Saved tok: {(m as any).finops.tokens_saved ?? 0}</span>
                <span>Routed: {(m as any).finops.complexity_routes ?? 0}</span>
                <span>Edge fb: {(m as any).finops.edge_fallbacks ?? 0}</span>
              </div>
            )}
            <label className="flex items-center gap-2 mt-2 text-[11px] font-body text-ink/60">
              <input type="checkbox" checked={settings.showPaidCost} onChange={(e) => useStore.setState({ settings: { ...settings, showPaidCost: e.target.checked } })} />
              show equivalent paid-API cost
            </label>
            {settings.showPaidCost && (
              <div className="mt-2 text-[11px] font-body text-ink/70 space-y-1">
                <div>≈ <span className="font-mono">${paidCost.toFixed(2)}</span> at ${settings.pricePerM}/1M tokens</div>
                <input type="range" min={0.1} max={5} step={0.1} value={settings.pricePerM}
                  onChange={(e) => useStore.setState({ settings: { ...settings, pricePerM: +e.target.value } })} className="w-full" />
              </div>
            )}
          </div>

          {telemetry && (
            <div className="rounded-xl border border-ink/10 p-2.5 bg-white/60 text-[11px] font-mono space-y-1">
              <div className="flex items-center justify-between text-ink/70">
                <span>OTel Spans: <b>{telemetry.span_count}</b></span>
                <span className={telemetry.budget_alert ? 'text-[#d64545] font-bold' : 'text-ink/60'}>
                  ${telemetry.total_cost_usd.toFixed(4)} / ${telemetry.budget_cap_usd.toFixed(2)}
                </span>
              </div>
              {telemetry.budget_alert && (
                <div className="text-[10px] text-[#d64545]">FinOps budget alert: ≥85% utilized</div>
              )}
            </div>
          )}

          {effort > 0 && (
            <div className="text-[11px] font-body text-ink/60">
              Organizational effort: <b className="font-mono">{Math.floor(effort / 3600)}h {Math.round((effort % 3600) / 60)}m</b>
            </div>
          )}
        </motion.div>
      )}
    </AnimatePresence>
  );
}

const Stat = ({ label, value }: { label: string; value: number }) => (
  <div className="rounded-xl border border-ink/10 bg-white/60 p-2.5">
    <div className="text-[9px] font-mono uppercase text-ink/45">{label}</div>
    <div className="font-mono text-lg tabular">{value.toLocaleString()}</div>
  </div>
);
const KV = ({ k, v, dim }: { k: string; v: number; dim?: boolean }) => (
  <div className={`flex justify-between text-[11px] font-mono ${dim ? 'text-ink/45' : 'text-ink/75'}`}>
    <span className="truncate mr-2">{k}</span><span className="tabular">{v}</span>
  </div>
);
