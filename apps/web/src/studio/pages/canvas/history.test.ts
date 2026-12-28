import { describe, expect, it } from 'vitest';
import { LIMIT, diff, emptyHistory, record, redo, undo } from './history';
import type { Marks } from './marks';

const M = (free: Marks['free'] = {}, items: Marks['items'] = {}): Marks => ({ free, items });
const T = (text: string) => ({ type: 'text', text });

describe('undo and redo', () => {
  it('undoes a drag, a text and a stroke, one step each, and redoes them', () => {
    const a = M();
    const b = M({ '7': { x: 8, y: 8, z: 1, at: 1 } }); // a frame moved freely
    const c = M(b.free, { t: T('hello') }); // a text
    const d = M(b.free, { t: T('hello'), s: { type: 'stroke' } }); // a stroke
    let h = emptyHistory();
    h = record(h, diff(a, b));
    h = record(h, diff(b, c));
    h = record(h, diff(c, d));
    let now = d;
    for (const want of [c, b, a]) {
      const done = undo(h, now)!;
      h = done.history;
      now = done.marks;
      expect(now).toEqual(want);
    }
    expect(undo(h, now)).toBeNull();
    for (const want of [b, c, d]) {
      const done = redo(h, now)!;
      h = done.history;
      now = done.marks;
      expect(now).toEqual(want);
    }
    expect(redo(h, now)).toBeNull();
  });

  it("after someone else's change has come in: mine is undone, theirs stays", () => {
    const a = M({}, { mine: T('a') });
    const b = M({}, { mine: T('b') });
    const h = record(emptyHistory(), diff(a, b));
    const theirs = M({}, { mine: T('b'), theirs: T('x') }); // they added a text meanwhile
    expect(undo(h, theirs)!.marks).toEqual(M({}, { mine: T('a'), theirs: T('x') }));
    const changed = M({}, { mine: T('their edit') }); // they changed my text since: left as theirs
    expect(undo(h, changed)).toBeNull();
    const deleted = M({}, {}); // they deleted it: undo doesn't bring it back
    expect(undo(h, deleted)).toBeNull();
  });

  it('a new change clears what could be redone, and at least 50 steps are kept', () => {
    let h = emptyHistory();
    let now = M();
    for (let i = 0; i < LIMIT + 20; i++) {
      const next = M({}, { ...now.items, ['t' + i]: T(String(i)) });
      h = record(h, diff(now, next));
      now = next;
    }
    expect(h.past.length).toBe(LIMIT);
    expect(LIMIT).toBeGreaterThanOrEqual(50);
    const back = undo(h, now)!;
    expect(back.history.future.length).toBe(1);
    expect(record(back.history, diff(back.marks, M())).future).toEqual([]);
  });
});
