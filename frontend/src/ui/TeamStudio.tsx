import React, { useState, useRef } from 'react';
import { useStore } from '../state/store';
import { saveTeamProfile, exportTeamProfile, importTeamProfile } from '../services/teamProfile';

interface TeamStudioProps {
  onClose: () => void;
}

export default function TeamStudio({ onClose }: TeamStudioProps) {
  const [tab, setTab] = useState<'Agents' | 'Theme' | 'Logo'>('Agents');
  const storeSet = useStore(s => s.set);
  
  const teamProfile = useStore(s => (s as any).teamProfile || {
    agentNames: {}, avatarTraits: {}, theme: 'dark', logoDataUrl: null
  });

  const updateProfile = (patch: any) => {
    const updated = { ...teamProfile, ...patch };
    storeSet({ teamProfile: updated } as any);
    saveTeamProfile(updated);
  };

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/50 backdrop-blur-sm" onClick={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="w-96 bg-gray-900 text-gray-100 h-full flex flex-col shadow-2xl border-l border-gray-800 animate-in slide-in-from-right">
        <div className="p-4 border-b border-gray-800 flex justify-between items-center">
          <h2 className="text-lg font-bold">Team Studio</h2>
          <button onClick={onClose} className="text-gray-400 hover:text-white">✕</button>
        </div>
        
        <div className="flex border-b border-gray-800">
          {['Agents', 'Theme', 'Logo'].map(t => (
            <button key={t} className={`flex-1 p-3 text-sm font-medium border-b-2 ${tab === t ? 'border-blue-500 text-blue-400' : 'border-transparent text-gray-500 hover:text-gray-300'}`} onClick={() => setTab(t as any)}>
              {t}
            </button>
          ))}
        </div>

        <div className="flex-1 overflow-y-auto p-4 space-y-4">
          {tab === 'Agents' && <AgentsTab profile={teamProfile} updateProfile={updateProfile} />}
          {tab === 'Theme' && <ThemeTab profile={teamProfile} updateProfile={updateProfile} />}
          {tab === 'Logo' && <LogoTab profile={teamProfile} updateProfile={updateProfile} />}
        </div>

        <div className="p-4 border-t border-gray-800 bg-gray-900 flex gap-2">
          <button className="flex-1 px-4 py-2 bg-gray-800 hover:bg-gray-700 rounded text-sm text-gray-300"
            onClick={() => {
              const dataStr = "data:text/json;charset=utf-8," + encodeURIComponent(exportTeamProfile(teamProfile));
              const a = document.createElement('a');
              a.href = dataStr;
              a.download = "team-profile.json";
              a.click();
            }}>
            Export Profile
          </button>
          <label className="flex-1 px-4 py-2 bg-blue-600 hover:bg-blue-500 rounded text-sm text-white text-center cursor-pointer">
            Import Profile
            <input type="file" accept=".json" className="hidden" onChange={(e) => {
              const file = e.target.files?.[0];
              if (!file) return;
              const reader = new FileReader();
              reader.onload = (ev) => {
                const res = importTeamProfile(ev.target?.result as string);
                if (res) updateProfile(res);
              };
              reader.readAsText(file);
            }} />
          </label>
        </div>
      </div>
    </div>
  );
}

function AgentsTab({ profile, updateProfile }: any) {
  const agents = useStore(s => Object.keys(s.agents || {}).length ? Object.values(s.agents) : Array.from({length: 5}).map((_,i)=>({id: `agent_${i}`, name: `Agent ${i}`})));
  
  return (
    <div className="space-y-4">
      {agents.map((a: any) => {
        const id = a.id || a;
        const name = profile.agentNames[id] || a.name || id;
        const traits = profile.avatarTraits[id] || { skin: '#ffccaa', hair: '#000000', clothing: '#336699' };
        
        return (
          <div key={id} className="p-3 bg-gray-800 rounded-lg space-y-3">
            <div>
              <label className="text-xs text-gray-400 block mb-1">Display Name</label>
              <input type="text" value={name} onChange={e => {
                updateProfile({ agentNames: { ...profile.agentNames, [id]: e.target.value } });
              }} className="w-full bg-gray-950 border border-gray-700 rounded px-2 py-1 text-sm focus:border-blue-500 outline-none" />
            </div>
            <div className="flex gap-2">
               <ColorPicker label="Skin" value={traits.skin} onChange={v => updateProfile({ avatarTraits: { ...profile.avatarTraits, [id]: { ...traits, skin: v } } })} />
               <ColorPicker label="Hair" value={traits.hair} onChange={v => updateProfile({ avatarTraits: { ...profile.avatarTraits, [id]: { ...traits, hair: v } } })} />
               <ColorPicker label="Cloth" value={traits.clothing} onChange={v => updateProfile({ avatarTraits: { ...profile.avatarTraits, [id]: { ...traits, clothing: v } } })} />
            </div>
            <button className="text-xs text-gray-500 hover:text-white" onClick={() => {
               const { [id]: _, ...newNames } = profile.agentNames;
               const { [id]: __, ...newTraits } = profile.avatarTraits;
               updateProfile({ agentNames: newNames, avatarTraits: newTraits });
            }}>Reset</button>
          </div>
        );
      })}
    </div>
  );
}

function ColorPicker({ label, value, onChange }: { label: string, value: string, onChange: (v: string) => void }) {
  return (
    <div className="flex flex-col items-center flex-1">
      <span className="text-[10px] text-gray-500 mb-1">{label}</span>
      <input type="color" value={value} onChange={e => onChange(e.target.value)} className="w-8 h-8 rounded cursor-pointer border-0 p-0 bg-transparent" />
    </div>
  );
}

function ThemeTab({ profile, updateProfile }: any) {
  const themes = [
    { id: 'light', label: 'Light', bg: 'bg-gray-100', text: 'text-gray-900' },
    { id: 'dark', label: 'Dark', bg: 'bg-gray-900', text: 'text-white' },
    { id: 'blueprint', label: 'Blueprint', bg: 'bg-blue-900', text: 'text-blue-100' },
    { id: 'warm', label: 'Warm', bg: 'bg-orange-50', text: 'text-orange-900' },
  ];
  return (
    <div className="grid grid-cols-2 gap-3">
      {themes.map(t => (
        <button key={t.id} onClick={() => updateProfile({ theme: t.id })}
          className={`h-24 rounded-lg flex items-center justify-center font-medium border-2 transition-all ${profile.theme === t.id ? 'border-blue-500 ring-4 ring-blue-500/20' : 'border-gray-700 hover:border-gray-500'} ${t.bg} ${t.text}`}>
          {t.label}
        </button>
      ))}
    </div>
  );
}

function LogoTab({ profile, updateProfile }: any) {
  const fileRef = useRef<HTMLInputElement>(null);
  
  const handleUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    if (!['image/png', 'image/jpeg'].includes(file.type)) {
      alert('Only PNG and JPG allowed');
      return;
    }
    if (file.size > 2 * 1024 * 1024) {
      alert('File too large (max 2MB)');
      return;
    }
    const reader = new FileReader();
    reader.onload = ev => {
      updateProfile({ logoDataUrl: ev.target?.result as string });
    };
    reader.readAsDataURL(file);
  };
  
  return (
    <div className="space-y-4">
      <div className="border-2 border-dashed border-gray-700 rounded-lg p-6 flex flex-col items-center text-center cursor-pointer hover:border-gray-500 transition-colors" onClick={() => fileRef.current?.click()}>
        <input type="file" ref={fileRef} accept="image/png, image/jpeg" className="hidden" onChange={handleUpload} />
        <span className="text-gray-400 text-sm mb-2">Click to upload logo (PNG/JPG, max 2MB)</span>
      </div>
      {profile.logoDataUrl && (
        <div className="bg-gray-800 p-4 rounded-lg flex flex-col items-center">
          <img src={profile.logoDataUrl} alt="Logo preview" className="max-h-32 object-contain mb-3" />
          <button className="text-sm text-red-400 hover:text-red-300" onClick={() => updateProfile({ logoDataUrl: null })}>Remove Logo</button>
        </div>
      )}
    </div>
  );
}
