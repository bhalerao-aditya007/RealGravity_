import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useStore } from '../state/store';
import { ConfirmDialog } from './ConfirmDialog';
import { Icon, I } from './Icons';
import { formatNumber } from '@/i18n/format';

interface PlanReviewProps {
  runId: string;
  onApprove: () => void;
  onReplan: (feedback: string) => void;
  onCancel: () => void;
}

export default function PlanReview({ runId, onApprove, onReplan, onCancel }: PlanReviewProps) {
  const { t } = useTranslation(['plan', 'common']);
  const planReview = useStore((s) => s.planReview) || {
    active: false, dag: null, planMd: '', teamSummary: '', estimate: { agents: 0, minutes: 0, cost: 0, departments: 0 },
  };
  const est = planReview.estimate || { agents: 0, minutes: 0, cost: 0, departments: 0 };

  const [feedback, setFeedback] = useState('');
  const [showFeedback, setShowFeedback] = useState(false);
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);

  const handleApprove = async () => {
    try {
      await fetch(import.meta.env.VITE_API_URL + `/api/runs/${runId}/plan/approve`, { method: 'POST' });
      onApprove();
    } catch (e) {
      console.error(e);
      onApprove();
    }
  };

  const handleReplanSubmit = async () => {
    try {
      await fetch(import.meta.env.VITE_API_URL + `/api/runs/${runId}/plan/replan`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ feedback }),
      });
      onReplan(feedback);
    } catch (e) {
      console.error(e);
      onReplan(feedback);
    }
  };

  const handleDeleteNode = (nodeId: string) => {
    const node = planReview.dag?.find((n: any) => n.id === nodeId);
    if (!node) return;
    const hasDependents = planReview.dag?.some((n: any) => n.deps?.includes(nodeId));
    if (hasDependents) {
      setConfirmDeleteId(nodeId);
    }
  };

  if (!planReview.active) return null;

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="plan-review-title"
      className="fixed inset-0 z-50 bg-black/75 backdrop-blur-sm flex flex-col p-2 sm:p-6"
    >
      <div className="bg-white text-gray-900 rounded-2xl shadow-2xl flex-1 flex flex-col overflow-hidden min-h-0">
        <div className="p-4 sm:p-5 border-b border-gray-200 flex justify-between items-start gap-3 bg-gray-50">
          <div className="min-w-0">
            <h1 id="plan-review-title" className="text-xl sm:text-2xl font-bold flex items-center gap-2">
              <Icon d={I.list} size={22} />
              <span>{t('plan:title')}</span>
            </h1>
            <p className="text-sm text-gray-600 mt-1">
              {t('plan:estimate', {
                agents: formatNumber(est.agents),
                minutes: formatNumber(est.minutes),
                cost: formatNumber(est.cost),
                departments: formatNumber(est.departments),
              })}
            </p>
          </div>
          <button
            type="button"
            onClick={onCancel}
            aria-label={t('common:actions.close')}
            className="min-h-[44px] min-w-[44px] flex items-center justify-center rounded-xl text-gray-600 hover:bg-gray-200"
          >
            <Icon d={I.x} size={20} />
          </button>
        </div>

        <div className="flex-1 flex flex-col md:flex-row overflow-y-auto md:overflow-hidden min-h-0">
          <section className="w-full md:w-1/2 md:border-r border-b md:border-b-0 border-gray-200 p-4 bg-gray-50 flex flex-col min-w-0">
            <h2 className="font-semibold text-gray-800 mb-3 text-base">{t('plan:dagHeading')}</h2>
            <div className="flex-1 bg-white rounded-xl border border-gray-200 md:overflow-auto p-3 space-y-2">
              {planReview.dag?.map((node: any) => (
                <div
                  key={node.id}
                  className="p-3 border rounded-lg shadow-sm flex justify-between items-center gap-2"
                  style={{ borderLeftColor: stringToColor(node.dept), borderLeftWidth: 4 }}
                >
                  <div className="min-w-0 flex-1">
                    <div lang="en" dir="auto" className="font-medium text-sm rg-wrap">{node.title}</div>
                    <div className="text-xs text-gray-600 rg-wrap">
                      {t('plan:deptAssignee', { dept: node.dept, assignee: node.assignee ?? '—' })}
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => handleDeleteNode(node.id)}
                    aria-label={t('plan:deleteTask', { id: node.id })}
                    className="min-h-[44px] min-w-[44px] flex items-center justify-center rounded-lg text-red-700 hover:bg-red-50 shrink-0"
                  >
                    <Icon d={I.trash} size={18} />
                  </button>
                </div>
              ))}
            </div>
          </section>

          <section className="w-full md:w-1/2 p-4 flex flex-col bg-white min-w-0">
            <h2 className="font-semibold text-gray-800 mb-3 text-base">{t('plan:detailsHeading')}</h2>
            <div className="flex-1 md:overflow-auto text-sm text-gray-800">
              {planReview.planMd ? (
                <>
                  <span className="inline-block text-xs text-gray-500 mb-1">{t('common:originalLanguage')}</span>
                  <pre lang="en" dir="auto" className="whitespace-pre-wrap font-sans rg-wrap leading-relaxed">
                    {planReview.planMd}
                  </pre>
                </>
              ) : (
                <p className="text-gray-600">{t('plan:emptyDetails')}</p>
              )}
            </div>
            <div className="mt-4 p-3 bg-gray-50 rounded-xl border border-gray-200 text-sm">
              <h3 className="font-semibold text-gray-700 mb-1">{t('plan:teamRoster')}</h3>
              <p lang="en" dir="auto" className="text-gray-700 rg-wrap">{planReview.teamSummary}</p>
            </div>
          </section>
        </div>

        <div className="sticky bottom-0 p-3 sm:p-4 border-t border-gray-200 bg-gray-50 rg-safe-bottom">
          {showFeedback ? (
            <div className="flex flex-col sm:flex-row gap-2">
              <label htmlFor="plan-feedback-input" className="sr-only">{t('plan:feedbackLabel')}</label>
              <input
                id="plan-feedback-input"
                autoFocus
                type="text"
                value={feedback}
                onChange={(e) => setFeedback(e.target.value)}
                placeholder={t('plan:feedbackPlaceholder')}
                className="flex-1 min-h-[44px] px-3 py-2 border border-gray-300 rounded-xl text-base"
              />
              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={handleReplanSubmit}
                  className="flex-1 sm:flex-none min-h-[44px] px-4 py-2 bg-blue-700 hover:bg-blue-800 text-white rounded-xl font-medium"
                >
                  {t('common:actions.submit')}
                </button>
                <button
                  type="button"
                  onClick={() => setShowFeedback(false)}
                  className="flex-1 sm:flex-none min-h-[44px] px-4 py-2 bg-gray-200 hover:bg-gray-300 text-gray-800 rounded-xl font-medium"
                >
                  {t('common:actions.cancel')}
                </button>
              </div>
            </div>
          ) : (
            <div className="flex flex-wrap justify-end gap-2">
              <button
                type="button"
                onClick={onCancel}
                className="min-h-[44px] px-4 py-2 bg-gray-200 hover:bg-gray-300 text-gray-900 rounded-xl font-medium text-sm"
              >
                {t('common:actions.cancel')}
              </button>
              <button
                type="button"
                onClick={() => setShowFeedback(true)}
                className="min-h-[44px] px-4 py-2 bg-blue-100 hover:bg-blue-200 text-blue-900 rounded-xl font-medium text-sm"
              >
                {t('plan:replan')}
              </button>
              <button
                type="button"
                onClick={handleApprove}
                className="min-h-[44px] px-5 py-2 bg-green-700 hover:bg-green-800 text-white rounded-xl font-semibold text-sm shadow-sm"
              >
                {t('plan:approveStart')}
              </button>
            </div>
          )}
        </div>
      </div>

      <ConfirmDialog
        open={confirmDeleteId !== null}
        title={t('plan:deleteConfirmTitle')}
        body={t('plan:deleteConfirmBody')}
        danger
        onConfirm={() => setConfirmDeleteId(null)}
        onCancel={() => setConfirmDeleteId(null)}
      />
    </div>
  );
}

function stringToColor(str: string) {
  let hash = 0;
  for (let i = 0; i < (str || '').length; i++) hash = (str || '').charCodeAt(i) + ((hash << 5) - hash);
  return `hsl(${Math.abs(hash) % 360}, 70%, 45%)`;
}
