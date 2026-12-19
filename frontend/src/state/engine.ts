import { Envelope, parseEvent } from '@/api/types';
import { USE_MOCK, HttpStream, EventStream, HttpClient, ApiClient } from '@/api/client';
import { MockSimulator } from '@/mock/simulator';
import { applyEvent } from './events';
import { useStore } from './store';
import { director } from '@/sim/director';
import { triage } from '@/mock/triage';
import goldenRun from '@/mock/goldenRun.json';

export interface RunEngine {
  start(goal: string): Promise<void> | void;
  stop(): void;
  setSpeed(f: number): void;
  pause(p: boolean): void;
  seek(idx: number): void;
  respondPermission(requestId: string, decision: 'once' | 'always' | 'reject'): void;
  runControl(action: 'merge_branch' | 'discard_branch', branch: string): void;
  replayTape: Envelope[];
}

function pushLogSafe(text: string) {
  const s = useStore.getState();
  useStore.setState({
    log: [...s.log, { id: Date.now(), ts_sim: s.simClock, type: 'run.control', text }],
  });
}

class MockEngine implements RunEngine {
  private sim: MockSimulator | null = null;
  private raf = 0;
  private paused = false;
  private speed = 1;
  replayTape: Envelope[] = [];
  private lastTick = 0;
  private startedAt = 0;

  async start(goal: string) {
    this.stop();
    director.reset();
    useStore.getState().resetRun(goal);
    director.pace = triage(goal).break_policy.pace;
    const st = useStore.getState();
    if (st.appMode === 'swarm') {
      const { rebuildSwarmDirector } = await import('@/swarm/directorRef');
      const { buildSwarmScript } = await import('@/swarm/mockSwarm');
      const { applyRoleColors } = await import('@/swarm/roles');
      rebuildSwarmDirector(st.swarmSize);
      applyRoleColors(st.accent);
      this.sim = new MockSimulator(goal, buildSwarmScript(goal, st.swarmSize));
    } else {
      this.sim = new MockSimulator(goal);
    }
    this.replayTape = [];
    this.startedAt = performance.now();
    this.lastTick = 0;
    this.sim.start((e) => this.handle(e));
    const loop = () => {
      this.raf = requestAnimationFrame(loop);
      if (!this.paused && this.sim) this.sim.setSpeed(this.speed), this.sim.poll();
      const el = (performance.now() - this.startedAt) / 1000;
      if (el - this.lastTick > 5) {
        this.lastTick = el;
        this.handle(fakeTick(el));
      }
    };
    this.raf = requestAnimationFrame(loop);
  }
  stop() { if (this.raf) cancelAnimationFrame(this.raf); this.raf = 0; this.sim?.stop(); this.sim = null; }
  setSpeed(f: number) { this.speed = f; }
  pause(p: boolean) { this.paused = p; useStore.setState({ paused: p }); }
  private handle(e: Envelope) {
    const ev = parseEvent(e);
    if (!ev) { console.warn('dropped invalid event', e); return; }
    this.replayTape.push(ev);
    const prev = useStore.getState().runEvents;
    const next = prev.length >= 600 ? [...prev.slice(-599), ev] : [...prev, ev];
    useStore.setState({ runEvents: next });
    applyEvent(ev, false);
  }
  seek(idx: number) {
    // instant rebuild of world + state up to idx
    director.reset();
    useStore.getState().resetRun(useStore.getState().goal);
    const tape = this.replayTape.slice(0, idx);
    for (const ev of tape) applyEvent(ev, true);
    useStore.setState({ runEvents: tape, replayIdx: idx });
  }
  respondPermission(requestId: string, decision: 'once' | 'always' | 'reject') {
    // resolve instantly so the UI never hangs in mock mode
    const pending = useStore.getState().pendingPermissions;
    const req = pending.find((p) => p.request_id === requestId);
    if (!req) return;
    const env = {
      seq: -2, run_id: this.sim?.runId ?? 'local', ts_real: new Date().toISOString(),
      ts_sim: useStore.getState().simClock, type: 'permission.resolved',
      agent_id: req.agent_id, payload: { request_id: requestId, decision },
    } as any;
    this.handle(env as Envelope);
  }
  runControl(action: string, branch: string) {
    pushLogSafe(`${action === 'merge_branch' ? 'Merged' : 'Discarded'} branch ${branch}`);
  }
}

// FIX F8: the original put the (empty) string '' in sim_time, which blanked the toolbar clock every 5 s.
function fakeTick(elapsed: number): Envelope {
  const mins = 9 * 60 + (elapsed * 30) / 60;
  const hhmm = `${String(Math.floor(mins / 60)).padStart(2, '0')}:${String(Math.floor(mins % 60)).padStart(2, '0')}`;
  return {
    seq: -1, run_id: 'local', ts_real: new Date().toISOString(),
    ts_sim: hhmm,
    type: 'clock.tick', payload: { sim_time: hhmm, real_elapsed_s: elapsed },
  } as any;
}

class LiveEngine implements RunEngine {
  private stream: EventStream | null = null;
  private client: ApiClient = new HttpClient();
  private currentRunId: string | null = null;
  private attachingRunId: string | null = null;
  private attachGen = 0;
  private replayTimer: ReturnType<typeof setTimeout> | null = null;
  private replayPaused = false;
  private replaySpeed = 1;
  private replayCursor = 0;
  private pendingLiveEvents: Envelope[] = [];
  private flushTimer: ReturnType<typeof setTimeout> | null = null;
  replayTape: Envelope[] = [];

  private clearFlushTimer() {
    if (this.flushTimer) {
      clearTimeout(this.flushTimer);
      this.flushTimer = null;
    }
    this.pendingLiveEvents = [];
  }

  private flushLiveQueue() {
    this.flushTimer = null;
    if (!this.pendingLiveEvents.length) return;
    const batch = this.pendingLiveEvents.splice(0, this.pendingLiveEvents.length);
    for (const ev of batch) {
      this.replayTape.push(ev);
    }
    const prev = useStore.getState().runEvents;
    const combined = [...prev, ...batch];
    const next = combined.length > 600 ? combined.slice(combined.length - 600) : combined;
    useStore.setState({ runEvents: next });
    for (const ev of batch) {
      applyEvent(ev, false);
    }
  }

  private enqueueLiveEvent(e: Envelope) {
    const ev = parseEvent(e);
    if (!ev) { console.warn('dropped invalid event', e); return; }
    this.pendingLiveEvents.push(ev);
    if (!this.flushTimer) {
      this.flushTimer = setTimeout(() => this.flushLiveQueue(), 24);
    }
  }

  private clearReplayTimer() {
    if (this.replayTimer) {
      clearTimeout(this.replayTimer);
      this.replayTimer = null;
    }
  }

  private scheduleNextReplay() {
    this.clearReplayTimer();
    if (this.replayPaused || this.replayCursor >= this.replayTape.length) return;
    const prev = this.replayCursor > 0 ? this.replayTape[this.replayCursor - 1] : null;
    const next = this.replayTape[this.replayCursor];
    let deltaMs = 250;
    if (prev?.ts_real && next?.ts_real) {
      const diff = Date.parse(next.ts_real) - Date.parse(prev.ts_real);
      if (Number.isFinite(diff) && diff >= 0) {
        deltaMs = Math.min(2500, Math.max(40, diff));
      }
    }
    const delay = Math.max(20, Math.round(deltaMs / Math.max(0.25, this.replaySpeed)));
    this.replayTimer = setTimeout(() => {
      if (this.replayPaused || this.replayCursor >= this.replayTape.length) return;
      const ev = this.replayTape[this.replayCursor++];
      useStore.setState({ runEvents: this.replayTape.slice(0, this.replayCursor), replayIdx: this.replayCursor });
      applyEvent(ev, false);
      this.scheduleNextReplay();
    }, delay);
  }

  private async startLiveReplay(goal: string) {
    const st = useStore.getState();
    let targetRunId = st.selectedReplayRunId;
    if (!targetRunId) {
      const runs = await this.client.getRuns();
      const firstValid = Array.isArray(runs) ? runs.find((r: any) => r?.run_id) : null;
      targetRunId = firstValid?.run_id ?? null;
    }
    let loaded: Envelope[] = [];
    if (targetRunId) {
      const res = await this.client.getEvents(targetRunId, 0, 1000);
      loaded = (res?.events ?? []).map((e: any) => parseEvent(e)).filter(Boolean) as Envelope[];
    }
    if (!loaded.length) {
      // Fallback to deterministic MockSimulator tape when no recorded live events exist yet
      const mockSim = new MockSimulator(GOLDEN_GOAL);
      const collected: Envelope[] = [];
      mockSim.start((e) => {
        const parsed = parseEvent(e);
        if (parsed) collected.push(parsed);
      });
      mockSim.setSpeed(60);
      for (let i = 0; i < 400; i++) mockSim.poll();
      mockSim.stop();
      loaded = collected;
    }
    this.replayTape = loaded;
    this.replayCursor = 0;
    this.replayPaused = false;
    useStore.setState({ replayIdx: 0, replayPlaying: true, offline: false, demoMode: false, goal });
    this.scheduleNextReplay();
  }

  async start(goal: string) {
    this.stop();
    director.reset();
    useStore.getState().resetRun(goal);
    this.replayTape = [];
    try {
      const st = useStore.getState();
      if (st.mode === 'replay') {
        await this.startLiveReplay(goal);
        return;
      }
      if (st.appMode === 'swarm') {
        const { rebuildSwarmDirector } = await import('@/swarm/directorRef');
        const { applyRoleColors } = await import('@/swarm/roles');
        rebuildSwarmDirector(st.swarmSize);
        applyRoleColors(st.accent);
      }
      const { run_id } = await this.client.createTask(
        goal,
        st.modelId,
        {
          profile: st.profile,
          mode: st.appMode,
          swarm_size: st.swarmSize,
          replace_active: true,
          triage_override: st.triageOverride ?? undefined,
        } as any
      );
      this.currentRunId = run_id;
      useStore.setState({ currentRunId: run_id } as any);
      this.stream = new HttpStream();
      this.stream.start(run_id, 0, (e) => this.enqueueLiveEvent(e));
      useStore.setState({ offline: false, demoMode: false });
    } catch {
      useStore.setState({ offline: true });
    }
  }
  private disconnectStream() {
    this.clearReplayTimer();
    this.clearFlushTimer();
    this.stream?.stop();
    this.stream = null;
  }
  async attachToRun(runId: string) {
    // Never cancel the backend task or double-apply backlog when React StrictMode re-mounts.
    if (this.currentRunId === runId && (this.stream || this.attachingRunId === runId)) return;
    const gen = ++this.attachGen;
    this.attachingRunId = runId;
    this.disconnectStream();
    director.reset();
    useStore.getState().resetRun(`Attached run ${runId}`);
    this.replayTape = [];
    this.currentRunId = runId;
    useStore.setState({ phase: 'workspace', mode: 'replay', currentRunId: runId, offline: false, demoMode: false } as any);
    try {
      const backlog = await this.client.getEvents(runId, 0, 1000);
      if (this.attachGen !== gen) return;
      let lastSeq = 0;
      const seenSeq = new Set<number>();
      for (const rawEv of backlog.events || []) {
        const ev = parseEvent(rawEv);
        if (!ev || seenSeq.has(ev.seq)) continue;
        seenSeq.add(ev.seq);
        this.replayTape.push(ev);
        applyEvent(ev, false);
        lastSeq = Math.max(lastSeq, ev.seq);
      }
      useStore.setState({ runEvents: this.replayTape.slice(-600) });
      this.stream = new HttpStream();
      this.stream.start(runId, lastSeq, (e) => {
        if (e.seq != null && seenSeq.has(e.seq)) return;
        if (e.seq != null) seenSeq.add(e.seq);
        this.enqueueLiveEvent(e);
      });
    } catch {
      if (this.attachGen === gen) useStore.setState({ offline: true });
    } finally {
      if (this.attachGen === gen) this.attachingRunId = null;
    }
  }
  stop() {
    this.clearReplayTimer();
    this.clearFlushTimer();
    if (this.currentRunId) {
      this.client.cancelTask(this.currentRunId).catch(() => {});
      this.currentRunId = null;
    }
    this.stream?.stop();
    this.stream = null;
  }
  setSpeed(f: number) {
    this.replaySpeed = f;
    this.stream?.setSpeed(f);
  }
  pause(p: boolean) {
    this.replayPaused = p;
    useStore.setState({ paused: p, replayPlaying: !p });
    if (!p && useStore.getState().mode === 'replay') this.scheduleNextReplay();
  }
  seek(idx: number) {
    if (!this.replayTape.length) return;
    this.clearReplayTimer();
    director.reset();
    useStore.getState().resetRun(useStore.getState().goal);
    const clamped = Math.max(0, Math.min(idx, this.replayTape.length));
    const slice = this.replayTape.slice(0, clamped);
    for (const ev of slice) applyEvent(ev, true);
    this.replayCursor = clamped;
    useStore.setState({ runEvents: slice, replayIdx: clamped });
    if (!this.replayPaused) this.scheduleNextReplay();
  }
  respondPermission(requestId: string, decision: 'once' | 'always' | 'reject') {
    this.stream?.send({ type: 'permission.respond', request_id: requestId, decision });
  }
  runControl(action: 'merge_branch' | 'discard_branch', branch: string) {
    if (this.currentRunId) {
      this.client.runControl(this.currentRunId, action, branch).catch(() => {});
    }
    this.stream?.send({ type: 'run.control', action, branch });
    pushLogSafe(`${action === 'merge_branch' ? 'Merged' : 'Discarded'} branch ${branch}`);
  }
}

export const ambientEngine: RunEngine = new MockEngine();
export const engine: RunEngine = USE_MOCK ? new MockEngine() : new LiveEngine();

if (typeof window !== 'undefined' && !USE_MOCK) {
  window.addEventListener('beforeunload', () => {
    engine.stop();
  });
}

export async function haltEntireSystem() {
  const s = useStore.getState();
  const now = s.simClock || '10:00';

  useStore.setState({
    log: [
      ...s.log,
      {
        id: Date.now(),
        ts_sim: now,
        type: 'system.halt',
        text: '🛑 EMERGENCY STOP: Entire system halted. All agent workflows, tasks, and file operations terminated.',
      },
    ],
    pendingPermissions: [],
    paused: true,
  });

  engine.stop();

  const updatedTasks = { ...s.tasks };
  for (const tid of Object.keys(updatedTasks)) {
    if (updatedTasks[tid].status === 'running' || updatedTasks[tid].status === 'pending') {
      updatedTasks[tid] = { ...updatedTasks[tid], status: 'failed' };
    }
  }

  const updatedAgents = { ...s.agents };
  for (const aid of Object.keys(updatedAgents)) {
    updatedAgents[aid] = { ...updatedAgents[aid], status: 'IDLE' };
  }

  useStore.setState({
    tasks: updatedTasks,
    agents: updatedAgents,
    swarm: { ...s.swarm, speakingId: null },
  });

  try {
    await new HttpClient().cancelAll();
  } catch {}

  try {
    const { managerAgent } = await import('@/sim/managerAgent');
    managerAgent.reset();
  } catch {}
}
export const GOLDEN_GOAL = goldenRun.goal;
