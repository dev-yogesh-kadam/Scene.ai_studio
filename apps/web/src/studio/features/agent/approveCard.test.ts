// Approving a plan after its card was changed (actions.ts): a refused change or a partial "Use for all" never turns
// Approve into a resume; the total the card showed goes with it; a 409 "The price increased" puts the plan back on its
// card, priced again; and the note box never approves, whatever it says.

import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '@scene/shared/api/client';
import type { AgentChat } from './chat';
import type { Run, Step } from './types';

const calls = { make: [] as unknown[], start: [] as unknown[][], step: [] as unknown[][] };
let refuse409 = false;
vi.mock('@scene/shared/api/agent', () => ({
  animate: vi.fn(),
  compactSession: vi.fn(),
  getPlan: vi.fn(),
  rateItem: vi.fn(),
  reroll: vi.fn(),
  stopPlan: vi.fn(),
  storyboard: vi.fn(),
  makePlan: (json: unknown) => {
    calls.make.push(json);
    return Promise.resolve({ id: 7 });
  },
  startPlan: (...args: unknown[]) => {
    calls.start.push(args);
    if (refuse409) return Promise.reject(new ApiError(409, 'The price increased. Review the updated plan.'));
    return Promise.resolve({ id: 7, state: 'running', steps: [] });
  },
  changeStep: (step: Step, change: Record<string, unknown>) => {
    calls.step.push([step.name, change]);
    if (change.ratio === '4:3') return Promise.reject(new Error('Kling 4.0 has no 4:3.'));
    return Promise.resolve({ ...step, credits: (step.credits || 0) + 5 });
  },
}));

const { approve, revise } = await import('./actions');
const { applyToAll, changeStep } = await import('./cardChanges');

function chatFor() {
  const sent: unknown[] = [];
  const chat = {
    working: false,
    halted: false,
    busy: false,
    credits: 1000,
    talk: 'tab1',
    plans: new Map(),
    sent,
    env: { project: () => 1, queued: () => {}, onJobs: () => {} },
    changed: () => {},
    save: () => Promise.resolve(true),
    work: () => {},
    startedJobs: () => [],
    send: (typed: unknown) => {
      sent.push(typed);
      return Promise.resolve();
    },
  };
  return chat as unknown as AgentChat & { sent: unknown[] };
}

const step = (name: string, extra: Partial<Step> = {}): Step => ({
  name,
  kind: 'video',
  credits: 40,
  workflow_title: 'Seedance 2.5',
  settings: { workflow: 'video/@seedance_2_5' },
  current: { ratio: '16:9', orientation: 'landscape', resolution: 480, duration: 6, sound: 'off' },
  menu: { workflows: [], shapes: true, ratios: ['16:9', '9:16', '4:3'], resolutions: [480], durations: [6] },
  ...extra,
});
const plan = (...steps: Step[]): Run =>
  ({ instruction: '', reply: '', steps, total: 80, state: 'proposed', at: 0, ui: {} }) as unknown as Run;

beforeEach(() => {
  calls.make.length = 0;
  calls.start.length = 0;
  calls.step.length = 0;
  refuse409 = false;
});

describe('approving after a change on the card', () => {
  it('a refused change: Approve approves (not resume) and sends the price shown', async () => {
    const chat = chatFor();
    const run = plan(step('One'), step('Two'));
    await changeStep(chat, run, 0, { ratio: '4:3', orientation: 'landscape' });
    expect(run.steps[0].cardError).toBe('Kling 4.0 has no 4:3.');
    expect(run.steps[0].error).toBeUndefined();
    await approve(chat, run);
    expect(calls.make).toHaveLength(1);
    expect(calls.start).toEqual([[7, false, false, 80]]); // approve, not resume; the total the card showed
    expect(run.state).toBe('approved');
  });

  it('a partial "Use for all": the plan still runs at the price shown', async () => {
    const chat = chatFor();
    const started = step('Start', { start: { id: 3, name: 'First' } });
    const run = plan(step('One', { current: { ...step('x').current, ratio: '9:16' } }), step('Two'), started);
    applyToAll(chat, run, 0, 'ratio');
    expect(started.cardError).toMatch(/keeps that picture's shape/);
    await approve(chat, run); // waits for the change of "Two" to be priced
    expect(calls.step).toEqual([['Two', { ratio: '9:16', orientation: 'portrait' }]]);
    expect(run.total).toBe(40 + 45 + 40);
    expect(calls.start).toEqual([[7, false, false, 125]]);
  });

  it('a 409 puts the plan back on its card and prices every step again', async () => {
    const chat = chatFor();
    const run = plan(step('One'), step('Two'));
    refuse409 = true;
    await approve(chat, run);
    expect(run.state).toBe('proposed');
    expect(run.plan).toBeUndefined();
    expect(chat.working).toBe(false);
    await new Promise((r) => setTimeout(r, 0));
    expect(calls.step).toEqual([
      ['One', {}],
      ['Two', {}],
    ]);
  });
});

describe('the note box', () => {
  it('"ok" there is a change for the agent, never an approval', async () => {
    const chat = chatFor();
    const run = plan(step('One'));
    run.ui.note = 'ok';
    await revise(chat, run);
    expect(calls.start).toEqual([]);
    expect(run.state).toBe('dismissed');
    expect((chat.sent[0] as { text: string }).text).toBe('Change the plan you just proposed (it was not run): ok');
  });

  it('a note sent while a change is priced waits for it, then goes with the settings chosen', async () => {
    const chat = chatFor();
    const run = plan(step('One'));
    void changeStep(chat, run, 0, { duration: 6 }, { hand: true });
    run.ui.note = 'brighter';
    await revise(chat, run);
    expect((chat.sent[0] as { text: string }).text).toContain('- step 1 “One”: 6 s');
  });
});
