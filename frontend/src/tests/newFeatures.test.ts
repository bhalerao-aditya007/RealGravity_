import { test, describe } from 'node:test';
import assert from 'node:assert/strict';
import { parseEvent, RiskLevel } from '../api/types.ts';
import { generatePreMortemEvents } from '../mock/simulator.ts';
import { getDefaultProfile, exportTeamProfile, importTeamProfile } from '../services/teamProfile.ts';

const baseEnv = {
  seq: 1,
  run_id: 'run_test_1',
  ts_real: '2026-10-10T12:00:00.000Z',
  ts_sim: '00:00:01.000',
};

describe('New Features - Contract & Types', () => {
  test('RiskLevel enum values', () => {
    assert.equal(RiskLevel.parse('critical'), 'critical');
    assert.equal(RiskLevel.parse('high'), 'high');
    assert.equal(RiskLevel.parse('medium'), 'medium');
    assert.equal(RiskLevel.parse('low'), 'low');
    assert.throws(() => RiskLevel.parse('invalid'));
  });

  test('Pre-Mortem events validate against Zod contract', () => {
    const started = parseEvent({
      ...baseEnv,
      type: 'swarm.premortem_started',
      payload: { goal: 'Build campus app', agent_count: 10 },
      seq: 1,
    });
    assert.ok(started, 'premortem_started must parse');

    const reason = parseEvent({
      ...baseEnv,
      type: 'swarm.premortem_reason',
      payload: {
        agent_id: 'W_0',
        seat_id: 'seat_1',
        reason: 'Nobody installed it',
        category: 'adoption',
      },
      seq: 2,
    });
    assert.ok(reason, 'premortem_reason must parse');

    const clustered = parseEvent({
      ...baseEnv,
      type: 'swarm.premortem_clustered',
      payload: {
        clusters: [
          { id: 1, reason: 'Nobody installed it', count: 31, agent_ids: ['W_0'], severity: 'critical' },
          { id: 2, reason: 'Event info went stale', count: 22, agent_ids: ['W_1'], severity: 'high' },
        ],
      },
      seq: 3,
    });
    assert.ok(clustered, 'premortem_clustered must parse');

    const selected = parseEvent({
      ...baseEnv,
      type: 'swarm.premortem_selected',
      payload: { selected_ids: [1, 2], constraints: ['Fix adoption', 'Fix freshness'] },
      seq: 4,
    });
    assert.ok(selected, 'premortem_selected must parse');
  });

  test('Plan Review events validate against Zod contract', () => {
    const reviewReq = parseEvent({
      ...baseEnv,
      type: 'plan.review_requested',
      payload: {
        dag: [
          { id: 'T1', title: 'Setup DB', dept: 'backend', status: 'pending', deps: [] },
          { id: 'T2', title: 'Build UI', dept: 'frontend', status: 'pending', deps: ['T1'] },
        ],
        plan_md: '# Implementation Plan\nDetailed steps.',
        team_summary: '6 agents · ~14 min · $0 · 3 departments',
        estimate: { agents: 6, minutes: 14, cost: 0, departments: 3 },
      },
      seq: 5,
    });
    assert.ok(reviewReq, 'plan.review_requested must parse');

    const edited = parseEvent({
      ...baseEnv,
      type: 'plan.edited',
      payload: { version: 2, changes: ['Rewired T2 to remove T1 dependency'] },
      seq: 6,
    });
    assert.ok(edited, 'plan.edited must parse');

    const approved = parseEvent({
      ...baseEnv,
      type: 'plan.approved',
      payload: { plan_version: 2 },
      seq: 7,
    });
    assert.ok(approved, 'plan.approved must parse');
  });

  test('Pause events validate against Zod contract', () => {
    const pauseReq = parseEvent({
      ...baseEnv,
      type: 'run.pause_requested',
      payload: {},
      seq: 8,
    });
    assert.ok(pauseReq, 'run.pause_requested must parse');

    const paused = parseEvent({
      ...baseEnv,
      type: 'run.paused',
      payload: { finishing: ['T1'] },
      seq: 9,
    });
    assert.ok(paused, 'run.paused must parse');

    const resumed = parseEvent({
      ...baseEnv,
      type: 'run.resumed',
      payload: {},
      seq: 10,
    });
    assert.ok(resumed, 'run.resumed must parse');
  });

  test('Permission request with risk metadata validates', () => {
    const permReq = parseEvent({
      ...baseEnv,
      type: 'permission.requested',
      payload: {
        request_id: 'req_123',
        agent_id: 'W_backend_0',
        action: 'shell',
        resource: 'rm -rf /tmp/build',
        command: 'rm -rf /tmp/build',
        action_summary: 'Delete build output directory',
        agent_reason: 'cleaning build output',
        risk_level: 'critical',
        risk_reasoning: 'Critical: recursive forced deletion detected',
        risk_factors: ['Recursive forced deletion (rm -rf)', 'Path outside project directory'],
        paths: ['/tmp/build'],
      },
      seq: 11,
    });
    assert.ok(permReq, 'permission.requested with risk metadata must parse');
  });
});

describe('New Features - Generator & Services', () => {
  test('generatePreMortemEvents creates full realistic failure sequence', () => {
    const events = generatePreMortemEvents('Build campus events app', 10, 1000);
    assert.ok(events.length >= 10, 'Must generate reasons for all agents plus started and clustered events');
    
    const types = events.map(e => e.type);
    assert.ok(types.includes('swarm.premortem_started'));
    assert.ok(types.includes('swarm.premortem_reason'));
    assert.ok(types.includes('swarm.premortem_clustered'));
    
    const clusteredEv = events.find(e => e.type === 'swarm.premortem_clustered');
    assert.ok(clusteredEv?.payload.clusters.length === 5, 'Top 5 failure clusters must be generated');
  });

  test('TeamProfile export, import, and defaults', () => {
    const def = getDefaultProfile();
    assert.equal(def.theme, 'dark');
    assert.deepEqual(def.agentNames, {});
    
    def.agentNames['W_0'] = 'Alex Chen';
    def.theme = 'blueprint';
    def.avatarTraits['W_0'] = { skin: '#ffdbac', hair: '#090806', clothing: '#2e4482' };
    
    const exported = exportTeamProfile(def);
    assert.ok(typeof exported === 'string');
    
    const imported = importTeamProfile(exported);
    assert.ok(imported !== null);
    assert.equal(imported?.agentNames['W_0'], 'Alex Chen');
    assert.equal(imported?.theme, 'blueprint');
    assert.equal(imported?.avatarTraits['W_0'].clothing, '#2e4482');
  });
});
