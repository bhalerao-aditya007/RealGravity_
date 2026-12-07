const STORAGE_KEY = 'gravitydesk_team_profile';

export interface TeamProfile {
  agentNames: Record<string, string>;
  avatarTraits: Record<string, { skin: string; hair: string; clothing: string }>;
  theme: 'light' | 'dark' | 'blueprint' | 'warm';
  logoDataUrl: string | null;
}

export function getDefaultProfile(): TeamProfile {
  return {
    agentNames: {},
    avatarTraits: {},
    theme: 'dark',
    logoDataUrl: null
  };
}

export function loadTeamProfile(): TeamProfile | null {
  try {
    const data = localStorage.getItem(STORAGE_KEY);
    if (!data) return null;
    const parsed = JSON.parse(data);
    return { ...getDefaultProfile(), ...parsed };
  } catch (err) {
    console.error('Failed to load team profile', err);
    return null;
  }
}

export function saveTeamProfile(profile: TeamProfile): void {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(profile));
  } catch (err) {
    console.error('Failed to save team profile', err);
  }
}

export function exportTeamProfile(profile: TeamProfile): string {
  return JSON.stringify(profile, null, 2);
}

export function importTeamProfile(json: string): TeamProfile | null {
  try {
    const parsed = JSON.parse(json);
    if (typeof parsed !== 'object' || parsed === null) return null;
    
    const theme = ['light', 'dark', 'blueprint', 'warm'].includes(parsed.theme) ? parsed.theme : 'dark';
    const logoDataUrl = typeof parsed.logoDataUrl === 'string' && parsed.logoDataUrl.startsWith('data:image/') ? parsed.logoDataUrl : null;
    
    return {
      agentNames: typeof parsed.agentNames === 'object' ? parsed.agentNames : {},
      avatarTraits: typeof parsed.avatarTraits === 'object' ? parsed.avatarTraits : {},
      theme: theme as any,
      logoDataUrl
    };
  } catch (err) {
    return null;
  }
}
