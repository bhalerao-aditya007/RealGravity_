import { Envelope } from '@/api/types';
import { AlertSeverity } from '@/audio/cues';
import { RgAlert, useAlerts } from './alertStore';

export type AlertDraft = Omit<RgAlert, 'id' | 'createdAt'>;

export function mapRiskToSeverity(risk?: string | null): AlertSeverity {
  switch ((risk ?? '').toLowerCase()) {
    case 'critical':
      return 'critical';
    case 'high':
      return 'danger';
    case 'medium':
      return 'warning';
    case 'low':
    default:
      return 'info';
  }
}

/**
 * Maps every backend/WS event envelope into a structured, language-independent alert draft.
 * Returns null only for high-frequency silent telemetry events (clock.tick, runtime.stream, etc.).
 * Unknown event types map to a generic translated fallback (never silent-dropped).
 */
export function mapEventToAlert(e: Envelope): AlertDraft | null {
  const p: any = e.payload ?? {};
  const runId = e.run_id;
  const agentId = e.agent_id ?? p.agent_id ?? undefined;

  switch (e.type) {
    case 'permission.requested': {
      const severity = mapRiskToSeverity(p.risk_level);
      return {
        severity,
        kind: 'approval',
        titleKey: 'alerts:permission.title',
        bodyKey: `alerts:risk.${['low', 'medium', 'high', 'critical'].includes(String(p.risk_level).toLowerCase()) ? String(p.risk_level).toLowerCase() : 'low'}`,
        rawDetail: p.command || p.resource || p.action_summary,
        runId,
        agentId,
        sticky: true,
      };
    }
    case 'run.error':
      return {
        severity: 'danger',
        kind: 'error',
        titleKey: 'alerts:error.title',
        bodyKey: 'alerts:error.body',
        rawDetail: p.message,
        runId,
        agentId,
        sticky: p.recoverable === false,
      };
    case 'validation.failed':
      return {
        severity: 'warning',
        kind: 'test_fail',
        titleKey: 'alerts:tests.failed',
        bodyKey: 'alerts:tests.failedBody',
        params: { taskId: p.task_id ?? e.task_id ?? '' },
        rawDetail: p.reason,
        runId,
        agentId,
        sticky: false,
      };
    case 'validation.passed':
      return {
        severity: 'success',
        kind: 'test_pass',
        titleKey: 'alerts:tests.passed',
        bodyKey: 'alerts:tests.passedBody',
        params: { taskId: p.task_id ?? e.task_id ?? '' },
        runId,
        agentId,
        sticky: false,
      };
    case 'task.rework':
      return {
        severity: 'warning',
        kind: 'rework',
        titleKey: 'alerts:rework.title',
        bodyKey: 'alerts:rework.body',
        params: { taskId: p.task_id ?? e.task_id ?? '' },
        rawDetail: p.reason,
        runId,
        agentId,
        sticky: false,
      };
    case 'task.failed':
      return {
        severity: 'danger',
        kind: 'error',
        titleKey: 'alerts:error.title',
        bodyKey: 'alerts:error.body',
        rawDetail: p.reason,
        runId,
        agentId,
        sticky: false,
      };
    case 'swarm.watchdog': {
      const isPrivacy = String(p.type ?? '').toUpperCase().includes('PRIVACY');
      return {
        severity: isPrivacy ? 'critical' : 'warning',
        kind: 'security',
        titleKey: 'alerts:watchdog.title',
        bodyKey: isPrivacy ? 'alerts:watchdog.privacyBody' : 'alerts:watchdog.protocolBody',
        rawDetail: p.subject,
        runId,
        agentId,
        sticky: isPrivacy,
      };
    }
    case 'protocol_violation':
      return {
        severity: 'danger',
        kind: 'security',
        titleKey: 'alerts:watchdog.title',
        bodyKey: 'alerts:watchdog.protocolBody',
        rawDetail: p.reason,
        runId,
        agentId,
        sticky: false,
      };
    case 'llm.call_failed':
      if (String(p.kind ?? p.error ?? '').toLowerCase().includes('rate') || String(p.error ?? '').includes('429')) {
        return {
          severity: 'info',
          kind: 'rate_limit',
          titleKey: 'alerts:rateLimit.title',
          bodyKey: 'alerts:rateLimit.body',
          rawDetail: p.error,
          runId,
          agentId,
          sticky: false,
        };
      }
      return {
        severity: 'warning',
        kind: 'error',
        titleKey: 'alerts:error.title',
        bodyKey: 'alerts:error.body',
        rawDetail: p.error ?? p.kind,
        runId,
        agentId,
        sticky: false,
      };
    case 'gate.state':
      if (!p.backoff_active) return null;
      return {
        severity: 'warning',
        kind: 'rate_limit',
        titleKey: 'alerts:rateLimit.title',
        bodyKey: 'alerts:rateLimit.body',
        runId,
        sticky: false,
      };
    case 'agent.break_start':
      return {
        severity: 'info',
        kind: 'info',
        titleKey: 'alerts:break.title',
        bodyKey: 'alerts:break.body',
        params: { agent: p.agent_id ?? e.agent_id ?? '' },
        runId,
        agentId,
        sticky: false,
      };
    case 'run.paused':
      return {
        severity: 'info',
        kind: 'paused',
        titleKey: 'run:status.paused',
        runId,
        sticky: false,
      };
    case 'run.resumed':
      return {
        severity: 'info',
        kind: 'paused',
        titleKey: 'run:status.running',
        runId,
        sticky: false,
      };
    case 'run.cancelled':
    case 'system.halted':
      return {
        severity: 'warning',
        kind: 'paused',
        titleKey: 'run:status.cancelled',
        rawDetail: p.reason,
        runId,
        sticky: false,
      };
    case 'plan.review_requested':
      return {
        severity: 'warning',
        kind: 'approval',
        titleKey: 'alerts:plan.title',
        bodyKey: 'alerts:plan.body',
        runId,
        sticky: true,
      };
    case 'assurance.case_ready':
      return {
        severity: p.passed ? 'success' : 'danger',
        kind: 'done',
        titleKey: p.passed ? 'alerts:assurance.passed' : 'alerts:assurance.failed',
        bodyKey: p.passed ? 'alerts:assurance.bodyPassed' : 'alerts:assurance.bodyFailed',
        rawDetail: p.summary,
        runId,
        sticky: !p.passed,
      };
    case 'result.final': {
      const ok = !p.status || p.status === 'completed' || p.status === 'done';
      return {
        severity: ok ? 'success' : 'warning',
        kind: 'done',
        titleKey: ok ? 'alerts:done.title' : 'alerts:done.warningTitle',
        bodyKey: 'alerts:done.body',
        runId,
        sticky: false,
      };
    }
    // Silent high-frequency telemetry / visual events
    case 'clock.tick':
    case 'runtime.stream':
    case 'agent.metrics':
    case 'agent.moved':
    case 'agent.chat':
    case 'agent.break_end':
    case 'agent.state_changed':
    case 'llm.call_started':
    case 'llm.call_finished':
    case 'file.edit':
    case 'task.progress':
    case 'task.created':
    case 'task.triaged':
    case 'task.assigned':
    case 'task.started':
    case 'task.completed':
    case 'task.reassigned':
    case 'worker.hired':
    case 'worker.released':
    case 'message.sent':
    case 'blackboard.note':
    case 'plan.ready':
    case 'plan.updated':
    case 'plan.edited':
    case 'plan.approved':
    case 'run.pause_requested':
    case 'run.checkpoint':
    case 'sandbox.mode':
    case 'context.stage_changed':
    case 'permission.resolved':
    case 'swarm.run_started':
    case 'swarm.started':
    case 'swarm.seat_assigned':
    case 'swarm.agent_joined':
    case 'swarm.phase':
    case 'swarm.frame':
    case 'swarm.proposal':
    case 'swarm.cluster':
    case 'swarm.critique':
    case 'swarm.vote':
    case 'swarm.tally':
    case 'swarm.synthesis':
    case 'swarm.premortem_started':
    case 'swarm.premortem_reason':
    case 'swarm.premortem_clustered':
    case 'swarm.premortem_selected':
    case 'swarm.egress':
    case 'swarm.quorum_miss':
    case 'swarm.persona_collapse':
    case 'swarm.integration':
    case 'swarm.consent':
    case 'swarm.report_ready':
    case 'github.pr_opened':
    case 'ci.started':
    case 'ci.completed':
    case 'ci.fix_round':
    case 'github.rate_limited':
    case 'pr.merged':
      return null;
    default:
      return {
        severity: 'info',
        kind: 'info',
        titleKey: 'alerts:generic.title',
        bodyKey: 'alerts:generic.body',
        params: { type: e.type },
        rawDetail: typeof p.message === 'string' ? p.message : undefined,
        runId,
        agentId,
        sticky: false,
      };
  }
}

export function emitAlertFromEvent(e: Envelope): RgAlert | null {
  const draft = mapEventToAlert(e);
  if (!draft) return null;
  return useAlerts.getState().addAlert(draft);
}
