import React, { useState } from 'react';
import { useStore } from '../state/store';
import { HttpClient } from '../api/client';

interface PreMortemCardProps {
  reasons: Array<{ id: number; reason: string; count: number; agentIds: string[]; severity: string }>;
  totalAgents: number;
  onSelect: (selectedIds: number[]) => void;
  onDismiss: () => void;
}

export default function PreMortemCard({ reasons, totalAgents, onSelect, onDismiss }: PreMortemCardProps) {
  const store = useStore() as any;
  const premortem = store.premortem || { phase: 'idle' };
  const phase = premortem.phase;
  
  const [selectedIds, setSelectedIds] = useState<number[]>([]);

  const toggleSelect = (id: number) => {
    setSelectedIds(prev => prev.includes(id) ? prev.filter(x => x !== id) : [...prev, id]);
  };

  const handleFix = async () => {
    try {
      onSelect(selectedIds);
    } catch (e) {
      console.error(e);
    }
  };

  if (phase === 'idle') return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm p-4 transition-all duration-300">
      <div className="w-full max-w-2xl bg-gray-900 border-2 border-red-900 rounded-xl shadow-2xl text-white overflow-hidden transform transition-all translate-y-0 opacity-100">
        
        {phase === 'generating' && (
          <div className="p-12 flex flex-col items-center justify-center text-center space-y-4">
             <div className="text-4xl animate-bounce">🤔</div>
             <h2 className="text-xl font-bold text-red-400">Swarm is imagining failure...</h2>
             <p className="text-gray-400">Agents are generating pessimistic outcomes.</p>
          </div>
        )}

        {phase === 'clustering' && (
          <div className="p-12 flex flex-col items-center justify-center text-center space-y-4">
             <div className="w-8 h-8 border-4 border-red-500 border-t-transparent rounded-full animate-spin"></div>
             <h2 className="text-xl font-bold text-red-400">Clustering similar failures...</h2>
          </div>
        )}

        {(phase === 'selecting' || phase === 'done') && (
          <>
            <div className="p-6 border-b border-red-900/50 bg-red-950/20">
              <h2 className="text-2xl font-bold text-red-500 flex items-center gap-2">⚠️ Why This Failed (in 3 months)</h2>
              <p className="text-red-200/70 mt-1">The swarm imagined failure. Here's what they found.</p>
            </div>
            
            <div className="max-h-[60vh] overflow-y-auto p-2">
              <div className="space-y-2">
                {[...reasons].sort((a,b) => b.count - a.count).map(r => (
                  <label key={r.id} className={`flex items-start gap-4 p-4 rounded-lg cursor-pointer transition-colors border ${selectedIds.includes(r.id) ? 'bg-red-900/40 border-red-500' : 'bg-gray-800 border-gray-700 hover:bg-gray-750'}`}>
                    <input 
                      type="checkbox" 
                      checked={selectedIds.includes(r.id)} 
                      onChange={() => toggleSelect(r.id)} 
                      className="mt-1 w-5 h-5 accent-red-500 rounded bg-gray-900 border-gray-600"
                    />
                    <div className="flex-1">
                      <div className="font-medium text-gray-100">{r.reason}</div>
                      <div className="flex items-center gap-3 mt-2">
                        <span className="text-xs bg-gray-900 px-2 py-1 rounded text-gray-300 flex items-center gap-1">
                          👥 {r.count} agents
                        </span>
                        <div className="flex-1 h-1.5 bg-gray-900 rounded-full overflow-hidden">
                           <div className="h-full bg-red-500 rounded-full" style={{ width: `${Math.min(100, (r.count/Math.max(1, totalAgents))*100)}%` }}></div>
                        </div>
                        <span className={`text-xs px-2 py-1 rounded uppercase tracking-wider font-bold ${
                          r.severity === 'critical' ? 'bg-red-500/20 text-red-400' : 
                          r.severity === 'high' ? 'bg-orange-500/20 text-orange-400' : 
                          'bg-yellow-500/20 text-yellow-400'
                        }`}>
                          {r.severity}
                        </span>
                      </div>
                    </div>
                  </label>
                ))}
              </div>
            </div>
            
            <div className="p-4 border-t border-gray-800 bg-gray-950 flex justify-between items-center">
              <button onClick={onDismiss} className="px-5 py-2 rounded text-gray-400 hover:text-white hover:bg-gray-800 transition-colors">
                Skip pre-mortem
              </button>
              <button 
                onClick={handleFix} 
                disabled={selectedIds.length === 0}
                className="px-6 py-2 bg-red-600 hover:bg-red-500 disabled:bg-gray-700 disabled:text-gray-500 text-white font-medium rounded shadow-lg transition-all"
              >
                Fix these in the plan
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
