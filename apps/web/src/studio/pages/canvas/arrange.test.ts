import { describe, expect, it } from 'vitest';
import type { Item } from '../../../common/media/item';
import { arrange, dropInto, gapAt, gapLine, inFinal, lineBetween, nudge, type CanvasJob } from './arrange';
import {
  BAR_GAP,
  BAR_H,
  BAR_ROOM,
  FRAME,
  GAP,
  SLATE,
  barBox,
  barFrame,
  readLayout,
  rowName,
  take,
  type Layout,
  type Spot,
} from './geometry';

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

const base = { entries: [], placed: { boards: [] }, project: 1, now: 1000, jobs: [] as CanvasJob[] };
const empty: Layout = { rows: [], count: 0, picks: {} };

describe('arrange', () => {
  it('starts a row for each new item, oldest first, and numbered shots first', () => {
    // the library lists the newest first
    const items = [item(3, { settings: { shot_number: 1 } }), item(2, { settings: { shot_number: 1 } }), item(1)];
    const { layout, spots, bands } = arrange({ ...base, layout: empty, items });
    expect(layout.rows.map((r) => [r.shot ?? null, r.keys])).toEqual([
      [1, [2, 3]],
      [null, [1]],
    ]);
    expect(bands).toHaveLength(2);
    // the takes sit side by side, the newest first, none hidden behind another
    expect(spots.get(3)).toMatchObject({ x: 0, y: 0, depth: 0, label: 'Take 2 of 2' });
    expect(spots.get(2)).toMatchObject({ x: FRAME + GAP, y: 0, depth: 0, label: 'Take 1 of 2' });
    expect(rowName(layout.rows, layout.rows[1])).toBe('Shot 2');
  });

  it('keeps a picked take on top until a new take comes', () => {
    const items = [item(2, { settings: { shot_number: 1 } }), item(1, { settings: { shot_number: 1 } })];
    const picked = { rows: [], count: 0, picks: { 'shot:1': { key: 1, count: 2 } } };
    expect(arrange({ ...base, layout: picked, items }).spots.get(1)?.depth).toBe(0);
    const more = [item(5, { settings: { shot_number: 1 } }), ...items];
    expect(arrange({ ...base, layout: picked, items: more }).spots.get(5)?.depth).toBe(0);
  });

  it("puts work made from a frame into that frame's row, and a finished job's result where the job was", () => {
    const items = [item(2, { settings: { parent: 1 } }), item(1)];
    expect(arrange({ ...base, layout: empty, items }).layout.rows.map((r) => r.keys)).toEqual([[1, 2]]);
    const running = arrange({ ...base, layout: empty, items: [item(1)], jobs: [job('a')] });
    expect(running.layout.rows.map((r) => r.keys)).toEqual([[1], ['job:a']]);
    const landed = arrange({
      ...base,
      layout: running.layout,
      items: [item(4, { job_id: 'a' }), item(1)],
      jobs: [job('a', { status: 'done', finished: 999 })],
    });
    expect(landed.layout.rows.map((r) => r.keys)).toEqual([[1], [4]]);
  });

  it('never draws a failed job', () => {
    const failed = job('f', { status: 'failed', finished: 500 });
    expect(arrange({ ...base, now: 501, layout: empty, items: [], jobs: [failed] }).jobs).toHaveLength(0);
  });

  it("sits a NeuralCore entry's picture on its board, not in a shot", () => {
    const items = [item(2), item(1)];
    const entries = [{ id: 9, name: 'Meera', tag: 'character', kind: 'image', item: 1 }];
    const { layout, cards, spots } = arrange({ ...base, layout: empty, items, entries });
    expect(layout.rows.flatMap((r) => r.keys)).toEqual([2]);
    expect(cards.map((c) => [c.label, c.count])).toEqual([['Characters', 1]]);
    expect(spots.get(1)?.board).toBe(true);
  });

  it("draws a shot being made for Outputs in its shot's row there, and its result lands in that same spot", () => {
    const made = item(1, { settings: { shot_number: 13, board: 'Outputs' }, kind: 'video', workflow: 'video/h3' });
    const placed = { boards: [{ name: 'Outputs', stacks: [{ group: 'g1', items: [1] }] }] };
    const making = job('a', { settings: { shot_number: 13, board: 'Outputs' }, workflow: 'video/h3', created: 50 });
    const running = arrange({ ...base, layout: empty, items: [made], placed, jobs: [making] });
    // never in the shots: on Outputs, at the right of shot 13's take
    expect(running.layout.rows.flatMap((r) => r.keys)).not.toContain('job:a');
    const at = running.spots.get('job:a')!;
    expect(at).toMatchObject({ board: true, output: true, y: running.spots.get(1)!.y });
    expect(at.x).toBeGreaterThan(running.spots.get(1)!.x);
    // done, the server has not placed it on the board yet: it is drawn where the job was, not in the shots
    const result = item(2, {
      job_id: 'a',
      created: 990,
      settings: { shot_number: 13, board: 'Outputs' },
      kind: 'video',
      workflow: 'video/h3',
    });
    const landed = arrange({
      ...base,
      layout: running.layout,
      items: [result, made],
      placed,
      jobs: [job('a', { status: 'done', finished: 999, settings: making.settings })],
    });
    expect(landed.layout.rows.flatMap((r) => r.keys)).not.toContain(2);
    expect(landed.spots.get(2)).toMatchObject({ x: at.x, y: at.y, output: true });
    expect(landed.cards.find((c) => c.label === 'Outputs')!.shots!.map((s) => s.text)).toEqual(['Shot 13']);
  });

  it('lays the Outputs board out in shots: a new shot below, its corrections along its row', () => {
    // shot 1 made, then shot 2, then a correction of shot 1, then a retake of shot 2, then an output with no number
    const shot = (n: number) => ({ settings: { shot_number: n } });
    const items = [item(5), item(4, shot(2)), item(3, shot(1)), item(2, shot(2)), item(1, shot(1))];
    const placed = { boards: [{ name: 'Outputs', stacks: items.map((i) => ({ group: 'g' + i.id, items: [i.id] })) }] };
    const { cards, spots, layout } = arrange({ ...base, layout: empty, items, placed });
    expect(layout.rows).toEqual([]);
    const outputs = cards.find((c) => c.label === 'Outputs')!;
    expect(outputs.shots?.map((s) => s.text)).toEqual(['Shot 1', 'Shot 2', 'Shot 3']);
    expect(outputs.lines).toHaveLength(2);
    const at = (id: number) => spots.get(id)!;
    // one row a shot, below the one before
    expect(at(1).y).toBe(at(3).y);
    expect(at(2).y).toBe(at(4).y);
    expect(at(2).y).toBeGreaterThan(at(1).y);
    expect(at(5).y).toBeGreaterThan(at(2).y);
    // the correction to the right of the first take, side by side, never stacked behind it
    expect(at(3).x).toBe(at(1).x + FRAME + GAP / 2);
    expect([at(1).spread, at(3).spread, at(1).depth, at(3).depth]).toEqual([true, true, 0, 0]);
    expect([at(1).label, at(3).label]).toEqual(['Take 1 of 2', 'Take 2 of 2']);
    expect(at(5).stack).toBeUndefined();
    expect([at(1).output, at(5).output]).toEqual([true, true]);
    // no clip names: none of them is in a final video yet
    expect(outputs.names).toEqual([]);
  });

  it('says "Shot N · Final" over the takes the newest final video is made of, through a trimmed copy', () => {
    const shot = (n: number) => ({ settings: { shot_number: n } });
    const takes = [item(4, shot(2)), item(3, shot(1)), item(2, shot(2)), item(1, shot(1))];
    const trim = item(5, { settings: { parent: 3 } }); // a trimmed copy of shot 1's correction, in no shot row
    const cut = item(6, { workflow: 'edit/film', settings: { clips: [5, 2] } });
    const placed = { boards: [{ name: 'Outputs', stacks: takes.map((i) => ({ group: 'g' + i.id, items: [i.id] })) }] };
    const { cards, spots } = arrange({ ...base, layout: empty, items: [cut, trim, ...takes], placed });
    const outputs = cards.find((c) => c.label === 'Outputs')!;
    expect(
      outputs.names.map((n) => [n.text, n.final, n.x === spots.get(n.text.startsWith('Shot 1') ? 3 : 2)!.x]),
    ).toEqual([
      ['Shot 1 · Final', true, true],
      ['Shot 2 · Final', true, true],
    ]);
  });

  it("puts the agent's own ffmpeg cut on Final video, on top of the cut before, and names the takes it is made of", () => {
    // Task 29 Fix 4.5: "Final Diwali cut v2" (edit/ffmpeg, its job naming Final video) was on no board
    const shot = (n: number) => ({ settings: { shot_number: n } });
    const takes = [item(2, shot(2)), item(1, shot(1))];
    const first = item(6, { workflow: 'edit/assemble', settings: { clips: [1] } });
    const v2 = item(7, {
      kind: 'video',
      workflow: 'edit/ffmpeg',
      name: 'Final Diwali cut v2',
      settings: {
        board: 'Final video',
        inputs: [
          { name: 'a.mp4', item: 1 },
          { name: 'b.mp4', item: 2 },
        ],
      },
    });
    const placed = {
      boards: [
        { name: 'Outputs', stacks: takes.map((i) => ({ group: 'g' + i.id, items: [i.id] })) },
        { name: 'Final video', stacks: [{ group: 'final', items: [7, 6] }] },
      ],
    };
    const { cards, spots } = arrange({ ...base, layout: empty, items: [v2, first, ...takes], placed });
    expect(spots.get(7)).toMatchObject({ board: true, depth: 0 });
    expect(spots.get(6)?.depth).toBeGreaterThan(0); // the first cut behind it, on the same stack
    expect(spots.get(7)!.stack).toEqual(spots.get(6)!.stack);
    expect(cards.find((c) => c.label === 'Final video')).toBeTruthy();
    expect(cards.find((c) => c.label === 'Outputs')!.names.map((n) => n.text)).toEqual([
      'Shot 1 · Final',
      'Shot 2 · Final',
    ]);
    // a result just made for Final video, before the server placed it, is drawn there already
    const fresh = item(8, { kind: 'video', workflow: 'edit/ffmpeg', created: 999, settings: { board: 'Final video' } });
    expect(arrange({ ...base, layout: empty, items: [fresh] }).spots.get(8)?.board).toBe(true);
  });

  it("marks an older project's takes as before: only a finished cut that is a video counts as the final video", () => {
    // an older project: its film (edit/film), then a picture, a voiceover and a trim that name Final video, and an
    // ffmpeg working file named nowhere. None of the later ones is "the newest final video"
    const shot = (n: number) => ({ settings: { shot_number: n } });
    const takes = [item(2, shot(2)), item(1, shot(1))];
    const film = item(5, { kind: 'video', workflow: 'edit/film', settings: { clips: [1] } });
    const later = [
      item(9, { kind: 'image', workflow: 'edit/ffmpeg', settings: { board: 'Final video', inputs: [{ item: 2 }] } }),
      item(8, { kind: 'audio', workflow: 'audio/speech', settings: { board: 'Final video', clips: [2] } }),
      item(7, { kind: 'video', workflow: 'edit/trim', settings: { board: 'Final video', clips: [2] } }),
      item(6, { kind: 'video', workflow: 'edit/ffmpeg', settings: { inputs: [{ item: 2 }] } }),
    ];
    expect([...inFinal([...later, film, ...takes], takes)]).toEqual([1]);
    // a finished ffmpeg cut sent to Final video is the newest final video
    const cut = item(10, {
      kind: 'video',
      workflow: 'edit/ffmpeg',
      settings: { board: 'Final video', inputs: [{ item: 2 }] },
    });
    expect([...inFinal([cut, ...later, film, ...takes], takes)]).toEqual([2]);
  });

  it('reads a saved layout safely, keeping its shape', () => {
    expect(readLayout(null)).toEqual(empty);
    expect(readLayout({ rows: [{ id: 1, name: '', keys: [1] }, null, { keys: 'x' }], count: '3', picks: [] })).toEqual({
      rows: [{ id: 1, name: '', keys: [1] }],
      count: 3,
      picks: {},
    });
  });
});

describe('moving frames', () => {
  const two = arrange({ ...base, layout: empty, items: [item(2), item(1)] });

  it('drops into another shot, or into the gap between two as a new shot', () => {
    const moved = dropInto(two.layout, two.bands, [2], { x: 300, middle: 10 }, -1);
    expect(moved.rows.map((r) => r.keys)).toEqual([[1, 2], []]);
    const gap = gapAt(two.bands, two.bands[1].y - 10);
    expect(gap).toBe(1);
    const split = dropInto(two.layout, two.bands, [1], { x: 0, middle: 0 }, 0);
    expect(split.rows.map((r) => r.keys)).toEqual([[1], [], [2]]);
  });

  it('moves with the arrow keys along a shot and between shots', () => {
    const down = nudge(two.layout, [1], 'ArrowDown')!;
    expect(down.rows.map((r) => r.keys)).toEqual([[2, 1]]);
    const left = nudge(down, [1], 'ArrowLeft')!;
    expect(left.rows.map((r) => r.keys)).toEqual([[1, 2]]);
    const out = nudge(left, [2], 'ArrowDown')!;
    expect(out.rows.map((r) => r.keys)).toEqual([[1], [2]]);
    expect(nudge(out, [1], 'ArrowUp')).toBeNull(); // nothing above the first shot
  });
});

// Task 19: the selection's bar is fixed under its frame, so every row keeps its room free below the line of facts.
describe("the selection bar's room", () => {
  const shot = (n: number) => ({ settings: { shot_number: n } });
  const meets = (
    a: { x: number; y: number; w: number; h: number },
    b: { x: number; y: number; w: number; h: number },
  ) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;

  it('is one measure: a gap, the bar, a gap', () => {
    expect(BAR_ROOM).toBe(BAR_GAP + BAR_H + BAR_GAP);
    expect(BAR_H).toBeGreaterThanOrEqual(48);
  });

  it('is there between shots on Outputs, with the dividing line below it; the columns are unchanged', () => {
    const items = [item(6, shot(3)), item(5, shot(2)), item(4, shot(2)), item(3, shot(1)), item(2, shot(1))];
    const placed = { boards: [{ name: 'Outputs', stacks: items.map((i) => ({ group: 'g' + i.id, items: [i.id] })) }] };
    const { cards, spots } = arrange({ ...base, layout: empty, items, placed });
    const outputs = cards.find((c) => c.label === 'Outputs')!;
    const at = (id: number) => spots.get(id)!;
    // one shot to the next: its name, its frame, its facts, the bar's room, and the old half gap
    expect(at(4).y - at(2).y).toBe(at(2).h + SLATE + BAR_ROOM + GAP / 2 + 22);
    expect(at(3).x - at(2).x).toBe(FRAME + GAP / 2); // columns as before
    for (const [upper, lower, line] of [
      [2, 4, outputs.lines![0]],
      [4, 6, outputs.lines![1]],
    ] as const) {
      const bar = barBox(at(upper));
      expect(line.y).toBeGreaterThanOrEqual(bar.y + bar.h + BAR_GAP); // the divider below the bar's room
      expect(line.y).toBeLessThan(at(lower).y - 22); // above the next shot's name
      // the bar of every take meets no frame, name or line of the shot below
      for (const id of [2, 3, 4, 5]) {
        const b = barBox(at(id));
        for (const other of [4, 5, 6].filter((o) => at(o).y > at(id).y))
          expect(meets(b, { x: at(other).x, y: at(other).y - 22, w: FRAME, h: at(other).h + 22 + SLATE })).toBe(false);
        for (const l of outputs.lines!) expect(meets(b, { x: l.x, y: l.y, w: l.w, h: 1 })).toBe(false);
      }
    }
    // the last shot's bar stays inside the card
    const last = barBox(at(6));
    expect(last.y + last.h).toBeLessThanOrEqual(outputs.y + outputs.h);
    expect(last.x + last.w).toBeLessThanOrEqual(outputs.x + outputs.w);
  });

  it('is there between rows on every other board, and under the last row, inside the card', () => {
    const items = [item(5), item(4), item(3), item(2), item(1)];
    const entries = items.map((i) => ({ id: i.id, name: `Look ${i.id}`, tag: 'character', kind: 'image', item: i.id }));
    const { cards, spots } = arrange({ ...base, layout: empty, items, entries });
    const card = cards.find((c) => c.label === 'Characters')!;
    const at = (id: number) => spots.get(id)!;
    const rows = [...new Set(items.map((i) => at(i.id).y))].sort((a, b) => a - b);
    expect(rows).toHaveLength(3); // two to a row
    expect(rows[1] - rows[0]).toBe(at(1).h + SLATE + BAR_ROOM + GAP / 2 + 22);
    const xs = [...new Set(items.map((i) => at(i.id).x))].sort((a, b) => a - b);
    expect(xs[1] - xs[0]).toBe(FRAME + GAP / 2); // columns as before
    for (const i of items) {
      const bar = barBox(at(i.id));
      expect(bar.y + bar.h).toBeLessThanOrEqual(card.y + card.h);
      for (const n of card.names) expect(meets(bar, { x: n.x, y: n.y, w: FRAME, h: 20 })).toBe(false);
      for (const o of items.filter((o) => at(o.id).y > at(i.id).y))
        expect(meets(bar, { x: at(o.id).x, y: at(o.id).y, w: FRAME, h: at(o.id).h })).toBe(false);
    }
  });

  it('is there between the shot rows on the canvas; the lines and the drop places move below it', () => {
    const items = [item(3), item(2, { settings: { parent: 1 } }), item(1)];
    const { spots, bands } = arrange({ ...base, layout: empty, items });
    expect(bands).toHaveLength(2);
    expect(bands[1].y - bands[0].y).toBe(bands[0].h + SLATE + BAR_ROOM + GAP);
    expect(spots.get(2)!.x - spots.get(1)!.x).toBe(FRAME + GAP); // columns as before
    expect(take(spots.get(2)!)).toBe('Take 2');
    const bar = barBox(spots.get(1)!);
    expect(bar.y + bar.h).toBeLessThan(bands[1].y);
    // the line between the shots, and "New shot here", below the bar
    expect(lineBetween(bands[0], bands[1])).toBeGreaterThan(bar.y + bar.h);
    expect(gapLine(bands, 1)).toBe(lineBetween(bands[0], bands[1]));
    expect(gapLine(bands, 2)).toBeGreaterThan(barBox(spots.get(3)!).y + BAR_H);
    // dropping between the two shots or under the last still starts a new shot there
    expect(gapAt(bands, lineBetween(bands[0], bands[1]))).toBe(1);
    expect(gapAt(bands, bar.y + bar.h / 2)).toBe(1); // over the bar's room counts as between them
    expect(gapAt(bands, gapLine(bands, 2))).toBe(2);
    const two = arrange({ ...base, layout: empty, items: [item(2), item(1)] });
    const split = dropInto(two.layout, two.bands, [2], { x: 0, middle: 0 }, gapAt(two.bands, gapLine(two.bands, 1)));
    expect(split.rows.map((r) => r.keys)).toEqual([[1], [2], []]);
    const joined = dropInto(two.layout, two.bands, [2], { x: FRAME + GAP, middle: two.bands[0].y + 10 }, -1);
    expect(joined.rows.map((r) => r.keys)).toEqual([[1, 2], []]);
  });

  it('puts the bar under the lowest selected frame, the leftmost of two equally low; as wide as a frame', () => {
    const s = (x: number, y: number, h = 135): Spot => ({ x, y, h });
    expect(barFrame([s(0, 0), s(300, 400), s(600, 100)])).toEqual(s(300, 400));
    expect(barFrame([s(600, 200), s(0, 200), s(300, 0)])).toEqual(s(0, 200));
    expect(barFrame([s(0, 0, 427), s(300, 200)])).toEqual(s(0, 0, 427)); // its bottom is lower
    expect(barFrame([])).toBeUndefined();
    expect(barBox(s(48, 100))).toEqual({ x: 48, y: 100 + 135 + SLATE + BAR_GAP, w: FRAME, h: BAR_H });
  });
});
