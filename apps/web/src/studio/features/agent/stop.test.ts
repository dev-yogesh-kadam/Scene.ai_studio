// Task 42: the agent's Stop says what happened to every shot. Each outcome's words, the one-line summary, the summary
// kept with the turn (there after a refresh, read again as the last jobs end), a Stop with no connection that says
// so, and Try again.

import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { AgentChat } from './chat';
import type { Run } from './types';

const api = vi.fn();
vi.mock('../../../common/api', async () => {
  const real = await vi.importActual<typeof import('../../../common/api')>('../../../common/api');
  return { ...real, api: (...args: unknown[]) => api(...args) };
});

const { ApiError } = await import('../../../common/api');
const { NOT_REACHED, followStops, outcomeWords, stopEverything, stopSummary } = await import('./stop');
type Entry = import('./stop').StopEntry;
type Saved = import('./stop').SavedStop;

const entry = (name: string, outcome: Entry['outcome'], credits: number, extra: Partial<Entry> = {}): Entry => ({
  plan: 7,
  step: 0,
  name,
  job: name + '-job',
  outcome,
  credits,
  ...extra,
});

// stored units: 10 make a credit (common/format shownCredits)
const SIX: Entry[] = [
  entry('ready', 'ready', 400),
  entry('waits', 'cancelled', 400),
  entry('local', 'stopping', 400),
  entry('sent', 'sent', 400),
  entry('broken', 'not_stopped', 400, { reason: 'The queue did not answer.' }),
  entry('later', 'not_started', 0, { job: null }),
];

describe('the words of each outcome', () => {
  it('says each as the table does, with the real credits', () => {
    expect(SIX.map(outcomeWords)).toEqual([
      'Ready in the Library',
      'Cancelled, 40 credits returned',
      'Stopping, 40 credits come back when it has stopped',
      'Already being made. It will be charged (40 credits) and go into the Library',
      'Not stopped: The queue did not answer',
      'Not started, nothing charged',
    ]);
    expect(outcomeWords(entry('free', 'cancelled', 0))).toBe('Cancelled, nothing charged');
    expect(outcomeWords(entry('gone', 'failed', 400))).toBe('Not made, 40 credits returned');
  });

  it('sums them up in one line', () => {
    const saved: Saved = {
      at: 1,
      plans: [7],
      jobs: [],
      entries: [
        entry('a', 'not_started', 0),
        entry('b', 'not_started', 0),
        entry('c', 'not_started', 0),
        entry('d', 'cancelled', 400),
        entry('e', 'sent', 400),
        entry('f', 'sent', 400),
      ],
      planStates: [{ id: 7, state: 'stopped', returned: 800, pending: false }],
    };
    expect(stopSummary(saved)).toBe(
      'Stopped. 3 shots not started, 1 cancelled, 2 are still being made and will be charged 80 credits. 120 credits returned.',
    );
    const pending = { ...saved, planStates: [{ id: 7, state: 'stopping', returned: 0, pending: true }] };
    expect(stopSummary(pending)).toBe(
      "Stopped. 3 shots not started, 1 cancelled, 2 are still being made and will be charged 80 credits. 40 credits returned. The plan's unused credits come back when it has ended.",
    );
    // a clip that was sent and finished later: ready, and what it was charged (review fix 8)
    expect(stopSummary({ ...saved, entries: [entry('x', 'ready', 400)], planStates: [] })).toBe(
      'Stopped. 1 shot ready, charged 40 credits.',
    );
    expect(stopSummary({ ...saved, entries: [entry('x', 'ready', 0)], planStates: [] })).toBe('Stopped. 1 shot ready.');
    // only what was given back since this Stop counts (review fix 4): an earlier refund is not "returned"
    expect(stopSummary({ ...saved, entries: [entry('d', 'cancelled', 400, { returned: 0 })], planStates: [] })).toBe(
      'Stopped. 1 shot cancelled.',
    );
  });
});

function chatWith(runs: Run[], jobs: { id: string; status: string }[] = []) {
  const chat = {
    runs,
    jobs,
    plans: new Map(),
    working: true,
    halted: false,
    stopping: false,
    stopFailed: null,
    readOnly: false,
    saved: 0,
    changes: 0,
    env: { queued: () => {} },
    activeJobs: () => ['retake-job'],
    jobOf: (id: string | null) => jobs.find((j) => j.id === id),
    save() {
      this.saved++;
      return Promise.resolve(true);
    },
    changed() {
      this.changes++;
    },
  };
  return chat as unknown as AgentChat & { saved: number };
}

const turn = (plan: number, extra: Partial<Run> = {}) =>
  ({
    plan,
    planState: 'running',
    state: 'approved',
    steps: [{ name: 'shot', job: 'local-job', earlier: [{ job: 'retake-job' }] }],
    ui: {},
    ...extra,
  }) as unknown as Run;

const flush = () => new Promise((r) => setTimeout(r, 0));

describe('Stop', () => {
  beforeEach(() => api.mockReset());

  it('sends one stop for the plans and retakes, and keeps the answer with the turn', async () => {
    const run = turn(7);
    const chat = chatWith([run]);
    let finish: (v: unknown) => void = () => {};
    api.mockReturnValueOnce(new Promise((r) => (finish = r)));
    const going = stopEverything(chat);
    expect(chat.stopping).toBe(true); // "Stopping…": pressed again, nothing more is sent
    await stopEverything(chat);
    expect(api).toHaveBeenCalledTimes(1);
    expect(api).toHaveBeenCalledWith('/api/agent/stop', {
      method: 'POST',
      json: { plans: [7], jobs: ['retake-job'] },
    });
    finish({
      at: 100,
      entries: [...SIX, entry('retake', 'cancelled', 400, { plan: null, step: null, job: 'retake-job' })],
      plans: [{ id: 7, state: 'stopping', returned: 0, pending: true }],
    });
    await going;
    expect(chat.stopping).toBe(false);
    expect(chat.halted).toBe(true);
    expect(run.stop?.entries.map((e) => e.name)).toEqual([...SIX.map((e) => e.name), 'retake']);
    expect(run.stop?.jobs).toEqual(['retake-job']);
    expect(chat.saved).toBe(1); // kept with the conversation: there after a refresh
    // what a refresh reads back is the saved turn: the same summary
    const reloaded = JSON.parse(JSON.stringify(run)) as Run;
    expect(stopSummary(reloaded.stop!)).toBe(stopSummary(run.stop!));
  });

  it("says when Stop didn't reach the studio, and Try again sends it again", async () => {
    const run = turn(7);
    const chat = chatWith([run]);
    api.mockRejectedValueOnce(new ApiError(0, 'Failed to fetch'));
    await stopEverything(chat);
    expect(chat.stopFailed?.text).toBe(NOT_REACHED);
    expect(chat.stopFailed?.run).toBe(run);
    expect(run.stop).toBeUndefined(); // nothing looks stopped
    expect(chat.halted).toBe(false); // and the run carries on here as on the studio (review fix 1)
    api.mockRejectedValueOnce(new ApiError(502, 'Bad gateway'));
    await stopEverything(chat, chat.stopFailed!.targets);
    expect(chat.stopFailed?.text).toBe(NOT_REACHED);
    api.mockResolvedValueOnce({ at: 5, entries: [entry('local', 'stopping', 400)], plans: [] });
    await stopEverything(chat, chat.stopFailed!.targets);
    expect(chat.stopFailed).toBeNull();
    expect(run.stop?.entries[0].outcome).toBe('stopping');
    expect(chat.halted).toBe(true);
  });

  it('with no turn to show it under, a failed Stop has no run (the box says it)', async () => {
    const chat = chatWith([]);
    api.mockRejectedValueOnce(new ApiError(0, 'Failed to fetch'));
    await stopEverything(chat, { plans: [], jobs: ['retake-job'] });
    expect(chat.stopFailed?.run).toBeNull();
    expect(chat.stopFailed?.text).toBe(NOT_REACHED);
  });

  it('a second Stop of the same plan counts from the first one: sent as since, the first time kept', async () => {
    const first: Saved = { at: 50, plans: [7], jobs: [], entries: [entry('local', 'stopping', 400)], planStates: [] };
    const run = turn(7, { stop: first });
    const chat = chatWith([run]);
    api.mockResolvedValueOnce({
      at: 50,
      entries: [entry('local', 'cancelled', 400, { returned: 400 })],
      plans: [{ id: 7, state: 'stopped', returned: 0, pending: false }],
    });
    await stopEverything(chat, { plans: [7], jobs: [] });
    expect(api).toHaveBeenCalledWith('/api/agent/stop', { method: 'POST', json: { plans: [7], jobs: [], since: 50 } });
    expect(run.stop?.at).toBe(50);
    expect(stopSummary(run.stop!)).toBe('Stopped. 1 shot cancelled. 40 credits returned.');
  });

  it('a refusal says the reason', async () => {
    const chat = chatWith([turn(7)]);
    api.mockRejectedValueOnce(new ApiError(404, 'No such plan.'));
    await stopEverything(chat);
    expect(chat.stopFailed?.text).toBe('Not stopped: No such plan.');
  });

  it('reads the summary again once after a refresh and when a shot ends, and corrects it', async () => {
    const saved: Saved = {
      at: 100,
      plans: [7],
      jobs: [],
      entries: [entry('local', 'stopping', 400), entry('sent', 'sent', 400)],
      planStates: [{ id: 7, state: 'stopping', returned: 0, pending: true }],
    };
    const run = turn(7, { stop: saved });
    const jobs = [
      { id: 'local-job', status: 'running' },
      { id: 'sent-job', status: 'running' },
    ];
    const chat = chatWith([run], jobs);
    api.mockResolvedValue({ at: 100, entries: saved.entries, plans: saved.planStates });
    followStops(chat); // after a refresh: read once
    await flush();
    expect(api).toHaveBeenCalledTimes(1);
    expect(api).toHaveBeenCalledWith('/api/agent/stop/report', {
      method: 'POST',
      json: { plans: [7], jobs: [], at: 100 },
    });
    followStops(chat);
    await flush();
    followStops(chat); // nothing moved: not read again
    await flush();
    expect(api.mock.calls.length).toBeLessThanOrEqual(2);
    const before = api.mock.calls.length;
    jobs[0].status = 'cancelled';
    jobs[1].status = 'done';
    api.mockResolvedValue({
      at: 100,
      entries: [entry('local', 'cancelled', 400), entry('sent', 'ready', 400)],
      plans: [{ id: 7, state: 'stopped', returned: 0, pending: false }],
    });
    followStops(chat);
    await flush();
    expect(api.mock.calls.length).toBe(before + 1);
    expect(stopSummary(run.stop!)).toBe('Stopped. 1 shot cancelled, 1 ready, charged 40 credits. 40 credits returned.');
    followStops(chat); // nothing open any more: never read again
    await flush();
    expect(api.mock.calls.length).toBe(before + 1);
  });
});
