import { describe, expect, it } from 'vitest';
import {
  emptyMarks,
  fullness,
  mergeMarks,
  putBackMarks,
  readMarks,
  sameMarks,
  sendable,
  staleKeys,
  topZ,
  withFree,
  type Free,
  type Marks,
} from './marks';

const F = (x: number, y: number, z = 1, at = 100): Free => ({ x, y, z, at });
const M = (free: Record<string, Free>, items: Record<string, unknown> = {}): Marks => ({ free, items });

describe('reading the kept marks', () => {
  it('opens an old canvas with no marks as none, and keeps only places with numbers', () => {
    expect(readMarks({})).toEqual(emptyMarks());
    expect(readMarks(null)).toEqual(emptyMarks());
    expect(readMarks({ free: [] })).toEqual(emptyMarks());
    expect(readMarks({ free: { '7': { x: 1, y: 2 }, '8': { x: 'a', y: 2 }, '9': { x: 1, y: null } } })).toEqual(
      M({ '7': { x: 1, y: 2, z: 0, at: 0 } }),
    );
  });
});

describe('putting my free frames on top of the newest marks', () => {
  const base = M({ '1': F(0, 0), 'kit:2': F(100, 100) });

  it('keeps both when two people moved different frames freely', () => {
    const mine = M({ ...base.free, '3': F(400, 0, 2) }); // I moved 3 out
    const theirs = M({ ...base.free, '4': F(-400, 0, 2) }); // they moved 4 out
    expect(mergeMarks(base, mine, theirs).free).toEqual({ ...base.free, '3': F(400, 0, 2), '4': F(-400, 0, 2) });
  });

  it('gives the same frame moved by both the later save: mine', () => {
    const mine = M({ ...base.free, '1': F(8, 8, 3) });
    const theirs = M({ ...base.free, '1': F(-8, -8, 3) });
    expect(mergeMarks(base, mine, theirs).free['1']).toEqual(F(8, 8, 3));
  });

  it('keeps their move of a frame I did not touch, and my put back of another', () => {
    const mine = M({ '1': F(0, 0) }); // I put kit:2 back
    const theirs = M({ '1': F(50, 50, 4), 'kit:2': F(100, 100) }); // they moved 1
    expect(mergeMarks(base, mine, theirs).free).toEqual({ '1': F(50, 50, 4) });
  });

  it('when one put a frame back while the other moved it, the later save (mine) wins', () => {
    const theirs = M({ 'kit:2': F(100, 100) }); // they put 1 back
    const mine = M({ ...base.free, '1': F(30, 30, 5) }); // I moved it
    expect(mergeMarks(base, mine, theirs).free['1']).toEqual(F(30, 30, 5));
    const mineBack = M({ 'kit:2': F(100, 100) }); // the other way round: I put it back, they moved it
    const theirsMoved = M({ ...base.free, '1': F(30, 30, 5) });
    expect(mergeMarks(base, mineBack, theirsMoved).free['1']).toBeUndefined();
  });

  it('never brings back an object the other window deleted, even one I changed meanwhile', () => {
    const was = M({}, { t1: { text: 'a', at: 1 }, t2: { text: 'b', at: 1 } });
    const theirs = M({}, { t2: { text: 'b', at: 1 }, t3: { text: 'theirs', at: 2 } }); // deleted t1, added t3
    const mine = M({}, { t1: { text: 'edited', at: 3 }, t2: { text: 'b', at: 1 }, t4: { text: 'mine', at: 3 } });
    expect(mergeMarks(was, mine, theirs).items).toEqual({
      t2: { text: 'b', at: 1 },
      t3: { text: 'theirs', at: 2 },
      t4: { text: 'mine', at: 3 },
    });
    // and what I deleted stays deleted, even when they changed it
    const mineDeleted = M({}, { t2: { text: 'b', at: 1 } });
    const theirsEdited = M({}, { t1: { text: 'theirs edit', at: 2 }, t2: { text: 'b', at: 1 } });
    expect(mergeMarks(was, mineDeleted, theirsEdited).items).toEqual({ t2: { text: 'b', at: 1 } });
  });

  it('both edit the same text: the later save (mine) wins, whole', () => {
    const was = M({}, { t: { type: 'text', text: 'a', size: 40 } });
    const theirs = M({}, { t: { type: 'text', text: 'theirs', size: 40 } });
    const mine = M({}, { t: { type: 'text', text: 'a', size: 80 } });
    expect(mergeMarks(was, mine, theirs).items.t).toEqual({ type: 'text', text: 'a', size: 80 });
  });

  it('the same object with its fields in another order is not a change', () => {
    const was = M({}, { t: { type: 'text', text: 'a' } });
    const mine = M({}, { t: { text: 'a', type: 'text' } });
    const theirs = M({}, { t: { type: 'text', text: 'theirs' } });
    expect(mergeMarks(was, mine, theirs).items.t).toEqual({ type: 'text', text: 'theirs' });
  });

  it('changes nothing when this page changed nothing', () => {
    const theirs = M({ '1': F(9, 9, 9), '5': F(1, 1) });
    expect(mergeMarks(base, base, theirs)).toEqual(theirs);
  });
});

describe('changing the marks', () => {
  it('places, moves on top and puts back', () => {
    const one = withFree(emptyMarks(), { '1': F(0, 0, 1) });
    expect(topZ(one)).toBe(2);
    const two = withFree(one, { '2': F(8, 8, topZ(one)), '1': null });
    expect(two.free).toEqual({ '2': F(8, 8, 2) });
    expect(sameMarks(M({ a: F(0, 0), b: F(1, 1) }), M({ b: F(1, 1), a: F(0, 0) }))).toBe(true);
  });

  it('tells how full it is, by objects and by size', () => {
    expect(fullness(emptyMarks())).toBeLessThan(0.01);
    const many = M(Object.fromEntries(Array.from({ length: 1800 }, (_, i) => [String(i + 1), F(i, 0)])));
    expect(fullness(many)).toBeCloseTo(0.9, 1);
  });
});

describe('places of what is no longer on the canvas', () => {
  const free = {
    '5': F(0, 0), // deleted (below the newest loaded, 9)
    '7': F(0, 0), // on the canvas
    '12': F(0, 0), // newer than anything loaded: made in another window, not loaded here yet
    'kit:2': F(0, 0), // a file gone
    'kit:3': F(0, 0), // on the canvas
    'kit:8': F(0, 0), // newer than any file loaded
    'stack:board:Characters:ada': F(0, 0), // the stack is there
    'stack:board:Props:cup': F(0, 0), // the stack is no more
  };
  const on = { items: [7, 9], files: [3, 4], stacks: new Set(['board:Characters:ada']) };

  it('drops the gone ones and never one that has not loaded yet', () => {
    expect(staleKeys(free, on).sort()).toEqual(['5', 'kit:2', 'stack:board:Props:cup']);
  });

  it('drops the newest one too once this page saw it here and it went', () => {
    const was = new Set(['12', 'kit:8']);
    expect(staleKeys(free, { ...on, was }).sort()).toEqual(['12', '5', 'kit:2', 'kit:8', 'stack:board:Props:cup']);
  });

  it('keeps everything while nothing is loaded but the empty canvas', () => {
    expect(staleKeys({ '12': F(0, 0), 'kit:8': F(0, 0) }, { items: [], files: [], stacks: new Set() })).toEqual([]);
  });
});

describe('what is sent', () => {
  it('only places the studio keeps: one bad place never stops the save', () => {
    const marks = M({
      '1': F(0, 0),
      'job:2': F(0, 0),
      seven: F(0, 0),
      '3': F(Number.NaN, 0),
      '4': F(1e12, 0),
      '5': { x: 0, y: 0, z: 1.5, at: 0 },
      '6': { x: 0, y: 0, z: 0, at: 0, after: 2.5 },
      'stack:a': F(1, 1),
      'kit:9': { x: 0, y: 0, z: 0, at: 0, after: 9 },
    });
    expect(Object.keys(sendable(marks).free).sort()).toEqual(['1', 'kit:9', 'stack:a']);
    expect(readMarks({ free: { '1': { x: 0, y: 0, after: 7 } } }).free['1'].after).toBe(7);
  });
});

describe('marks kept in the browser put back (putBackMarks)', () => {
  it("a text the copy deleted that the board changed since is kept, with the board's edit", () => {
    const copyBase = M({}, { t: { text: 'a', at: 1 }, u: { text: 'u', at: 1 } });
    const copyNow = M({}, { u: { text: 'u', at: 1 } }); // the copy deleted t (older)
    const board = M({}, { t: { text: 'edited later', at: 5 }, u: { text: 'u', at: 1 } });
    expect(putBackMarks(copyBase, board, copyNow).items).toEqual(board.items);
    // the board didn't change it: the copy's deletion is put back
    const untouched = M({}, { t: { text: 'a', at: 1 }, u: { text: 'u', at: 1 } });
    expect(putBackMarks(copyBase, untouched, copyNow).items).toEqual({ u: { text: 'u', at: 1 } });
  });
});
