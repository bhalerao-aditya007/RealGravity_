import { useStore } from '@/state/store';
import { director } from '@/sim/director';
import { HttpClient, USE_MOCK } from '@/api/client';
import { PRODUCT_NAME } from '@/config/env';

export interface ChatMessage {
  role: 'user' | 'manager';
  text: string;
  ts: string;
}

class ManagerMemoryAgent {
  private history: ChatMessage[] = [];
  private client = new HttpClient();

  public reset(): void {
    const mgr = director.rt('M0');
    if (mgr) mgr.bubble = undefined;
    this.history = [];
  }

  public getHistory(): ChatMessage[] {
    return [...this.history];
  }

  public async processDirective(userText: string): Promise<string> {
    const s = useStore.getState();
    const now = s.simClock || '10:00';
    const lower = userText.toLowerCase().trim();

    this.history.push({ role: 'user', text: userText, ts: now });

    let reply = '';
    let blackboardNote = '';

    // Operator emergency halt works in both simulation and live mode
    if (lower.includes('stop') || lower.includes('halt') || lower.includes('cancel')) {
      reply = 'Emergency Stop acknowledged. Halting active workflows and runs.';
      blackboardNote = 'System halted by operator directive.';
      const { haltEntireSystem } = await import('@/state/engine');
      await haltEntireSystem();
    } else if (USE_MOCK || s.demoMode) {
      // Explicitly labeled simulation-only response (never masquerades as real deliverables or tasks)
      reply = `[SIMULATION] Directive "${userText}" logged. Switch VITE_USE_MOCK=false and connect the ${PRODUCT_NAME} control plane for live LLM manager execution.`;
      blackboardNote = `[SIMULATION] Operator directive recorded: "${userText.slice(0, 60)}"`;
    } else {
      const runId = (s as any).currentRunId || (s.runEvents[0]?.run_id ?? 'active');
      const systemPrompt = `You are Diya, Lead Engineering Manager of ${PRODUCT_NAME}. Goal: "${s.goal || 'Unspecified'}". Answer concisely using only verified run state.`;
      try {
        const res = await this.client.sendDirective(runId, userText, systemPrompt);
        reply = res.reply || 'Directive received by control plane.';
        blackboardNote = `Diya responded to directive: "${userText.slice(0, 60)}"`;
      } catch (err: any) {
        reply = `Control plane error: ${err?.message || 'Unable to reach manager LLM endpoint.'}`;
        blackboardNote = `Manager directive failed: ${err?.message || 'connection error'}`;
      }
    }

    this.history.push({ role: 'manager', text: reply, ts: now });

    const mgr = director.rt('M0');
    if (mgr) {
      mgr.bubble = {
        text: reply.length > 90 ? reply.slice(0, 87) + '...' : reply,
        until: director.time + 6,
      };
    }

    const st = useStore.getState();
    useStore.setState({
      log: [
        ...st.log,
        { id: Date.now() + 1, ts_sim: st.simClock, type: 'manager.response', text: `Diya: "${reply}"` },
      ],
      notes: [
        ...st.notes,
        {
          id: `note_${Date.now()}`,
          author_agent_id: 'M0',
          topic: 'DIRECTIVE',
          note: blackboardNote,
          ts: st.simClock,
        },
      ],
      notePulse: Date.now(),
    });

    return reply;
  }
}

export const managerAgent = new ManagerMemoryAgent();
