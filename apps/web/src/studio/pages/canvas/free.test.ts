import { describe, expect, it } from 'vitest';
import type { Item } from '../../../common/media/item';
import { arrange, dropInto, gapAt, gapLine, type CanvasJob } from './arrange';
import baseline from './free.baseline.json';
import { fixture } from './free.fixture';
import { dropTarget } from './free';
import { FRAME, GAP, type KitEntry, type Layout } from './geometry';
import type { Free } from './marks';

const item = (id: number, extra: Partial<Item> = {}): Item => ({
  id,
  name: `Item ${id}`,
  kind: 'image',
  workflow: 'image/flux',
  filename: `${id}.png`,
  created: id,
  context: { width: 1600, height: 900 },
  ...extra,
});
const job = (id: string, extra: Partial<CanvasJob> = {}) =>
  ({ id, name: id, workflow: 'image/flux', status: 'running', created: 10, project_id: 1, ...extra }) as CanvasJob;
const base = { entries: [] as KitEntry[], placed: { boards: [] }, project: 1, now: 1000, jobs: [] as CanvasJob[] };
const empty: Layout = { rows: [], count: 0, picks: {} };
const F = (x: number, y: number, z = 1, at = 0, after?: number): Free => ({
  x,
  y,
  z,
  at,
  ...(after ? { after } : {}),
});
/** Only what arrange() gave before free frames: the fields added since (a spot's home and shot name, a board's id)
 *  left out. */
const plain = (a: ReturnType<typeof arrange>) =>
  JSON.parse(
    JSON.stringify({
      ...a,
      spots: [...a.spots.entries()].map(([key, spot]) => {
        const { home, shot, ...rest } = spot;
        void home;
        void shot;
        return [key, rest];
      }),
      onBoard: [...a.onBoard.entries()],
      cards: a.cards.map(({ id, ...rest }) => (void id, rest)),
    }),
  ) as unknown;
const pick = (spot: object | undefined) => {
  const { x, y, free, name } = (spot ?? {}) as { x?: number; y?: number; free?: boolean; name?: string };
  return { x, y, free, name };
};

describe('frames moved freely', () => {
  const items = [item(3), item(2), item(1)];

  it('opens a canvas with no marks exactly as before free frames existed', () => {
    // free.baseline.json: what arrange() gave for this canvas before Task 12 (rows, takes, Outputs, a stack on
    // Characters, NeuralCore files, work in progress)
    for (const free of [undefined, {}]) {
      const now = arrange({ ...fixture, free });
      expect(plain(now)).toEqual(baseline);
      expect([...now.spots.values()].some((s) => s.free || s.kept)).toBe(false);
    }
  });

  it('draws a free frame where it was dropped, keeps its place in its row, and leaves the others where they were', () => {
    const before = arrange({ ...base, layout: empty, items });
    const now = arrange({ ...base, layout: before.layout, items, free: { '2': F(-2000, 3000, 4) } });
    expect(now.layout).toEqual(before.layout); // still in its shot: "Put back" returns it there
    expect(pick(now.spots.get(2))).toEqual({ x: -2000, y: 3000, free: true, name: 'Shot 2 · Take 1' });
    expect(now.spots.get(1)).toEqual(before.spots.get(1));
    expect(now.spots.get(3)).toEqual(before.spots.get(3));
    expect(now.bands).toEqual(before.bands);
  });

  it('puts the one moved last on top, above every frame in a row or on a board', () => {
    const now = arrange({ ...base, layout: empty, items, free: { '1': F(0, 0, 7), '3': F(10, 10, 2) } });
    const z1 = now.spots.get(1)!.z!;
    const z3 = now.spots.get(3)!.z!;
    expect(z1).toBeGreaterThan(z3);
    expect(z3).toBeGreaterThan(4); // a stack's frames go up to 4
  });

  it('keeps the place of something not on the canvas (yet) without drawing it', () => {
    const now = arrange({ ...base, layout: empty, items, free: { '99': F(0, 0), 'kit:5': F(1, 1) } });
    expect(now.spots.has(99)).toBe(false);
    expect(now.spots.has('kit:5')).toBe(false);
  });

  it('moves a frame from Outputs and a NeuralCore file out of their boards, their board and shot as they were', () => {
    const outputs = { boards: [{ name: 'Outputs', stacks: [{ group: 's1', items: [6] }] }] };
    const shot = item(6, { settings: { shot_number: 1 } });
    const entry: KitEntry = { id: 5, name: 'Ada', kind: 'image', tag: 'character', url: '/x.png' };
    const before = arrange({ ...base, layout: empty, items: [shot], entries: [entry], placed: outputs });
    expect(before.spots.get(6)).toMatchObject({ board: true, output: true, home: 'outputs', shot: 'Shot 1' });
    expect(before.spots.get('kit:5')).toMatchObject({ board: true, home: 'character' });
    const free = { '6': F(900, 900, 1), 'kit:5': F(-900, 900, 2) };
    const now = arrange({ ...base, layout: empty, items: [shot], entries: [entry], placed: outputs, free });
    expect(now.spots.get(6)).toMatchObject({
      x: 900,
      y: 900,
      free: true,
      board: true,
      home: 'outputs',
      name: 'Shot 1',
    });
    expect(now.spots.get('kit:5')).toMatchObject({ x: -900, y: 900, free: true, home: 'character' });
    expect(now.onBoard.get(6)?.board).toBe('outputs'); // still on Outputs for everything but where it is drawn
    expect(now.cards).toEqual(before.cards);
  });

  it('draws a new take of a free shot beside it (by id, whatever the clocks say), and work making one too', () => {
    const takes = [item(11, { settings: { shot_number: 2 }, created: 50 })];
    // freed when 11 was the newest of its shot; the page's clock far ahead of the studio's (at 9e9)
    const free = { '11': F(3000, 3000, 1, 9e9, 11) };
    const later = [item(12, { settings: { shot_number: 2 }, created: 70 }), ...takes];
    const making = job('m', { settings: { shot_number: 2 }, created: 80 });
    const now = arrange({ ...base, layout: empty, items: later, jobs: [making], free });
    expect(pick(now.spots.get(12))).toMatchObject({ x: 3000 + FRAME + GAP, y: 3000, free: true });
    expect(now.spots.get(12)!.kept).toBeUndefined(); // beside it, but no place of its own: nothing to put back
    expect(now.spots.get(11)!.kept).toBe(true);
    expect(pick(now.spots.get('job:m'))).toMatchObject({ x: 3000 + 2 * (FRAME + GAP), y: 3000, free: true });
    // a take made before it was freed stays in its row, even with a clock that says otherwise
    const older = [item(10, { settings: { shot_number: 2 }, created: 1e10 }), ...takes];
    expect(arrange({ ...base, layout: empty, items: older, free }).spots.get(10)?.free).toBeUndefined();
  });

  it('keeps a later take beside the take first freed when an older take is freed after it', () => {
    const shot = (id: number) => item(id, { settings: { shot_number: 3 } });
    const items3 = [shot(32), shot(31), shot(30)];
    // 31 freed first (32 not made yet: newest was 31); 32 came; then 30 was freed (newest then 32)
    const free = { '31': F(1000, 1000, 1, 1, 31), '30': F(-1000, 1000, 2, 2, 32) };
    const now = arrange({ ...base, layout: empty, items: items3, free });
    expect(pick(now.spots.get(32))).toMatchObject({ x: 1000 + FRAME + GAP, y: 1000, free: true });
  });

  it('a place kept from before `after` existed counts from its own id', () => {
    const items3 = [item(41, { settings: { shot_number: 4 } }), item(40, { settings: { shot_number: 4 } })];
    const now = arrange({ ...base, layout: empty, items: items3, free: { '40': F(0, 2000) } });
    expect(pick(now.spots.get(41))).toMatchObject({ x: FRAME + GAP, y: 2000, free: true });
  });

  it('moves a stack of takes as one, a take added later with it', () => {
    const placed = { boards: [{ name: 'Characters', stacks: [{ group: 'ada', items: [21, 20] }] }] };
    const two = [item(21), item(20)];
    const stack = 'stack:board:Characters:ada';
    const before = arrange({ ...base, layout: empty, items: two, placed });
    const now = arrange({ ...base, layout: empty, items: two, placed, free: { [stack]: F(500, 500) } });
    const top = before.spots.get(21)!;
    const under = before.spots.get(20)!;
    expect(pick(now.spots.get(21))).toMatchObject({ x: 500, y: 500, free: true });
    expect(pick(now.spots.get(20))).toMatchObject({ x: 500 + under.x - top.x, y: 500 + under.y - top.y, free: true });
    expect(now.spots.get(21)!.z).toBeGreaterThan(now.spots.get(20)!.z!); // the top take over the one behind
    const three = { boards: [{ name: 'Characters', stacks: [{ group: 'ada', items: [22, 21, 20] }] }] };
    const more = arrange({
      ...base,
      layout: empty,
      items: [item(22), ...two],
      placed: three,
      free: { [stack]: F(500, 500) },
    });
    expect(pick(more.spots.get(22))).toMatchObject({ x: 500, y: 500, free: true }); // the new take on top of it
  });
});

describe('what a drop lands on', () => {
  const { bands, cards } = arrange({
    ...base,
    layout: empty,
    items: [item(2), item(1), item(9, { settings: { board: 'Outputs' }, created: 999 })],
  });
  const inRow = { x: 10, y: bands[1].y + 20 };

  it('a shot, the line between two, a board, or the empty canvas', () => {
    expect(dropTarget(bands, cards, inRow, -1).band?.row.id).toBe(bands[1].row.id);
    expect(dropTarget(bands, cards, inRow, 1).gap).toBe(1);
    const outputs = cards.find((c) => c.id === 'outputs')!;
    expect(dropTarget(bands, cards, { x: outputs.x + 5, y: outputs.y + 5 }, -1).card?.id).toBe('outputs');
    const below = { x: 10, y: bands[1].y + bands[1].h + 2000 };
    expect(dropTarget(bands, cards, below, -1)).toEqual({ card: undefined, gap: -1, band: undefined });
    const farRight = { x: 20 * (FRAME + GAP), y: inRow.y };
    expect(dropTarget(bands, cards, farRight, -1).band).toBeUndefined();
  });

  it('a line under the last shot adds a shot at the end; further below, the frame is free', () => {
    const last = bands[bands.length - 1];
    const bottom = last.y + last.h + 24;
    expect(gapAt(bands, bottom + 10)).toBe(bands.length);
    expect(gapLine(bands, bands.length)).toBeGreaterThan(bottom);
    expect(dropTarget(bands, cards, { x: 10, y: bottom + 10 }, gapAt(bands, bottom + 10)).gap).toBe(bands.length);
    expect(gapAt(bands, bottom + 400)).toBe(-1);
    const layout = arrange({ ...base, layout: empty, items: [item(2), item(1)] }).layout;
    const added = dropInto(layout, bands, [1], { x: 0, middle: 0 }, bands.length);
    const kept = added.rows.filter((r) => r.keys.length); // the emptied shot goes when it is arranged
    expect(kept.map((r) => r.keys)).toEqual([[2], [1]]);
    expect(kept[1].id).toBe(added.count); // a new shot, after the last
  });
});
