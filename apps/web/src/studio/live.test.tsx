// useStudioLive with liveJobs.ts and liveItems.ts loaded apart (Task 47): what is heard before they are here waits for
// them, in order; an old connection's or an unmounted page's waiting messages are never put in; a failed load is tried
// again on the next message.

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { renderHook } from '@testing-library/react';
import type { ReactNode } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { LiveMessage } from '@scene/shared/live';
import type { Job } from '@scene/shared/types/api';

type Gate = { promise: Promise<void>; open: () => void; fail: () => void };
const gate = (): Gate => {
  let open = () => {};
  let fail = () => {};
  const promise = new Promise<void>((resolve, reject) => {
    open = resolve;
    fail = () => reject(new Error('chunk failed'));
  });
  promise.catch(() => {}); // a gate failed before its import asks for it is not an unhandled rejection
  return { promise, open, fail };
};

type LiveOptions = {
  onMessage: (m: LiveMessage) => void;
  onGap: () => void;
  onReconnect: () => void;
  pollJobs: () => Promise<void>;
};

const t = vi.hoisted(() => ({
  jobsGates: [] as Gate[], // one per import('./liveJobs') the page makes
  itemsGates: [] as Gate[],
  jobBatches: [] as LiveMessage[][],
  itemCalls: [] as number[][],
  listsOld: 0,
  options: null as LiveOptions | null,
  jobsAnswer: null as Promise<{ jobs: Job[] }> | null,
}));

vi.mock('@scene/shared/live', () => ({
  startLive: (options: LiveOptions) => {
    t.options = options;
    return { stop: () => {}, sayPage: () => {} };
  },
}));
vi.mock('@scene/shared/monitor', () => ({ pageShown: () => {}, startMonitoring: () => () => {} }));
vi.mock('../common/api', () => ({
  api: (path: string) => (path === '/api/jobs' && t.jobsAnswer ? t.jobsAnswer : new Promise(() => {})),
}));
vi.mock('./session', () => ({ useSession: () => ({ setUser: () => {} }) }));
vi.mock('react-router', () => ({ useLocation: () => ({ pathname: '/' }) }));

const job = (id: string, status: Job['status'] = 'running', created = 1) => ({ id, status, created }) as Job;

const flush = () => new Promise((done) => setTimeout(done, 0));
/** Let the batcher hand over what it holds (it waits for a frame, at most 250 ms). */
const heard = () => new Promise((done) => setTimeout(done, 300));

async function mount() {
  const live = await import('./live');
  const client = new QueryClient();
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  const hook = renderHook(() => live.useStudioLive(), { wrapper });
  const say = (m: LiveMessage) => t.options!.onMessage(m);
  const jobs = () => client.getQueryData<Job[]>(live.JOBS);
  return { client, hook, say, jobs, options: () => t.options! };
}

beforeEach(() => {
  vi.resetModules(); // the loaded code is kept at module level: each test starts with none of it
  // registered again for each test (vi.mock's factory would run once for the file), each import behind its gate
  vi.doMock('./liveJobs', async () => {
    const gate = t.jobsGates.shift();
    if (gate) await gate.promise;
    const real = await vi.importActual<typeof import('./liveJobs')>('./liveJobs');
    return {
      applyJobMessages: (was: Job[] | undefined, batch: LiveMessage[]) => {
        t.jobBatches.push(batch);
        return real.applyJobMessages(was, batch);
      },
    };
  });

  vi.doMock('./liveItems', async () => {
    const gate = t.itemsGates.shift();
    if (gate) await gate.promise;
    return {
      applyItemEvents: async (_client: unknown, events: { id: number }[]) => {
        t.itemCalls.push(events.map((e) => e.id));
      },
      libraryListsOld: () => {
        t.listsOld += 1;
      },
    };
  });
  t.jobsGates = [];
  t.itemsGates = [];
  t.jobBatches = [];
  t.itemCalls = [];
  t.listsOld = 0;
  t.options = null;
  t.jobsAnswer = null;
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe('liveJobs.ts loaded when first wanted', () => {
  it('puts in the jobs heard and fetched before it came, in the order they came, at once', async () => {
    const jobsGate = gate();
    t.jobsGates.push(jobsGate);
    let answer: (found: { jobs: Job[] }) => void = () => {};
    t.jobsAnswer = new Promise((resolve) => (answer = resolve));
    const page = await mount();
    page.say({ jobs: [job('a'), job('b')] }); // the connection's first message: the whole list
    await heard();
    page.say({ job: [job('a', 'done')] });
    await heard();
    answer({ jobs: [job('a', 'done'), job('b'), job('c', 'queued', 0)] }); // fetched, after both
    await flush();
    page.say({ job: [{ id: 'b', gone: true }] });
    await heard();
    expect(page.jobs()).toBeUndefined(); // nothing yet: the code is not here
    expect(t.jobBatches).toEqual([]);

    jobsGate.open();
    await vi.waitFor(() => expect(t.jobBatches.length).toBe(1));
    expect(t.jobBatches[0]).toEqual([
      { jobs: [job('a'), job('b')] },
      { job: [job('a', 'done')] },
      { jobs: [job('a', 'done'), job('b'), job('c', 'queued', 0)] },
      { job: [{ id: 'b', gone: true }] },
    ]);
    expect(page.jobs()!.map((j) => [j.id, j.status])).toEqual([
      ['a', 'done'],
      ['c', 'queued'],
    ]);

    page.say({ job: [job('c', 'running', 0)] }); // once here, what is heard goes in with its own batch
    await vi.waitFor(() => expect(t.jobBatches.length).toBe(2));
    expect(page.jobs()!.find((j) => j.id === 'c')!.status).toBe('running');
    page.hook.unmount();
  });

  it('never puts in what waited once the page is gone', async () => {
    const jobsGate = gate();
    t.jobsGates.push(jobsGate);
    const page = await mount();
    page.say({ jobs: [job('a')] });
    await heard();
    page.hook.unmount();
    jobsGate.open();
    await flush();
    await flush();
    expect(t.jobBatches).toEqual([]);
    expect(page.jobs()).toBeUndefined();
  });

  it('tries a failed load again when the next jobs are heard, not in a loop, and loses nothing', async () => {
    const first = gate();
    const second = gate();
    t.jobsGates.push(first, second);
    const page = await mount();
    page.say({ jobs: [job('a')] });
    await heard();
    first.fail();
    await flush();
    await flush();
    expect(t.jobBatches).toEqual([]);
    await heard(); // no new load by itself: the second gate is still waiting to be asked for
    expect(t.jobsGates).toEqual([second]);

    page.say({ job: [job('a', 'done')] }); // asked again
    await heard();
    expect(t.jobsGates).toEqual([]);
    second.open();
    await vi.waitFor(() => expect(t.jobBatches.length).toBe(1));
    expect(t.jobBatches[0]).toEqual([{ jobs: [job('a')] }, { job: [job('a', 'done')] }]);
    expect(page.jobs()!.map((j) => j.status)).toEqual(['done']);
    page.hook.unmount();
  });
});

describe('liveItems.ts loaded when first wanted', () => {
  it('keeps the item events in the order heard across the load', async () => {
    const itemsGate = gate();
    t.itemsGates.push(itemsGate);
    const page = await mount();
    page.say({ items: [{ id: 1 }] });
    await heard();
    page.say({ items: [{ id: 2 }, { id: 3 }] });
    await heard();
    page.say({ items: [{ id: 4 }] });
    await heard();
    expect(t.itemCalls).toEqual([]);
    itemsGate.open();
    await vi.waitFor(() => expect(t.itemCalls.length).toBe(3));
    expect(t.itemCalls).toEqual([[1], [2, 3], [4]]);
    page.say({ items: [{ id: 5 }] });
    await vi.waitFor(() => expect(t.itemCalls.length).toBe(4));
    expect(t.itemCalls[3]).toEqual([5]);
    page.hook.unmount();
  });

  it("puts in none of an old connection's waiting events after a reconnect", async () => {
    const itemsGate = gate();
    t.itemsGates.push(itemsGate);
    const page = await mount();
    page.say({ items: [{ id: 1 }] });
    await heard();
    page.options().onReconnect();
    page.say({ items: [{ id: 2 }] });
    await heard();
    itemsGate.open();
    await vi.waitFor(() => expect(t.itemCalls.length).toBe(1));
    await heard();
    expect(t.itemCalls).toEqual([[2]]); // event 1 belonged to the old connection
    expect(t.listsOld).toBe(1); // the reconnect marks the lists old instead
    page.hook.unmount();
  });

  it('tries a failed load again on the next event, and marks the lists old for the events it missed', async () => {
    const first = gate();
    t.itemsGates.push(first);
    const page = await mount();
    first.fail(); // the load as the studio starts fails
    await flush();
    t.itemsGates.push(gate()); // the event's own try: fails too (and the lists cannot be marked old: no code)
    t.itemsGates[0].fail();
    t.itemsGates.push(gate()); // ... and listsOld's
    t.itemsGates[1].fail();
    page.say({ items: [{ id: 1 }] });
    await heard();
    await flush();
    expect(t.itemCalls).toEqual([]);
    expect(t.listsOld).toBe(0);
    await heard(); // no load by itself
    expect(t.itemsGates).toEqual([]);

    const ok = gate();
    t.itemsGates.push(ok);
    page.say({ items: [{ id: 2 }] });
    await heard();
    ok.open();
    await vi.waitFor(() => expect(t.itemCalls).toEqual([[2]]));
    expect(t.listsOld).toBe(1); // event 1 was missed: every list is read again
    page.hook.unmount();
  });
});
