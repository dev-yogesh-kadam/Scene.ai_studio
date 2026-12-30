// What the canvas's people put on it beside the layout: the frames moved freely, each at its own x and y (Task 12). Kept
// as a board of its own (GET/PUT /api/boards/canvas-marks, backend/scene/canvas_marks.py) with its own version, not in
// the layout: a page opened before this existed keeps only rows, count and picks (readLayout) and would wipe them.
//
// A free frame is named by its key: a library item's id, 'kit:<id>' for a NeuralCore file, or 'stack:<key>' for a stack
// of takes moved as one. z: the one moved last is on top. at: when it was put there (seconds). after: for a numbered
// shot's take, the newest library id of that shot when it was freed: a take with a higher id came later and is drawn
// beside it (ids, not clocks: the page's clock and the studio's may differ). Pure, so it is tested on its own
// (marks.test.ts).

import type { Key, Stack } from './geometry';
import { jsonBytes, readInks } from './ink';

export type Free = { x: number; y: number; z: number; at: number; after?: number };
export type Marks = { free: Record<string, Free>; items: Record<string, unknown> };

export const MAX_OBJECTS = 2000; // free frames, texts and drawings together (the server refuses more)
export const MAX_BYTES = 2_000_000;
const COORD = 10_000_000; // canvas units either way (backend/scene/canvas_marks.py)
// the keys a place may be kept under (the same as the server's): an item, a NeuralCore file, a stack (a name of up to
// 1,000 characters, none of them a control character)
const freeKeyOk = (key: string) =>
  /^(?:\d{1,12}|kit:\d{1,12})$/.test(key) ||
  (key.startsWith('stack:') && key.length > 6 && key.length <= 1006 && ![...key].some((c) => c.charCodeAt(0) < 32));

export const emptyMarks = (): Marks => ({ free: {}, items: {} });

/** The free key of a frame: what it is kept under. */
export const freeKey = (key: Key) => String(key);
/** A stack of takes moved as one is kept under this key, so a take added to it later moves with it. */
export const stackFree = (stack: Stack) => 'stack:' + stack.key;

const finite = (n: unknown): n is number => typeof n === 'number' && Number.isFinite(n);

/** The marks as saved, made safe to use: only places with finite numbers. */
export function readMarks(saved: unknown): Marks {
  const s = (saved ?? {}) as Partial<Marks>;
  const free: Record<string, Free> = {};
  if (s.free && typeof s.free === 'object' && !Array.isArray(s.free))
    for (const [key, spot] of Object.entries(s.free))
      if (spot && finite(spot.x) && finite(spot.y))
        free[key] = {
          x: spot.x,
          y: spot.y,
          z: finite(spot.z) ? spot.z : 0,
          at: finite(spot.at) ? spot.at : 0,
          ...(finite(spot.after) ? { after: spot.after } : {}),
        };
  const items = s.items && typeof s.items === 'object' && !Array.isArray(s.items) ? { ...s.items } : {};
  return { free, items };
}

/** JSON with every object's keys in order: the same object, whichever order its fields came in (the studio keeps
 *  them in its own order). */
export const canonical = (value: unknown): string =>
  JSON.stringify(value, (_key, v: unknown) =>
    v && typeof v === 'object' && !Array.isArray(v)
      ? Object.fromEntries(
          Object.entries(v as Record<string, unknown>).sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0)),
        )
      : v,
  );
const same = (a: unknown, b: unknown) => canonical(a) === canonical(b);

/** Merged by key, as the layout is (merge.ts): `base` is what this page's changes started from, `mine` this page's
 *  marks now, `theirs` the newest kept ones. What this page changed (moved, put back, added) goes on top of theirs:
 *  this save is the later one, so for one object both changed, this page's wins. Everything else is theirs. For a
 *  text or a drawing someone else deleted, this page's change is dropped: a deleted object never comes back. */
export function mergeMarks(base: Marks, mine: Marks, theirs: Marks, { editsWin = false } = {}): Marks {
  const free = { ...theirs.free };
  for (const key of new Set([...Object.keys(base.free), ...Object.keys(mine.free)])) {
    if (same(mine.free[key], base.free[key])) continue;
    if (mine.free[key] === undefined) delete free[key];
    else free[key] = mine.free[key];
  }
  const items = { ...theirs.items };
  for (const key of new Set([...Object.keys(base.items), ...Object.keys(mine.items)])) {
    if (same(mine.items[key], base.items[key])) continue;
    if (mine.items[key] === undefined) delete items[key];
    else if (key in base.items && !(key in theirs.items) && !editsWin)
      continue; // they deleted it: it stays deleted
    else items[key] = mine.items[key];
  }
  return { free, items };
}

/** Marks kept in this browser put back on the board (reliableSave's putBack): the copy is the older side, so the
 *  board's later changes win, and an object the copy deleted that the board changed since is kept, with that edit. */
export const putBackMarks = (copyBase: Marks, board: Marks, copyNow: Marks) =>
  mergeMarks(copyBase, board, copyNow, { editsWin: true });

/** The same marks, whatever order their keys came in. */
export function sameMarks(a: Marks, b: Marks) {
  const sorted = (o: Record<string, unknown>) =>
    Object.keys(o)
      .sort()
      .map((k) => [k, o[k]]);
  return same(sorted(a.free), sorted(b.free)) && same(sorted(a.items), sorted(b.items));
}

/** The marks with some free places changed: a place for a key, or null to put it back where the layout has it. */
export function withFree(marks: Marks, patch: Record<string, Free | null>): Marks {
  const free = { ...marks.free };
  for (const [key, spot] of Object.entries(patch)) {
    if (spot) free[key] = spot;
    else delete free[key];
  }
  return { ...marks, free };
}

/** The z the next frame moved gets: above every other. */
export const topZ = (marks: Marks) => Math.max(0, ...Object.values(marks.free).map((f) => f.z)) + 1;

/** How full the marks are, 0 to 1: by objects and by size, the size counted as the studio counts it (UTF-8 bytes of
 *  compact JSON, backend/scene/canvas_marks.py) against a little less than its limit, so the page stops first. */
export function fullness(marks: Marks) {
  const objects = Object.keys(marks.free).length + Object.keys(marks.items).length;
  return Math.max(objects / MAX_OBJECTS, jsonBytes(marks) / (MAX_BYTES * 0.97));
}

/** Only the places, texts and strokes the studio keeps (keys of the known shapes, numbers in bounds, ink.ts readInk):
 *  one bad one must never stop every later save. */
export function sendable(marks: Marks): Marks {
  const ok = (n: number, low: number, high: number) => Number.isFinite(n) && n >= low && n <= high;
  const free: Record<string, Free> = {};
  for (const [key, spot] of Object.entries(marks.free))
    if (
      freeKeyOk(key) &&
      ok(spot.x, -COORD, COORD) &&
      ok(spot.y, -COORD, COORD) &&
      Number.isInteger(spot.z) &&
      ok(spot.z, 0, 1e9) &&
      ok(spot.at, 0, 1e11) &&
      (spot.after === undefined || (Number.isInteger(spot.after) && ok(spot.after, 0, 1e12)))
    )
      free[key] = spot;
  return { free, items: readInks(marks.items) };
}

type OnCanvas = {
  items: number[]; // the library items on the canvas (the whole list, loaded)
  files: number[]; // the NeuralCore files on it
  stacks: Set<string>; // the keys of the stacks of takes on it
  was?: Set<string>; // the free keys of what this page saw on the canvas before
};

/** The free places of what is no longer on the canvas: an item or a file that is gone (it was seen here and is not now,
 *  or its id is below the newest one loaded, so it is not one that has not loaded yet), a stack that is no more. A place
 *  of something newer than anything loaded is kept: it may not have loaded yet. */
export function staleKeys(free: Record<string, Free>, on: OnCanvas): string[] {
  const items = new Set(on.items);
  const files = new Set(on.files);
  const newestItem = Math.max(0, ...on.items);
  const newestFile = Math.max(0, ...on.files);
  return Object.keys(free).filter((key) => {
    if (key.startsWith('stack:')) return !on.stacks.has(key.slice('stack:'.length));
    if (key.startsWith('kit:')) {
      const id = Number(key.slice(4));
      return !files.has(id) && (id < newestFile || !!on.was?.has(key));
    }
    const id = Number(key);
    return !items.has(id) && (id < newestItem || !!on.was?.has(key));
  });
}
