import { create } from 'zustand';
import { Agent, BlackboardNote, DepartmentDef, Envelope, FinalResult, Metrics, ModelInfo, PermissionRequest, Task, TriageResult, SwarmIdea, SwarmCluster, SwarmCritique } from '@/api/types';
import { DEFAULT_ACCENT } from '@/config/office';

export interface AgentUI extends Agent {
  pending: number; done: number; failed: number;
  outputs: { task_id: string; ts: string; kind: string; preview: string }[];
}
export interface LogEntry { id: number; ts_sim: string; type: string; text: string; agentId?: string; taskId?: string }
export interface ProviderLaneState {
  in_flight: number;
  concurrency: number;
  queue_depth: number;
  rpm: number;
  tpm: number | null;
  tpm_used: number;
  scale: number;
  backoff_active: boolean;
  daily_used: number;
  daily_limit: number | null;
}
export interface GateState {
  in_flight: number;
  limit: number;
  queue_depth: number;
  backoff_active: boolean;
  by_provider?: Record<string, ProviderLaneState>;
}
export interface Settings {
  shadows: 'low' | 'med' | 'high'; post: boolean; lodDist: number; sound: boolean;
  reducedMotion: boolean; concurrency: number; pricePerM: number; showPaidCost: boolean;
  autoApprovePlans: boolean;
}

interface Store {
  phase: 'landing' | 'workspace';
  goal: string; modelId: string; models: ModelInfo[]; mode: 'live' | 'replay';
  view: '3d' | 'blueprint'; night: boolean; flows: boolean; dev: boolean;
  speed: number; paused: boolean; accent: string;
  simClock: string; realElapsed: number; effortLogical: number;
  agents: Record<string, AgentUI>; order: string[];
  tasks: Record<string, Task>; edges: { from: string; to: string }[];
  notes: BlackboardNote[]; log: LogEntry[]; runEvents: Envelope[];
  metrics: Metrics; gate: GateState; llmByRole: Record<string, number>; llmByModel: Record<string, number>;
  terminal: Record<string, string[]>;
  report: FinalResult | null; replanCount: number; planOutline: string[];
  selected: string | null; inspectorOpen: boolean; drawerOpen: boolean; settingsOpen: boolean; reportOpen: boolean;
  onboardingOpen: boolean;
  authModalOpen: boolean;
  selectedReplayRunId: string | null;
  triageOverride: { intensity?: 'light' | 'standard' | 'heavy'; departments?: string[] } | null;
  followId: string | null; toast: string | null; offline: boolean; demoMode: boolean;
  replayIdx: number; replayPlaying: boolean; notePulse: number;
  appMode: 'office' | 'swarm';
  swarmSize: 10 | 20 | 30 | 40 | 50;
  swarmPhaseTick: number;
  swarm: {
    phase: string; round: number; topic: string; moderatorId: string;
    agents: Record<string, any>;
    ideas: Record<string, SwarmIdea>; ideaOrder: string[];
    clusters: Record<string, SwarmCluster>; clusterOrder: string[];
    critiques: SwarmCritique[];
    votes: { agent_id: string; idea_id: string; score: number }[];
    tally: { scores: { idea_id: string; score: number; votes: number }[]; agreement: number } | null;
    speakingId: string | null;
    synthesis: { text: string; source_idea_ids: string[] } | null;
  };
  triage: TriageResult | null;
  departments: Record<string, DepartmentDef>;
  pendingPermissions: PermissionRequest[];
  profile: 'strict' | 'assist' | 'turbo';
  sandboxMode: 'native' | 'docker';
  contextStages: Record<string, { stage: number; frac: number }>;
  fileEdits: Record<string, { path: string; line_ranges: [number, number][]; branch?: string; ts: string }[]>;
  checkpoint: { branch: string; start_commit: string } | null;
  settings: Settings;
  premortem: {
    active: boolean;
    phase: 'idle' | 'generating' | 'clustering' | 'selecting' | 'done';
    reasons: Array<{ id: number; reason: string; count: number; agentIds: string[]; severity: string }>;
    selectedIds: number[];
    rawReasons: Array<{ agentId: string; reason: string; category: string }>;
  };
  planReview: {
    active: boolean;
    dag: Array<{ id: string; title: string; dept: string; status: string; deps: string[]; assignee?: string }> | null;
    planMd: string;
    teamSummary: string;
    estimate: { agents: number; minutes: number; cost: number; departments: number } | null;
  };
  pauseState: 'idle' | 'running' | 'pausing' | 'paused' | 'resuming';
  teamProfile: {
    agentNames: Record<string, string>;
    avatarTraits: Record<string, { skin: string; hair: string; clothing: string }>;
    theme: 'light' | 'dark' | 'blueprint' | 'warm';
    logoDataUrl: string | null;
  };
  set: (p: Partial<Store>) => void;
  resetRun: (goal: string) => void;
  setPremortemPhase: (phase: 'idle' | 'generating' | 'clustering' | 'selecting' | 'done') => void;
  addPremortemReason: (reason: { agentId: string; reason: string; category: string }) => void;
  setPremortemClusters: (clusters: Array<{ id: number; reason: string; count: number; agentIds: string[]; severity: string }>) => void;
  setPremortemSelected: (ids: number[]) => void;
  setPlanReview: (data: any) => void;
  clearPlanReview: () => void;
  approvePlan: () => void;
  setPauseState: (state: 'idle' | 'running' | 'pausing' | 'paused' | 'resuming') => void;
  setTeamProfile: (profile: Partial<Store['teamProfile']>) => void;
  setAgentDisplayName: (agentId: string, name: string) => void;
  setAvatarTraits: (agentId: string, traits: { skin: string; hair: string; clothing: string }) => void;
  setTheme: (theme: 'light' | 'dark' | 'blueprint' | 'warm') => void;
  setLogo: (dataUrl: string) => void;
  setAutoApprovePlans: (value: boolean) => void;
  getAgentDisplayName: (agentId: string) => string;
}

let logId = 0;
export const useStore = create<Store>((set, get) => ({
  phase: 'landing',
  goal: '', modelId: 'groq/openai/gpt-oss-120b', models: [], mode: 'live',
  view: '3d', night: false, flows: false, dev: false,
  speed: 1, paused: false, accent: DEFAULT_ACCENT,
  simClock: '09:00', realElapsed: 0, effortLogical: 0,
  agents: {}, order: [], tasks: {}, edges: [], notes: [], log: [], runEvents: [],
  metrics: { llm_calls: 0, tool_calls: 0, tokens_in: 0, tokens_out: 0 }, gate: { in_flight: 0, limit: 4, queue_depth: 0, backoff_active: false },
  llmByRole: {}, llmByModel: {}, terminal: {},
  report: null, replanCount: 0, planOutline: [],
  selected: null, inspectorOpen: false, drawerOpen: false, settingsOpen: false, reportOpen: false,
  onboardingOpen: false,
  authModalOpen: false, selectedReplayRunId: null, triageOverride: null,
  followId: null, toast: null, offline: false, demoMode: true,
  replayIdx: 0, replayPlaying: true, notePulse: 0,
  appMode: 'office',
  swarmSize: 20,
  swarmPhaseTick: 0,
  swarm: {
    phase: '', round: 0, topic: '', moderatorId: '',
    agents: {}, ideas: {}, ideaOrder: [], clusters: {}, clusterOrder: [],
    critiques: [], votes: [], tally: null, speakingId: null, synthesis: null,
  },
  triage: null,
  departments: {},
  pendingPermissions: [],
  profile: 'assist',
  sandboxMode: 'native',
  contextStages: {},
  fileEdits: {},
  checkpoint: null,
  settings: { shadows: 'med', post: true, lodDist: 26, sound: true, reducedMotion: false, concurrency: 4, pricePerM: 0.6, showPaidCost: false, autoApprovePlans: false },
  premortem: { active: false, phase: 'idle', reasons: [], selectedIds: [], rawReasons: [] },
  planReview: { active: false, dag: null, planMd: '', teamSummary: '', estimate: null },
  pauseState: 'idle',
  teamProfile: { agentNames: {}, avatarTraits: {}, theme: 'light', logoDataUrl: null },
  set: (p) => set(p),
  resetRun: (goal) => set({
    goal, agents: {}, order: [], tasks: {}, edges: [], notes: [], log: [], runEvents: [],
    metrics: { llm_calls: 0, tool_calls: 0, tokens_in: 0, tokens_out: 0 },
    gate: { in_flight: 0, limit: 4, queue_depth: 0, backoff_active: false },
    llmByRole: {}, llmByModel: {}, terminal: {}, report: null, replanCount: 0,
    planOutline: [], selected: null, inspectorOpen: false, followId: null,
    triage: null, departments: {}, pendingPermissions: [], contextStages: {}, fileEdits: {}, checkpoint: null,
    simClock: '09:00', realElapsed: 0, effortLogical: 0, replayIdx: 0, replayPlaying: true, mode: 'live',
    swarm: {
      phase: '', round: 0, topic: '', moderatorId: '',
      agents: {}, ideas: {}, ideaOrder: [], clusters: {}, clusterOrder: [],
      critiques: [], votes: [], tally: null, speakingId: null, synthesis: null,
    },
    premortem: { active: false, phase: 'idle', reasons: [], selectedIds: [], rawReasons: [] },
    planReview: { active: false, dag: null, planMd: '', teamSummary: '', estimate: null },
    pauseState: 'idle',
  }),
  setPremortemPhase: (phase) => set((s) => ({ premortem: { ...s.premortem, phase } })),
  addPremortemReason: (reason) => set((s) => ({ premortem: { ...s.premortem, rawReasons: [...s.premortem.rawReasons, reason] } })),
  setPremortemClusters: (clusters) => set((s) => ({ premortem: { ...s.premortem, reasons: clusters } })),
  setPremortemSelected: (selectedIds) => set((s) => ({ premortem: { ...s.premortem, selectedIds } })),
  setPlanReview: (data) => set((s) => ({ planReview: { ...s.planReview, ...data } })),
  clearPlanReview: () => set((s) => ({ planReview: { active: false, dag: null, planMd: '', teamSummary: '', estimate: null } })),
  approvePlan: () => set((s) => ({ planReview: { ...s.planReview, active: false } })),
  setPauseState: (pauseState) => set({ pauseState }),
  setTeamProfile: (profile) => set((s) => ({ teamProfile: { ...s.teamProfile, ...profile } })),
  setAgentDisplayName: (agentId, name) => set((s) => ({ teamProfile: { ...s.teamProfile, agentNames: { ...s.teamProfile.agentNames, [agentId]: name } } })),
  setAvatarTraits: (agentId, traits) => set((s) => ({ teamProfile: { ...s.teamProfile, avatarTraits: { ...s.teamProfile.avatarTraits, [agentId]: traits } } })),
  setTheme: (theme) => set((s) => ({ teamProfile: { ...s.teamProfile, theme } })),
  setLogo: (logoDataUrl) => set((s) => ({ teamProfile: { ...s.teamProfile, logoDataUrl } })),
  setAutoApprovePlans: (autoApprovePlans) => set((s) => ({ settings: { ...s.settings, autoApprovePlans } })),
  getAgentDisplayName: (agentId) => { const s = get(); return s.teamProfile.agentNames[agentId] || s.agents[agentId]?.name || agentId; },
}));

export const pushLog = (e: Envelope, text: string) => {
  const s = useStore.getState();
  const log = [...s.log, { id: ++logId, ts_sim: e.ts_sim, type: e.type, text, agentId: e.agent_id ?? undefined, taskId: e.task_id ?? undefined }];
  useStore.setState({ log: log.length > 600 ? log.slice(log.length - 600) : log });
};
