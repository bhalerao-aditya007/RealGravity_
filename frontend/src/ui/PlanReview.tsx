import React, { useState } from 'react';
import { useStore } from '../state/store';
import { HttpClient } from '../api/client';

interface PlanReviewProps {
  runId: string;
  onApprove: () => void;
  onReplan: (feedback: string) => void;
  onCancel: () => void;
}

export default function PlanReview({ runId, onApprove, onReplan, onCancel }: PlanReviewProps) {
  const store = useStore() as any;
  const planReview = store.planReview || {
    active: false, dag: null, planMd: '', teamSummary: '', estimate: { agents: 0, minutes: 0, cost: 0, departments: 0 }
  };
  const est = planReview.estimate || { agents: 0, minutes: 0, cost: 0, departments: 0 };
  
  const [feedback, setFeedback] = useState('');
  const [showFeedback, setShowFeedback] = useState(false);
  
  const handleApprove = async () => {
    try {
      const client = new HttpClient();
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
        body: JSON.stringify({ feedback })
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
       if (!window.confirm(`This task has dependencies. Delete anyway and re-wire?`)) return;
    }
  };

  if (!planReview.active) return null;

  return (
    <div className="fixed inset-0 z-50 bg-black/80 backdrop-blur-sm flex flex-col p-6">
      <div className="bg-white text-gray-900 rounded-xl shadow-2xl flex-1 flex flex-col overflow-hidden">
        <div className="p-5 border-b border-gray-200 flex justify-between items-center bg-gray-50">
          <div>
            <h1 className="text-2xl font-bold flex items-center gap-2">📋 Review the Plan</h1>
            <p className="text-sm text-gray-500 mt-1">
              {est.agents} agents · ~{est.minutes} min · ${est.cost} · {est.departments} departments
            </p>
          </div>
          <button onClick={onCancel} className="text-gray-400 hover:text-gray-600">✕</button>
        </div>
        
        <div className="flex-1 flex overflow-hidden">
          <div className="w-1/2 border-r border-gray-200 p-4 bg-gray-50 flex flex-col">
            <h3 className="font-semibold text-gray-700 mb-3">Workflow (DAG)</h3>
            <div className="flex-1 bg-white rounded border border-gray-200 overflow-auto relative">
              <div className="p-4 space-y-2">
                {planReview.dag?.map((node: any) => (
                  <div key={node.id} className="p-3 border rounded shadow-sm flex justify-between items-center" style={{ borderLeftColor: stringToColor(node.dept), borderLeftWidth: 4 }}>
                    <div>
                      <div className="font-medium text-sm">{node.title}</div>
                      <div className="text-xs text-gray-500">Dept: {node.dept} | Assignee: {node.assignee}</div>
                    </div>
                    <button onClick={() => handleDeleteNode(node.id)} className="text-red-500 hover:text-red-700 px-2">🗑</button>
                  </div>
                ))}
              </div>
            </div>
          </div>
          <div className="w-1/2 p-4 flex flex-col bg-white">
            <h3 className="font-semibold text-gray-700 mb-3">Plan Details</h3>
            <div className="flex-1 overflow-auto prose prose-sm max-w-none text-gray-800">
              <pre className="whitespace-pre-wrap font-sans">{planReview.planMd || 'No plan details provided.'}</pre>
            </div>
            <div className="mt-4 p-3 bg-gray-50 rounded border border-gray-200 text-sm">
              <h4 className="font-semibold text-gray-600 mb-1">Team Roster</h4>
              <p className="text-gray-600">{planReview.teamSummary}</p>
            </div>
          </div>
        </div>
        
        <div className="p-5 border-t border-gray-200 bg-gray-50 flex items-center gap-3">
          {showFeedback ? (
            <div className="flex-1 flex gap-2">
              <input 
                autoFocus
                type="text" 
                value={feedback} 
                onChange={e => setFeedback(e.target.value)} 
                placeholder="What should the swarm change?" 
                className="flex-1 px-3 py-2 border rounded shadow-sm focus:ring-2 focus:ring-blue-500 outline-none"
              />
              <button onClick={handleReplanSubmit} className="px-4 py-2 bg-blue-600 hover:bg-blue-700 text-white rounded font-medium transition-colors">Submit</button>
              <button onClick={() => setShowFeedback(false)} className="px-4 py-2 bg-gray-200 hover:bg-gray-300 text-gray-700 rounded font-medium transition-colors">Cancel</button>
            </div>
          ) : (
            <>
              <div className="flex-1"></div>
              <button onClick={onCancel} className="px-5 py-2.5 bg-gray-200 hover:bg-gray-300 text-gray-800 rounded font-medium transition-colors">
                ❌ Cancel
              </button>
              <button onClick={() => setShowFeedback(true)} className="px-5 py-2.5 bg-blue-100 hover:bg-blue-200 text-blue-800 rounded font-medium transition-colors">
                🔄 Re-plan with feedback
              </button>
              <button onClick={handleApprove} className="px-6 py-2.5 bg-green-600 hover:bg-green-700 text-white rounded font-medium shadow-sm transition-colors">
                ✅ Approve and Start
              </button>
            </>
          )}
        </div>
      </div>
    </div>
  );
}

function stringToColor(str: string) {
  let hash = 0;
  for (let i = 0; i < (str || '').length; i++) hash = (str || '').charCodeAt(i) + ((hash << 5) - hash);
  return `hsl(${Math.abs(hash) % 360}, 70%, 50%)`;
}
