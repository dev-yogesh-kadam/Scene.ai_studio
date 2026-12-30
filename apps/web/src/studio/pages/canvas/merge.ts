// Two people on one canvas: when a save is refused because someone else saved first (409), this page's own changes
// are put on top of the newest layout. Pure, so it is tested on its own (merge.test.ts).
//
// `base` is the layout this page's changes started from, `mine` this page's layout now, `theirs` the newest kept one.
// What this page changed (a frame moved, removed or newly placed, a shot named, a take put on top) is applied to
// theirs; everything else is theirs. The same frame moved by both: this save is the later one, so its place wins, for
// that frame only. No frame appears twice, and none disappears unless this page removed it.

import type { Key, Layout, Row } from './geometry';

type Where = { row: number; index: number };

function places(layout: Layout) {
  const found = new Map<Key, Where>();
  for (const row of layout.rows) row.keys.forEach((key, i) => found.set(key, { row: row.id, index: i }));
  return found;
}

/** The positions (into `list`) of a longest run of increasing values: the frames that kept their order. */
function longestRun(list: number[]) {
  const tails: number[] = []; // index into list of the smallest tail of a run of each length
  const back: number[] = new Array<number>(list.length).fill(-1);
  list.forEach((value, i) => {
    let lo = 0;
    let hi = tails.length;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (list[tails[mid]] < value) lo = mid + 1;
      else hi = mid;
    }
    if (lo) back[i] = tails[lo - 1];
    tails[lo] = i;
  });
  const kept = new Set<number>();
  for (let i = tails.length ? tails[tails.length - 1] : -1; i >= 0; i = back[i]) kept.add(i);
  return kept;
}

/** The frames this page moved or placed: in another row than before, new, or out of order within their row (the
 *  fewest frames that, moved, give this order; the others only shifted because of them). */
function movedFrames(was: Map<Key, Where>, mine: Layout) {
  const moved = new Set<Key>();
  for (const row of mine.rows) {
    const stayed = row.keys.filter((key) => was.get(key)?.row === row.id);
    const kept = longestRun(stayed.map((key) => was.get(key)!.index));
    stayed.forEach((key, i) => {
      if (!kept.has(i)) moved.add(key);
    });
    for (const key of row.keys) if (was.get(key)?.row !== row.id) moved.add(key);
  }
  return moved;
}

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

/** `renumberTheirs`: of two different new rows with one number, theirs gets a new number and mine keeps it (a copy
 *  put back as `theirs`, the board everyone sees as `mine`: putBackLayout). */
export function mergeLayouts(base: Layout, mine: Layout, theirs: Layout, { renumberTheirs = false } = {}): Layout {
  const was = places(base);
  const now = places(mine);
  const baseRows = new Map(base.rows.map((r) => [r.id, r]));
  const mineRows = new Map(mine.rows.map((r) => [r.id, r]));
  let rows: Row[] = theirs.rows.map((r) => ({ ...r, keys: [...r.keys] }));
  const theirIds = new Set(rows.map((r) => r.id));

  // A shot row this page made whose number someone else's different new row took: it gets a number of its own. The
  // same new row made on both pages (the same number and name, frames in common: both placed the same result) is one.
  let top = Math.max(0, theirs.count, mine.count, ...rows.map((r) => r.id), ...mine.rows.map((r) => r.id));
  const renumbered = new Map<number, number>();
  let grew = false;
  for (const r of mine.rows) {
    if (baseRows.has(r.id) || !theirIds.has(r.id)) continue;
    const their = rows.find((x) => x.id === r.id)!;
    const shared =
      their.name === r.name && (r.keys.some((k) => their.keys.includes(k)) || !r.keys.length || !their.keys.length);
    if (!shared) {
      grew = true;
      if (renumberTheirs) their.id = ++top;
      else renumbered.set(r.id, ++top);
    }
  }
  const idOf = (id: number) => renumbered.get(id) ?? id;

  // Shots this page named (or numbered) again.
  for (const r of mine.rows) {
    const before = baseRows.get(r.id);
    const target = rows.find((x) => x.id === idOf(r.id));
    if (before && target) {
      if (r.name !== before.name) target.name = r.name;
      if (r.shot !== before.shot) target.shot = r.shot;
    }
  }

  // Frames this page moved or placed, and those it took away.
  const touched = movedFrames(was, mine);
  const removed = new Set<Key>([...was.keys()].filter((key) => !now.has(key)));
  for (const r of rows) r.keys = r.keys.filter((k) => !touched.has(k) && !removed.has(k));

  for (const [mineIndex, r] of mine.rows.entries()) {
    r.keys.forEach((key, i) => {
      if (!touched.has(key)) return;
      let target = rows.find((x) => x.id === idOf(r.id));
      if (!target) {
        // a row this page made (or kept) that theirs doesn't have: after the row before it in this page's order
        target = { ...r, id: idOf(r.id), keys: [] };
        const prev = mine.rows[mineIndex - 1];
        const at = prev ? rows.findIndex((x) => x.id === idOf(prev.id)) : -1;
        rows.splice(at + 1, 0, target);
      }
      const prev = i ? r.keys[i - 1] : null;
      const found = prev == null ? -1 : target.keys.indexOf(prev);
      const at = prev == null ? 0 : found >= 0 ? found + 1 : Math.min(i, target.keys.length);
      target.keys.splice(at, 0, key);
    });
  }

  // never twice
  const seen = new Set<Key>();
  for (const r of rows)
    r.keys = r.keys.filter((k) => {
      if (seen.has(k)) return false;
      seen.add(k);
      return true;
    });
  // a row this page took away goes, unless someone else's frames are in it
  rows = rows.filter((r) => !(baseRows.has(r.id) && !mineRows.has(r.id) && r.keys.length === 0));

  // takes put on top
  const picks = { ...theirs.picks };
  for (const key of new Set([...Object.keys(base.picks), ...Object.keys(mine.picks)])) {
    if (same(mine.picks[key], base.picks[key])) continue;
    if (mine.picks[key] === undefined) delete picks[key];
    else picks[key] = mine.picks[key];
  }

  return { rows, count: Math.max(theirs.count, mine.count, grew ? top : 0), picks };
}

export const sameLayout = (a: Layout, b: Layout) => same(a, b);

/** A layout kept in this browser put back on the board (reliableSave's putBack): the board's newer changes win, and of
 *  two new shots with one number, the board's keeps it (others see it already) and the copy's gets a new one. */
export const putBackLayout = (copyBase: Layout, board: Layout, copyNow: Layout) =>
  mergeLayouts(copyBase, board, copyNow, { renumberTheirs: true });
