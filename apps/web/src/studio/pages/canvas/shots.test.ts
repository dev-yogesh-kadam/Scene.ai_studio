// Task 57: the shot an approval is for is the stack the canvas draws. shots.fixture.json is read here and by the
// server's test (backend/tests/test_approval.py, approval.shot_key): both must find the same stacks. Then: the approved
// take stays on top when a new take arrives and says that newer takes exist, a freely moved stack keeps it, and the
// filter dims the frames of other states on a canvas of 2,000 frames without moving any.

import { describe, expect, it } from 'vitest';
import { dimmedBy } from '../../../common/media/approval';
import type { Item } from '../../../common/media/item';
import { arrange, type CanvasJob } from './arrange';
import { stacked, type KitEntry, type Layout } from './geometry';
import shots from './shots.fixture.json';

type Fixture = {
  items: { id: number; workflow: string; kind: string; settings: Record<string, unknown> }[];
  boards: { name: string; stacks: { group: string; items: number[] }[] }[];
  entries: number[];
  groups: number[][];
  winners: { shot: number[]; winner: number }[];
};
const fixture = shots as Fixture;

const empty: Layout = { rows: [], count: 0, picks: {} };
const base = { entries: [] as KitEntry[], placed: { boards: [] }, project: 1, now: 100000, jobs: [] as CanvasJob[] };
const item = (id: number, extra: Partial<Item> = {}): Item => ({
  id,
  name: `Item ${id}`,
  kind: 'video',
  workflow: 'video/x',
  filename: `${id}.mp4`,
  created: id,
  context: { width: 1280, height: 720 },
  ...extra,
});

describe('the shots of a canvas', () => {
  it('are the stacks the server approves against (shots.fixture.json)', () => {
    const items = [...fixture.items].reverse().map((i) => item(i.id, { ...i, name: `Item ${i.id}` }));
    const entries = fixture.entries.map((id, n) => ({
      id: 500 + n,
      name: 'Hero',
      kind: 'image',
      item: id,
      tag: 'character',
    }));
    const { spots } = arrange({ ...base, layout: empty, items, entries, placed: { boards: fixture.boards } });
    const groups = new Map<string, number[]>();
    for (const i of fixture.items) {
      const key = spots.get(i.id)?.stack?.key;
      if (key) groups.set(key, [...(groups.get(key) ?? []), i.id]);
    }
    const found = [...groups.values()]
      .filter((g) => g.length > 1)
      .map((g) => [...g].sort((a, b) => a - b))
      .sort((a, b) => a[0] - b[0]);
    expect(found).toEqual([...fixture.groups].sort((a, b) => a[0] - b[0]));
  });

  it('keep the approved take on top of a stack when a new take arrives, saying newer ones exist', () => {
    const placed = { boards: [{ name: 'Characters', stacks: [{ group: 'hero', items: [3, 2, 1] }] }] };
    const takes = [3, 2, 1].map((id) => item(id, { kind: 'image', settings: { board: 'Characters' } }));
    takes[2] = { ...takes[2], approval: 'approved' }; // take 1 approved
    const { spots } = arrange({ ...base, layout: empty, items: takes, placed });
    expect(spots.get(1)).toMatchObject({ depth: 0, newer: 2 });
    expect(spots.get(3)?.depth).toBeGreaterThan(0);
    // a new take comes: the approved one stays on top
    const more = { boards: [{ name: 'Characters', stacks: [{ group: 'hero', items: [4, 3, 2, 1] }] }] };
    const next = arrange({
      ...base,
      layout: empty,
      items: [item(4, { kind: 'image', settings: { board: 'Characters' } }), ...takes],
      placed: more,
    });
    expect(next.spots.get(1)).toMatchObject({ depth: 0, newer: 3 });
    expect(next.spots.get(4)?.depth).toBeGreaterThan(0);
    // the user may still put another on top to look at it
    const picked = { ...empty, picks: { 'board:Characters:hero': { key: 4, count: 4 } } };
    expect(
      arrange({
        ...base,
        layout: picked,
        items: next.layout && [item(4, { kind: 'image', settings: { board: 'Characters' } }), ...takes],
        placed: more,
      }).spots.get(4)?.depth,
    ).toBe(0);
  });

  it('put the approved take of a numbered shot first in its row, and a re-render of the final cut under it', () => {
    const takes = [
      item(3, { settings: { shot_number: 1 } }),
      item(2, { settings: { shot_number: 1 }, approval: 'approved' }),
      item(1, { settings: { shot_number: 1 } }),
    ];
    const { spots } = arrange({ ...base, layout: empty, items: takes });
    expect(spots.get(2)).toMatchObject({ x: 0, newer: 1 });
    expect(spots.get(3)?.x).toBeGreaterThan(0);
    const cuts = [
      item(11, { workflow: 'edit/film', settings: {} }),
      item(10, { workflow: 'edit/film', settings: {}, approval: 'approved' }),
    ];
    const placed = { boards: [{ name: 'Final video', stacks: [{ group: 'final', items: [11, 10] }] }] };
    const film = arrange({ ...base, layout: empty, items: cuts, placed });
    expect(film.spots.get(10)).toMatchObject({ depth: 0, newer: 1 });
    expect(film.spots.get(11)?.depth).toBe(1);
  });

  it('keep the approved take on top of a stack moved freely', () => {
    const placed = { boards: [{ name: 'Characters', stacks: [{ group: 'hero', items: [2, 1] }] }] };
    const takes = [
      item(2, { kind: 'image', settings: { board: 'Characters' } }),
      item(1, { kind: 'image', settings: { board: 'Characters' }, approval: 'approved' }),
    ];
    const free = { 'stack:board:Characters:hero': { x: 5000, y: 4000, z: 1, at: 1 } };
    const { spots } = arrange({ ...base, layout: empty, items: takes, placed, free });
    expect(spots.get(1)).toMatchObject({ depth: 0, newer: 1 });
  });
});

describe('two approved takes in one shot (its stack changed after the approvals)', () => {
  it('the latest approved counts, as on the server (shots.fixture.json winners), and both say so', () => {
    const items = [...fixture.items].reverse().map((i) => item(i.id, { ...i, name: `Item ${i.id}` }));
    const entries = fixture.entries.map((id, n) => ({
      id: 500 + n,
      name: 'Hero',
      kind: 'image',
      item: id,
      tag: 'character',
    }));
    const { spots } = arrange({ ...base, layout: empty, items, entries, placed: { boards: fixture.boards } });
    for (const { shot, winner } of fixture.winners) {
      expect(spots.get(winner)).toMatchObject({ x: 0, approvedTakes: 2, newer: 2 });
      const others = shot.filter((id) => id !== winner);
      for (const id of others) expect(spots.get(id)?.x).toBeGreaterThan(0);
      expect(spots.get(others[0])?.newer).toBeUndefined();
    }
  });

  it('on a board stack too', () => {
    const at: Record<number, number> = { 3: -1, 2: 100, 1: 200 };
    expect(stacked(empty, 'board:x:y', [3, 2, 1], (k) => at[k as number])[0]).toBe(1);
    expect(stacked(empty, 'board:x:y', [3, 2, 1], (k) => (k === 3 ? -1 : 50))[0]).toBe(2); // the same time: the higher id
  });
});

describe('the state filter', () => {
  it('dims the frames of other states on a canvas of 2,000 frames and moves none', () => {
    const states = ['draft', 'review', 'changes', 'approved'];
    const items = Array.from({ length: 2000 }, (_, n) => item(2000 - n, { approval: states[n % 4], kind: 'image' }));
    const before = arrange({ ...base, layout: empty, items });
    const started = performance.now();
    const dim = dimmedBy('approved', items);
    const took = performance.now() - started;
    expect(dim.size).toBe(1500);
    expect(items.filter((i) => !dim.has(i.id)).every((i) => i.approval === 'approved')).toBe(true);
    expect(took).toBeLessThan(50);
    expect(dimmedBy('all', items).size).toBe(0);
    // the filter is not part of what arrange reads: every frame is where it was
    const after = arrange({ ...base, layout: empty, items });
    for (const i of items) expect(after.spots.get(i.id)).toEqual(before.spots.get(i.id));
  });
});
