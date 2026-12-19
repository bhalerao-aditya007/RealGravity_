import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useStore } from '../state/store';
import { Icon, I } from './Icons';
import { formatNumber } from '@/i18n/format';

interface PreMortemCardProps {
  reasons: Array<{ id: number; reason: string; count: number; agentIds: string[]; severity: string }>;
  totalAgents: number;
  onSelect: (selectedIds: number[]) => void;
  onDismiss: () => void;
}

export default function PreMortemCard({ reasons, totalAgents, onSelect, onDismiss }: PreMortemCardProps) {
  const { t } = useTranslation(['swarm', 'alerts']);
  const premortem = useStore((s) => s.premortem) || { phase: 'idle' };
  const phase = premortem.phase;
  const [selectedIds, setSelectedIds] = useState<number[]>([]);

  const toggleSelect = (id: number) => {
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };

  if (phase === 'idle') return null;

  const sevLabel = (sev: string) => {
    const key = sev.toLowerCase();
    if (key === 'critical') return t('alerts:risk.critical');
    if (key === 'high') return t('alerts:risk.high');
    if (key === 'medium') return t('alerts:risk.medium');
    return t('alerts:risk.low');
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="premortem-title"
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/65 backdrop-blur-sm p-3 sm:p-4"
    >
      <div className="w-full max-w-2xl bg-gray-900 border-2 border-red-800 rounded-2xl shadow-2xl text-white overflow-hidden max-h-[90dvh] flex flex-col">
        {phase === 'generating' && (
          <div className="p-8 sm:p-12 flex flex-col items-center justify-center text-center space-y-4">
            <Icon d={I.warn} size={40} className="text-red-400" />
            <h2 id="premortem-title" className="text-xl font-bold text-red-300">{t('swarm:premortem.imagining')}</h2>
            <p className="text-gray-300 text-sm">{t('swarm:premortem.imaginingBody')}</p>
          </div>
        )}

        {phase === 'clustering' && (
          <div className="p-8 sm:p-12 flex flex-col items-center justify-center text-center space-y-4">
            <div className="w-8 h-8 border-4 border-red-500 border-t-transparent rounded-full animate-spin" />
            <h2 id="premortem-title" className="text-xl font-bold text-red-300">{t('swarm:premortem.clustering')}</h2>
          </div>
        )}

        {(phase === 'selecting' || phase === 'done') && (
          <>
            <div className="p-4 sm:p-6 border-b border-red-900/60 bg-red-950/30">
              <h2 id="premortem-title" className="text-xl sm:text-2xl font-bold text-red-300 flex items-center gap-2">
                <Icon d={I.warn} size={22} />
                <span>{t('swarm:premortem.title')}</span>
              </h2>
              <p className="text-red-100/80 text-sm mt-1">{t('swarm:premortem.subtitle')}</p>
            </div>

            <div className="flex-1 overflow-y-auto p-3 space-y-2">
              {[...reasons].sort((a, b) => b.count - a.count).map((r) => (
                <label
                  key={r.id}
                  className={`flex items-start gap-3 p-3 sm:p-4 rounded-xl cursor-pointer transition-colors border min-h-[44px] ${
                    selectedIds.includes(r.id) ? 'bg-red-900/45 border-red-400' : 'bg-gray-800 border-gray-700 hover:border-gray-500'
                  }`}
                >
                  <input
                    type="checkbox"
                    checked={selectedIds.includes(r.id)}
                    onChange={() => toggleSelect(r.id)}
                    className="mt-1 w-5 h-5 accent-red-500 rounded shrink-0"
                  />
                  <div className="flex-1 min-w-0">
                    <div lang="en" dir="auto" className="font-medium text-sm text-gray-100 rg-wrap">{r.reason}</div>
                    <div className="flex flex-wrap items-center gap-2 mt-2">
                      <span className="text-xs bg-gray-900 px-2 py-1 rounded text-gray-200">
                        {t('swarm:premortem.agentsCount', { count: formatNumber(r.count) })}
                      </span>
                      <div className="flex-1 min-w-[60px] h-1.5 bg-gray-900 rounded-full overflow-hidden">
                        <div
                          className="h-full bg-red-500 rounded-full"
                          style={{ width: `${Math.min(100, (r.count / Math.max(1, totalAgents)) * 100)}%` }}
                        />
                      </div>
                      <span
                        className={`text-xs px-2 py-0.5 rounded font-bold ${
                          r.severity === 'critical'
                            ? 'bg-red-500/25 text-red-200'
                            : r.severity === 'high'
                            ? 'bg-orange-500/25 text-orange-200'
                            : 'bg-yellow-500/25 text-yellow-200'
                        }`}
                      >
                        {sevLabel(r.severity)}
                      </span>
                    </div>
                  </div>
                </label>
              ))}
            </div>

            <div className="p-3 sm:p-4 border-t border-gray-800 bg-gray-950 flex flex-wrap justify-between gap-2 rg-safe-bottom">
              <button
                type="button"
                onClick={onDismiss}
                className="min-h-[44px] px-4 py-2 rounded-xl text-gray-200 hover:bg-gray-800 text-sm"
              >
                {t('swarm:premortem.skip')}
              </button>
              <button
                type="button"
                onClick={() => onSelect(selectedIds)}
                disabled={selectedIds.length === 0}
                className="min-h-[44px] px-5 py-2 bg-red-700 hover:bg-red-600 disabled:bg-gray-700 disabled:text-gray-400 text-white text-sm font-semibold rounded-xl shadow-lg"
              >
                {t('swarm:premortem.fix')}
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
