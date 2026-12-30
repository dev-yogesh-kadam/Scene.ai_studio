import { describe, expect, it } from 'vitest';
import type { Key, Layout } from './geometry';
import { mergeLayouts, putBackLayout } from './merge';

const L = (rows: [number, Key[], string?][], picks: Layout['picks'] = {}, count = rows.length): Layout => ({
  rows: rows.map(([id, keys, name]) => ({ id, name: name ?? `Shot ${id}`, keys })),
  count,
  picks,
});
const keysOf = (l: Layout) => l.rows.flatMap((r) => r.keys);

describe('putting my canvas changes on top of the newest layout', () => {
  const base = L([
    [1, [1, 2, 3]],
    [2, [4, 5]],
  ]);

  it('keeps both moves when two people moved different frames', () => {
    const mine = L([
      [1, [2, 3]],
      [2, [4, 1, 5]],
    ]); // I moved 1 into shot 2
    const theirs = L([
      [1, [1, 2, 3, 5]],
      [2, [4]],
    ]); // they moved 5 into shot 1
    const merged = mergeLayouts(base, mine, theirs);
    expect(merged.rows).toEqual([
      { id: 1, name: 'Shot 1', keys: [2, 3, 5] },
      { id: 2, name: 'Shot 2', keys: [4, 1] },
    ]);
  });

  it('lets the later save win for the same frame only', () => {
    const mine = L([
      [1, [1, 3]],
      [2, [2, 4, 5]],
    ]); // I put 2 first in shot 2
    const theirs = L([
      [1, [1, 3]],
      [2, [4, 5, 2]],
    ]); // they put it last
    const merged = mergeLayouts(base, mine, theirs);
    expect(merged.rows[1].keys).toEqual([2, 4, 5]);
    expect(keysOf(merged).sort()).toEqual([1, 2, 3, 4, 5]);
  });

  it('keeps a result that arrived meanwhile, and places mine, each once', () => {
    const mine = L([
      [1, [1, 2, 3, 'job:a']],
      [2, [4, 5]],
    ]); // my page placed a running job
    const theirs = L([
      [1, [1, 2, 3]],
      [2, [4, 5, 9]],
    ]); // theirs placed a new result 9
    const merged = mergeLayouts(base, mine, theirs);
    expect(merged.rows[0].keys).toEqual([1, 2, 3, 'job:a']);
    expect(merged.rows[1].keys).toEqual([4, 5, 9]);
  });

  it('settles when both pages placed the same new result in the same place', () => {
    const mine = L([
      [1, [1, 2, 3, 7]],
      [2, [4, 5]],
    ]);
    const theirs = L([
      [1, [1, 2, 3, 7]],
      [2, [4, 5]],
    ]);
    expect(mergeLayouts(base, mine, theirs)).toEqual(theirs); // nothing more to save: no loop
  });

  it('takes away a frame I removed, and never one I did not', () => {
    const mine = L([
      [1, [1, 3]],
      [2, [4, 5]],
    ]); // I removed 2
    const theirs = L([
      [1, [3, 2, 1]],
      [2, [4, 5, 6]],
    ]);
    const merged = mergeLayouts(base, mine, theirs);
    expect(keysOf(merged)).not.toContain(2);
    expect(keysOf(merged).sort()).toEqual([1, 3, 4, 5, 6]);
  });

  it('keeps a row I removed when someone else put a frame in it', () => {
    const mine = L([[1, [1, 2, 3, 4, 5]]]); // I emptied and dropped shot 2
    const theirs = L([
      [1, [1, 2, 3]],
      [2, [4, 5, 8]],
    ]);
    const merged = mergeLayouts(base, mine, theirs);
    expect(merged.rows.map((r) => r.id)).toEqual([1, 2]);
    expect(merged.rows[1].keys).toEqual([8]);
    expect(keysOf(merged).sort()).toEqual([1, 2, 3, 4, 5, 8]);
  });

  it('gives a new row of mine its own number when theirs took it, and keeps names and picks', () => {
    const mine = L(
      [
        [1, [1, 2], 'Opening'],
        [2, [4, 5]],
        [3, [3], 'Mine'],
      ],
      { s1: { key: 2, count: 2 } },
      3,
    );
    const theirs = L(
      [
        [1, [1, 2, 3]],
        [2, [4, 5]],
        [3, [6], 'Theirs'],
      ],
      { s9: { key: 6, count: 1 } },
      3,
    );
    const merged = mergeLayouts(base, mine, theirs);
    expect(merged.rows.map((r) => [r.id, r.name, r.keys])).toEqual([
      [1, 'Opening', [1, 2]],
      [2, 'Shot 2', [4, 5]],
      [4, 'Mine', [3]],
      [3, 'Theirs', [6]],
    ]);
    expect(merged.picks).toEqual({ s1: { key: 2, count: 2 }, s9: { key: 6, count: 1 } });
    expect(new Set(keysOf(merged)).size).toBe(keysOf(merged).length);
  });
});

describe('both pages placing the same new results at once', () => {
  it('keeps one row each, not two, so the next moves land where they should', () => {
    const empty = L([], {}, 0);
    const made = L([
      [1, [1], ''],
      [2, [2], ''],
      [3, [3], ''],
    ]);
    expect(mergeLayouts(empty, made, made)).toEqual(made);
  });
});

describe('a layout kept in the browser put back (putBackLayout)', () => {
  it("two new shots with one number: the board's keeps it, the copy's gets a new one", () => {
    const base: Layout = { rows: [{ id: 1, name: 'Shot 1', keys: [1] }], count: 1, picks: {} };
    const board: Layout = {
      rows: [
        { id: 1, name: 'Shot 1', keys: [1] },
        { id: 2, name: 'Theirs', keys: [2] },
      ],
      count: 2,
      picks: {},
    };
    const copy: Layout = {
      rows: [
        { id: 1, name: 'Shot 1', keys: [1] },
        { id: 2, name: 'Mine', keys: [3] },
      ],
      count: 2,
      picks: {},
    };
    const out = putBackLayout(base, board, copy);
    expect(out.rows.find((r) => r.name === 'Theirs')?.id).toBe(2);
    expect(out.rows.find((r) => r.name === 'Mine')?.id).toBe(3);
    expect(out.count).toBe(3);
    expect(out.rows.flatMap((r) => r.keys).sort()).toEqual([1, 2, 3]);
  });
});
