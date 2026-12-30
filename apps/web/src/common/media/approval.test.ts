// Task 57: what the page offers each project role (every cell of the role table, as approval.py decides it), and how a
// change is asked for: a note for Changes requested, "Approve this take instead?" when another take of the shot is
// approved, and what the server refused (another person won the race, a lock) told, never lost.

import { beforeEach, describe, expect, it, vi } from 'vitest';

class FakeError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}
const calls: { path: string; json?: unknown }[] = [];
const answers = new Map<string, () => Promise<unknown>>();
vi.mock('../api', () => ({
  ApiError: FakeError,
  api: (path: string, options?: { method?: string; json?: unknown }) => {
    calls.push({ path: (options?.method ?? 'GET') + ' ' + path, json: options?.json });
    const found = answers.get((options?.method ?? 'GET') + ' ' + path);
    return found ? found() : Promise.resolve({ ok: true, moved: null });
  },
}));

const { choices, dimmedBy, may, setStates, STATES } = await import('./approval');
type Item = import('./item').Item;
const item = (id: number, approval = 'draft', kind = 'video'): Item => ({
  id,
  name: `Take ${id}`,
  kind,
  workflow: 'video/x',
  filename: `${id}.mp4`,
  created: id,
  approval,
});

describe('the role table, by the page', () => {
  const table: Record<string, Record<string, string[]>> = {
    // role: { state now: what may be set }
    owner: { draft: ['review', 'changes', 'approved'], approved: ['draft', 'review', 'changes'] },
    manager: { draft: ['review', 'changes', 'approved'], approved: ['draft', 'review', 'changes'] },
    creator: { draft: ['review'], review: ['draft'], changes: ['draft', 'review'], approved: [] },
    viewer: { draft: [], review: [], changes: [], approved: [] },
    '': { draft: [], approved: [] }, // a guest is a viewer; someone removed has no role (the page isn't open to them)
  };
  for (const [role, rows] of Object.entries(table))
    for (const [now, allowed] of Object.entries(rows))
      it(`${role || 'no role'} on ${now}: ${allowed.join(', ') || 'nothing'}`, () => {
        expect(choices(role, [item(1, now)])).toEqual(allowed);
        for (const to of STATES) if (to !== now) expect(may(role, now as never, to)).toBe(allowed.includes(to));
      });

  it('offers for several frames what applies to at least one, and nothing for a text', () => {
    expect(choices('creator', [item(1, 'approved'), item(2, 'draft')])).toEqual(['review']);
    expect(choices('manager', [item(1, 'draft', 'text')])).toEqual([]);
  });
});

describe('the filter', () => {
  it('dims every other state and nothing with All', () => {
    const list = [item(1), item(2, 'review'), item(3, 'changes'), item(4, 'approved'), item(5, undefined)];
    expect([...dimmedBy('review', list)]).toEqual([1, 3, 4, 5]);
    expect([...dimmedBy('approved', list)]).toEqual([1, 2, 3, 5]);
    expect(dimmedBy('all', list).size).toBe(0);
  });
});

describe('setting a state', () => {
  beforeEach(() => {
    calls.length = 0;
    answers.clear();
  });
  const quiet = { say: vi.fn(), question: vi.fn(async () => true), noteOf: vi.fn(async () => 'Warmer light') };

  it('asks for a note for Changes requested, once for several, and sends it', async () => {
    const said = vi.fn();
    expect(await setStates([item(1), item(2)], 'changes', { ...quiet, say: said })).toBe(2);
    expect(calls.filter((c) => c.path.startsWith('PUT')).map((c) => c.json)).toEqual([
      { state: 'changes', note: 'Warmer light' },
      { state: 'changes', note: 'Warmer light' },
    ]);
    expect(said).toHaveBeenCalledWith('2 items: Changes requested.');
    expect(await setStates([item(1)], 'changes', { ...quiet, noteOf: async () => null })).toBe(0);
  });

  it('asks before moving the approval from another take, and sends which one it saw', async () => {
    answers.set('GET /api/library/2/state', async () => ({ approved_take: { id: 1, name: 'Take 1' } }));
    const question = vi.fn(async () => true);
    expect(await setStates([item(2)], 'approved', { ...quiet, question })).toBe(1);
    expect(question).toHaveBeenCalledWith(expect.objectContaining({ title: 'Approve this take instead?' }));
    expect(calls.at(-1)).toEqual({ path: 'PUT /api/library/2/state', json: { state: 'approved', replace: 1 } });
    // said no: nothing is sent
    calls.length = 0;
    expect(await setStates([item(2)], 'approved', { ...quiet, question: async () => false })).toBe(0);
    expect(calls.some((c) => c.path.startsWith('PUT'))).toBe(false);
  });

  it('tells who won when two people approved two takes at once', async () => {
    answers.set('PUT /api/library/3/state', () =>
      Promise.reject(new FakeError(409, 'Another take of this shot is approved by Max: "Take 4".')),
    );
    const said = vi.fn();
    expect(await setStates([item(3)], 'approved', { ...quiet, say: said })).toBe(0);
    expect(said).toHaveBeenCalledWith(expect.stringContaining('approved by Max'), true);
  });

  it('skips what is in that state already and what has no state', async () => {
    expect(await setStates([item(1, 'review'), item(2, 'draft', 'text')], 'review', quiet)).toBe(0);
    expect(calls).toEqual([]);
  });
});
