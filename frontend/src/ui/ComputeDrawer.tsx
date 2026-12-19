import { useEffect, useState } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { useTranslation } from 'react-i18next';
import { useStore } from '@/state/store';
import { HttpClient } from '@/api/client';
import { USE_MOCK } from '@/config/env';
import { Icon, I } from './Icons';
import { deptStyle } from './deptUtils';
import { formatDurationCompact, formatNumber } from '@/i18n/format';

export function ComputeDrawer() {
  const { t } = useTranslation(['run', 'common']);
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
  const [telemetry, setTelemetry] = useState<{
    span_count: number; total_cost_usd: number; budget_cap_usd: number; budget_alert: boolean;
  } | null>(null);

  useEffect(() => {
    if (!open || USE_MOCK) return;
    new HttpClient().getTelemetry()
      .then((tl) => { if (tl && typeof tl.span_count === 'number') setTelemetry(tl); })
      .catch(() => {});
  }, [open, m.llm_calls]);

  const handleProfile = async () => {
    setProfiling(true);
    try {
      const res = await new HttpClient().profileProviders();
      const healthy = (res?.buckets ?? []).filter((b: any) => b.state === 'healthy').length;
      setProfileInfo(t('run:compute.profileHealthy', { healthy, total: (res?.buckets ?? []).length }));
    } catch {
      setProfileInfo(t('run:compute.profileUnavailable'));
    } finally {
      setProfiling(false);
    }
  };

  const total = m.llm_calls + m.tool_calls;
  const llmShare = total ? Math.round((m.llm_calls / total) * 100) : 0;
  const paidCost = ((m.tokens_in + m.tokens_out) / 1e6) * settings.pricePerM;
  const gaugeR = 26, circ = Math.PI * gaugeR;
  const deptIds = Object.keys(departments).length ? Object.keys(departments) : ['research', 'engineering', 'data', 'content'];

  return (
    <AnimatePresence>
      {open && (
        <motion.aside
          aria-label={t('run:compute.title')}
          initial={{ x: 340 }}
          animate={{ x: 0 }}
          exit={{ x: 340 }}
          transition={{ type: 'spring', damping: 26, stiffness: 240 }}
          className="fixed md:absolute top-0 right-0 bottom-0 w-full sm:w-80 bg-paper/98 backdrop-blur border-l border-ink/15 z-30 p-4 space-y-5 overflow-y-auto shadow-2xl"
        >
          <div className="flex items-center justify-between">
            <h3 className="font-heading font-semibold text-base flex items-center gap-2">
              <Icon d={I.chart} size={16} /> {t('run:compute.title')}
            </h3>
            <button
              type="button"
              onClick={() => useStore.setState({ drawerOpen: false })}
              aria-label={t('common:actions.close')}
              className="min-h-[44px] min-w-[44px] flex items-center justify-center rounded-lg text-ink/70 hover:bg-ink/5"
            >
              <Icon d={I.x} size={18} />
            </button>
          </div>

          <div className="grid grid-cols-2 gap-2">
            <Stat label={t('run:compute.llmCalls')} value={m.llm_calls} />
            <Stat label={t('run:compute.toolCalls')} value={m.tool_calls} />
            <Stat label={t('run:compute.tokensIn')} value={m.tokens_in} />
            <Stat label={t('run:compute.tokensOut')} value={m.tokens_out} />
          </div>

          <div>
            <div className="text-xs font-mono text-ink/70 mb-1">{t('run:compute.concurrencyGate')}</div>
            <div className="flex items-center gap-3">
              <svg width="70" height="42" viewBox="0 0 70 42" aria-hidden="true">
                <path d={`M 8 36 A ${gaugeR} ${gaugeR} 0 0 1 62 36`} fill="none" stroke="#e8dfd0" strokeWidth="7" strokeLinecap="round" />
                <path
                  d={`M 8 36 A ${gaugeR} ${gaugeR} 0 0 1 62 36`}
                  fill="none"
                  stroke={gate.backoff_active ? '#b91c1c' : 'var(--accent)'}
                  strokeWidth="7"
                  strokeLinecap="round"
                  strokeDasharray={`${(Math.min(gate.in_flight, gate.limit) / Math.max(1, gate.limit)) * circ} ${circ}`}
                />
                <text x="35" y="34" textAnchor="middle" fontSize="13" fontFamily="monospace" fill="#2B2B2E">
                  {gate.in_flight}/{gate.limit}
                </text>
              </svg>
              <div className="text-xs font-body text-ink/80 space-y-0.5">
                <div>{t('run:compute.queue', { count: gate.queue_depth })}</div>
                <div className={gate.backoff_active ? 'text-[#b91c1c] font-semibold' : ''}>
                  {gate.backoff_active ? t('run:compute.backoffActive') : t('run:compute.noBackoff')}
                </div>
              </div>
            </div>
          </div>

          {gate.by_provider && Object.keys(gate.by_provider).length > 0 && (
            <div>
              <div className="flex items-center justify-between mb-1.5">
                <div className="text-xs font-mono text-ink/70">{t('run:compute.providerLanes')}</div>
                {!USE_MOCK && (
                  <button
                    type="button"
                    onClick={handleProfile}
                    disabled={profiling}
                    className="min-h-[36px] text-xs font-mono px-2.5 py-1 rounded-lg border border-ink/20 hover:bg-ink/5 disabled:opacity-50"
                  >
                    {profiling ? t('run:compute.probing') : t('run:compute.profile')}
                  </button>
                )}
              </div>
              {profileInfo && <div className="text-xs font-mono text-ink/70 mb-1.5">{profileInfo}</div>}
              <div className="space-y-1.5">
                {Object.entries(gate.by_provider).map(([prov, st]) => {
                  const tpmPct = st.tpm
                    ? Math.min(100, Math.round((st.tpm_used / st.tpm) * 100))
                    : Math.round((st.in_flight / Math.max(1, st.concurrency)) * 100);
                  return (
                    <div key={prov} className="rounded-lg border border-ink/15 p-2 bg-white/70">
                      <div className="flex flex-wrap items-center justify-between text-xs font-mono gap-1">
                        <span className="font-semibold">{prov}</span>
                        <span className={st.backoff_active ? 'text-[#b91c1c]' : 'text-ink/75'}>
                          {st.in_flight}/{st.concurrency} · q={st.queue_depth} · {Math.round(st.scale * 100)}%
                        </span>
                      </div>
                      <div className="h-1.5 rounded bg-ink/10 mt-1 overflow-hidden">
                        <div className="h-full transition-all" style={{ width: `${tpmPct}%`, background: st.backoff_active ? '#b91c1c' : 'var(--accent)' }} />
                      </div>
                      <div className="text-[11px] font-mono text-ink/65 mt-0.5 flex flex-wrap justify-between gap-1">
                        <span>{st.tpm ? `TPM ${st.tpm_used}/${Math.round(st.tpm)}` : `RPM ${Math.round(st.rpm)}`}</span>
                        <span>{st.daily_limit ? `${st.daily_used}/${st.daily_limit}` : t('run:compute.noDailyCap')}</span>
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          <div>
            <div className="text-xs font-mono text-ink/70 mb-1">{t('run:compute.llmVsTool')}</div>
            <div className="h-3 rounded-full overflow-hidden flex">
              <div style={{ width: `${llmShare}%`, background: 'var(--accent)' }} />
              <div style={{ width: `${100 - llmShare}%`, background: '#2B2B2E22' }} />
            </div>
            <div className="text-xs font-body text-ink/80 mt-1">
              {t('run:compute.llmShareNote', { percent: formatNumber(llmShare) })}
            </div>
          </div>

          <div>
            <div className="text-xs font-mono text-ink/70 mb-1">{t('run:compute.byRoleModel')}</div>
            <div className="space-y-1">
              {Object.entries(byRole).map(([r, c]) => <KV key={`r_${r}`} k={r} v={c} />)}
              {Object.entries(byModel).map(([mo, c]) => <KV key={`m_${mo}`} k={mo} v={c} dim />)}
            </div>
          </div>

          <div>
            <div className="text-xs font-mono text-ink/70 mb-1">{t('run:compute.utilizationByDept')}</div>
            <div className="grid grid-cols-2 gap-2">
              {deptIds.map((d) => {
                const team = Object.values(agents).filter((a) => a.department === d);
                const avg = team.length ? team.reduce((s, a) => s + a.energy, 0) / team.length : 0;
                return (
                  <div key={d} className="rounded-lg border border-ink/15 p-2 bg-white/60">
                    <div className="text-xs font-heading flex items-center gap-1">
                      <span aria-hidden="true" className="w-2 h-2 rounded-full" style={{ background: deptStyle(d) }} />
                      <span className="truncate">{departments[d]?.name ?? d}</span>
                    </div>
                    <div className="h-1.5 rounded bg-ink/10 mt-1 overflow-hidden">
                      <div className="h-full" style={{ width: `${avg}%`, background: deptStyle(d) }} />
                    </div>
                    <div className="text-[11px] font-mono text-ink/70 mt-0.5">
                      {t('run:compute.deptAgentsEnergy', { count: team.length, energy: Math.round(avg) })}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          <div className="rounded-xl border border-ink/15 p-3 space-y-2 bg-white/70">
            <div className="font-mono text-sm">
              {t('run:compute.estimatedBilled')}{' '}
              <b>${telemetry && telemetry.total_cost_usd > 0 ? telemetry.total_cost_usd.toFixed(4) : '0.00'}</b>{' '}
              <span className="text-xs text-ink/70">{t('run:compute.freeTierNote')}</span>
            </div>
            {((m as any).finops) && (
              <div className="text-xs font-mono text-ink/75 grid grid-cols-2 gap-1 pt-1 border-t border-ink/10">
                <span>{t('run:compute.cacheHits', { count: (m as any).finops.cache_hits ?? 0 })}</span>
                <span>{t('run:compute.savedTok', { count: (m as any).finops.tokens_saved ?? 0 })}</span>
                <span>{t('run:compute.routed', { count: (m as any).finops.complexity_routes ?? 0 })}</span>
                <span>{t('run:compute.edgeFb', { count: (m as any).finops.edge_fallbacks ?? 0 })}</span>
              </div>
            )}
            <label className="flex items-center gap-2 mt-2 text-xs font-body text-ink/80 min-h-[36px] cursor-pointer">
              <input
                type="checkbox"
                className="w-4 h-4"
                checked={settings.showPaidCost}
                onChange={(e) => useStore.setState({ settings: { ...settings, showPaidCost: e.target.checked } })}
              />
              <span>{t('run:compute.showPaidCost')}</span>
            </label>
            {settings.showPaidCost && (
              <div className="mt-2 text-xs font-body text-ink/80 space-y-1">
                <div>
                  ≈ <span className="font-mono">${paidCost.toFixed(2)}</span>{' '}
                  {t('run:compute.paidCostRate', { price: settings.pricePerM })}
                </div>
                <input
                  type="range"
                  aria-label={t('run:compute.showPaidCost')}
                  min={0.1}
                  max={5}
                  step={0.1}
                  value={settings.pricePerM}
                  onChange={(e) => useStore.setState({ settings: { ...settings, pricePerM: +e.target.value } })}
                  className="w-full"
                />
              </div>
            )}
          </div>

          {telemetry && (
            <div className="rounded-xl border border-ink/15 p-2.5 bg-white/70 text-xs font-mono space-y-1">
              <div className="flex items-center justify-between text-ink/80">
                <span>{t('run:compute.otelSpans')} <b>{telemetry.span_count}</b></span>
                <span className={telemetry.budget_alert ? 'text-[#b91c1c] font-bold' : 'text-ink/75'}>
                  ${telemetry.total_cost_usd.toFixed(4)} / ${telemetry.budget_cap_usd.toFixed(2)}
                </span>
              </div>
              {telemetry.budget_alert && (
                <div className="text-xs text-[#b91c1c] font-semibold">{t('run:compute.budgetAlert')}</div>
              )}
            </div>
          )}

          {effort > 0 && (
            <div className="text-xs font-body text-ink/75">
              {t('run:compute.orgEffort')} <b className="font-mono">{formatDurationCompact(effort)}</b>
            </div>
          )}
        </motion.aside>
      )}
    </AnimatePresence>
  );
}

const Stat = ({ label, value }: { label: string; value: number }) => (
  <div className="rounded-xl border border-ink/15 bg-white/70 p-2.5">
    <div className="text-xs font-mono text-ink/70">{label}</div>
    <div className="font-mono text-lg tabular">{formatNumber(value)}</div>
  </div>
);
const KV = ({ k, v, dim }: { k: string; v: number; dim?: boolean }) => (
  <div className={`flex justify-between text-xs font-mono ${dim ? 'text-ink/65' : 'text-ink/85'}`}>
    <span className="truncate mr-2">{k}</span>
    <span className="tabular">{formatNumber(v)}</span>
  </div>
);
