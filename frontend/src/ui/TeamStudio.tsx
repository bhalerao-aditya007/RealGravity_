import React, { useState, useRef } from 'react';
import { useTranslation } from 'react-i18next';
import { useStore } from '../state/store';
import { saveTeamProfile, exportTeamProfile, importTeamProfile } from '../services/teamProfile';
import { ConfirmDialog } from './ConfirmDialog';
import { Icon, I } from './Icons';

interface TeamStudioProps {
  onClose: () => void;
}

export default function TeamStudio({ onClose }: TeamStudioProps) {
  const { t } = useTranslation(['settings', 'common']);
  const [tab, setTab] = useState<'agents' | 'theme' | 'logo'>('agents');
  const storeSet = useStore((s) => s.set);

  const teamProfile = useStore((s) => (s as any).teamProfile || {
    agentNames: {}, avatarTraits: {}, theme: 'dark', logoDataUrl: null,
  });

  const updateProfile = (patch: any) => {
    const updated = { ...teamProfile, ...patch };
    storeSet({ teamProfile: updated } as any);
    saveTeamProfile(updated);
  };

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-black/50 backdrop-blur-sm"
      onClick={(e) => { if (e.target === e.currentTarget) onClose(); }}
    >
      <div className="w-full sm:w-96 bg-gray-900 text-gray-100 h-full flex flex-col shadow-2xl border-l border-gray-800">
        <div className="p-4 border-b border-gray-800 flex justify-between items-center">
          <h2 className="text-lg font-bold">{t('settings:teamStudio.title')}</h2>
          <button
            type="button"
            onClick={onClose}
            aria-label={t('common:actions.close')}
            className="min-h-[44px] min-w-[44px] flex items-center justify-center rounded-lg text-gray-300 hover:bg-gray-800"
          >
            <Icon d={I.x} size={18} />
          </button>
        </div>

        <div className="flex border-b border-gray-800" role="tablist">
          {([
            ['agents', t('settings:teamStudio.tabAgents')],
            ['theme', t('settings:teamStudio.tabTheme')],
            ['logo', t('settings:teamStudio.tabLogo')],
          ] as const).map(([key, label]) => (
            <button
              key={key}
              type="button"
              role="tab"
              aria-selected={tab === key}
              className={`flex-1 min-h-[44px] p-3 text-sm font-medium border-b-2 ${
                tab === key ? 'border-blue-400 text-blue-300' : 'border-transparent text-gray-400 hover:text-gray-200'
              }`}
              onClick={() => setTab(key)}
            >
              {label}
            </button>
          ))}
        </div>

        <div className="flex-1 overflow-y-auto p-4 space-y-4">
          {tab === 'agents' && <AgentsTab profile={teamProfile} updateProfile={updateProfile} />}
          {tab === 'theme' && <ThemeTab profile={teamProfile} updateProfile={updateProfile} />}
          {tab === 'logo' && <LogoTab profile={teamProfile} updateProfile={updateProfile} />}
        </div>

        <div className="p-4 border-t border-gray-800 bg-gray-900 flex flex-wrap gap-2 rg-safe-bottom">
          <button
            type="button"
            className="flex-1 min-h-[44px] px-4 py-2 bg-gray-800 hover:bg-gray-700 rounded-xl text-sm text-gray-200"
            onClick={() => {
              const dataStr = 'data:text/json;charset=utf-8,' + encodeURIComponent(exportTeamProfile(teamProfile));
              const a = document.createElement('a');
              a.href = dataStr;
              a.download = 'team-profile.json';
              a.click();
            }}
          >
            {t('settings:teamStudio.exportProfile')}
          </button>
          <label className="flex-1 min-h-[44px] flex items-center justify-center px-4 py-2 bg-blue-700 hover:bg-blue-600 rounded-xl text-sm text-white text-center cursor-pointer">
            {t('settings:teamStudio.importProfile')}
            <input
              type="file"
              accept=".json"
              className="hidden"
              onChange={(e) => {
                const file = e.target.files?.[0];
                if (!file) return;
                const reader = new FileReader();
                reader.onload = (ev) => {
                  const res = importTeamProfile(ev.target?.result as string);
                  if (res) updateProfile(res);
                };
                reader.readAsText(file);
              }}
            />
          </label>
        </div>
      </div>
    </div>
  );
}

function AgentsTab({ profile, updateProfile }: any) {
  const { t } = useTranslation(['settings', 'common']);
  const agents = useStore((s) =>
    Object.keys(s.agents || {}).length
      ? Object.values(s.agents)
      : Array.from({ length: 5 }).map((_, i) => ({ id: `agent_${i}`, name: `Agent ${i}` })),
  );

  return (
    <div className="space-y-4">
      {agents.map((a: any) => {
        const id = a.id || a;
        const name = profile.agentNames[id] || a.name || id;
        const traits = profile.avatarTraits[id] || { skin: '#ffccaa', hair: '#000000', clothing: '#336699' };

        return (
          <div key={id} className="p-3 bg-gray-800 rounded-xl space-y-3">
            <div>
              <label htmlFor={`agent-name-${id}`} className="text-xs text-gray-300 block mb-1">
                {t('settings:teamStudio.displayName')}
              </label>
              <input
                id={`agent-name-${id}`}
                type="text"
                value={name}
                onChange={(e) => {
                  updateProfile({ agentNames: { ...profile.agentNames, [id]: e.target.value } });
                }}
                className="w-full min-h-[44px] bg-gray-950 border border-gray-700 rounded-lg px-3 py-1.5 text-base focus:border-blue-400 outline-none"
              />
            </div>
            <div className="flex gap-2">
              <ColorPicker
                id={`skin-${id}`}
                label={t('settings:teamStudio.skin')}
                value={traits.skin}
                onChange={(v) => updateProfile({ avatarTraits: { ...profile.avatarTraits, [id]: { ...traits, skin: v } } })}
              />
              <ColorPicker
                id={`hair-${id}`}
                label={t('settings:teamStudio.hair')}
                value={traits.hair}
                onChange={(v) => updateProfile({ avatarTraits: { ...profile.avatarTraits, [id]: { ...traits, hair: v } } })}
              />
              <ColorPicker
                id={`cloth-${id}`}
                label={t('settings:teamStudio.cloth')}
                value={traits.clothing}
                onChange={(v) => updateProfile({ avatarTraits: { ...profile.avatarTraits, [id]: { ...traits, clothing: v } } })}
              />
            </div>
            <button
              type="button"
              className="min-h-[44px] px-3 text-xs text-gray-300 hover:text-white underline"
              onClick={() => {
                const { [id]: _, ...newNames } = profile.agentNames;
                const { [id]: __, ...newTraits } = profile.avatarTraits;
                updateProfile({ agentNames: newNames, avatarTraits: newTraits });
              }}
            >
              {t('common:actions.reset')}
            </button>
          </div>
        );
      })}
    </div>
  );
}

function ColorPicker({ id, label, value, onChange }: { id: string; label: string; value: string; onChange: (v: string) => void }) {
  return (
    <label htmlFor={id} className="flex flex-col items-center flex-1 cursor-pointer">
      <span className="text-xs text-gray-300 mb-1">{label}</span>
      <input
        id={id}
        type="color"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="w-11 h-11 rounded cursor-pointer border-0 p-0 bg-transparent"
      />
    </label>
  );
}

function ThemeTab({ profile, updateProfile }: any) {
  const { t } = useTranslation('settings');
  const themes = [
    { id: 'light', label: t('teamStudio.themeLight'), bg: 'bg-gray-100', text: 'text-gray-900' },
    { id: 'dark', label: t('teamStudio.themeDark'), bg: 'bg-gray-900', text: 'text-white' },
    { id: 'blueprint', label: t('teamStudio.themeBlueprint'), bg: 'bg-blue-900', text: 'text-blue-100' },
    { id: 'warm', label: t('teamStudio.themeWarm'), bg: 'bg-orange-50', text: 'text-orange-900' },
  ];
  return (
    <div className="grid grid-cols-2 gap-3">
      {themes.map((th) => (
        <button
          key={th.id}
          type="button"
          onClick={() => updateProfile({ theme: th.id })}
          className={`h-24 rounded-xl flex items-center justify-center font-medium border-2 transition-all ${
            profile.theme === th.id ? 'border-blue-400 ring-4 ring-blue-500/25' : 'border-gray-700 hover:border-gray-500'
          } ${th.bg} ${th.text}`}
        >
          {th.label}
        </button>
      ))}
    </div>
  );
}

function LogoTab({ profile, updateProfile }: any) {
  const { t } = useTranslation(['settings', 'common']);
  const fileRef = useRef<HTMLInputElement>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const handleUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    if (!['image/png', 'image/jpeg'].includes(file.type)) {
      setNotice(t('settings:teamStudio.onlyPngJpg'));
      return;
    }
    if (file.size > 2 * 1024 * 1024) {
      setNotice(t('settings:teamStudio.fileTooLarge'));
      return;
    }
    const reader = new FileReader();
    reader.onload = (ev) => {
      updateProfile({ logoDataUrl: ev.target?.result as string });
    };
    reader.readAsDataURL(file);
  };

  return (
    <div className="space-y-4">
      <button
        type="button"
        className="w-full border-2 border-dashed border-gray-600 rounded-xl p-6 flex flex-col items-center text-center cursor-pointer hover:border-gray-400 transition-colors"
        onClick={() => fileRef.current?.click()}
      >
        <input type="file" ref={fileRef} accept="image/png, image/jpeg" className="hidden" onChange={handleUpload} />
        <span className="text-gray-200 text-sm">{t('settings:teamStudio.uploadHint')}</span>
      </button>
      {profile.logoDataUrl && (
        <div className="bg-gray-800 p-4 rounded-xl flex flex-col items-center">
          <img src={profile.logoDataUrl} alt={t('settings:teamStudio.logoAlt')} className="max-h-32 object-contain mb-3" />
          <button
            type="button"
            className="min-h-[44px] px-4 text-sm text-red-300 hover:text-red-200 underline"
            onClick={() => updateProfile({ logoDataUrl: null })}
          >
            {t('settings:teamStudio.removeLogo')}
          </button>
        </div>
      )}
      <ConfirmDialog
        open={notice !== null}
        title={t('settings:teamStudio.title')}
        body={notice ?? ''}
        confirmLabel={t('common:actions.ok')}
        hideCancel
        onConfirm={() => setNotice(null)}
        onCancel={() => setNotice(null)}
      />
    </div>
  );
}
