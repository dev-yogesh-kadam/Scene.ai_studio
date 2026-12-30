// The frames moved freely (marks.ts), put where they were dropped: called by arrange() once every frame has its place
// in a row or on a board, it moves those frames to their own x and y, above everything else (the one moved last on
// top), and names them after their shot, as they no longer stand beside its name. A stack of takes moves as one; a
// take of a free shot made after it was moved (a higher library id than its shot had then: ids, not clocks) is drawn
// beside it, not far away in its row, and stays beside the first take of that shot that was freed. Also what a drop means
// (dropTarget): a shot row, the line between two rows, a board, or the empty canvas.

import type { Item } from '../../../common/media/item';
import type { PlacingJob } from './arrange';
import {
  FRAME,
  GAP,
  LABEL,
  SLATE,
  STACK_SHOWN,
  shotNumber,
  take,
  type Band,
  type BoardCard,
  type Key,
  type Spot,
} from './geometry';
import { freeKey, stackFree, type Free } from './marks';

const ABOVE = 10; // a free frame's z-index starts here: above the rows, the boards and the stacks in them
const PER = STACK_SHOWN + 2; // z-indexes one free frame (or stack) takes

/** The key on the canvas a free key names: a library item's id is a number. */
export const keyOf = (free: string): Key => (/^\d+$/.test(free) ? Number(free) : free);

/** What a free frame says under it: its shot and take, or nothing (a frame on a board keeps its board's name). */
function nameOf(spot: Spot) {
  if (spot.board && !spot.output) return undefined;
  if (spot.output) return [spot.shot, spot.label].filter(Boolean).join(' · ') || undefined;
  return [spot.shot, take(spot)].filter(Boolean).join(' · ');
}

type Input = { spots: Map<Key, Spot>; free: Record<string, Free>; items: Item[]; jobs: PlacingJob[] };

export function placeFree({ spots, free, items, jobs }: Input) {
  const marks = Object.entries(free);
  if (!marks.length) return;
  // the pile: the one moved last on top (z), the same z in key order so every page draws the same
  const rank = new Map(
    [...marks].sort(([a, fa], [b, fb]) => fa.z - fb.z || (a < b ? -1 : a > b ? 1 : 0)).map(([key], i) => [key, i]),
  );
  const zOf = (key: string) => ABOVE + (rank.get(key) ?? 0) * PER;

  // Stacks of takes (not laid out side by side): their members, by the stack's key.
  const stacks = new Map<string, Key[]>();
  for (const [key, spot] of spots) {
    if (!spot.stack || spot.spread) continue;
    const members = stacks.get(spot.stack.key);
    if (members) members.push(key);
    else stacks.set(spot.stack.key, [key]);
  }

  const moveStack = (members: Key[], to: Free, z: number) => {
    const top = members.map((k) => spots.get(k)!).find((spot) => !spot.depth) ?? spots.get(members[0])!;
    const dx = to.x - top.x;
    const dy = to.y - top.y;
    for (const k of members) {
      const spot = spots.get(k)!;
      const depth = Math.min(spot.depth ?? 0, STACK_SHOWN);
      spots.set(k, { ...spot, x: spot.x + dx, y: spot.y + dy, free: true, kept: true, z: z + STACK_SHOWN + 1 - depth });
    }
  };

  // the first free take of each numbered shot (the lowest `after`): later takes are drawn beside it
  const leaders = new Map<number, { key: string; spot: Free; after: number }>();
  type Made = { settings?: unknown; created: number };
  const settingsOf = new Map<Key, Made>([
    ...items.map((i): [Key, Made] => [i.id, i]),
    ...jobs.map((j): [Key, Made] => ['job:' + j.id, j]),
  ]);
  const moved = new Set<string>(); // stacks already moved
  for (const [fk, to] of marks) {
    if (fk.startsWith('stack:')) {
      const stackKey = fk.slice('stack:'.length);
      const members = stacks.get(stackKey);
      if (members && !moved.has(stackKey)) {
        moved.add(stackKey);
        moveStack(members, to, zOf(fk));
      }
      continue;
    }
    const key = keyOf(fk);
    const spot = spots.get(key);
    if (!spot) continue; // not on the canvas (yet): its place is kept, nothing is drawn
    if (spot.stack && !spot.spread) {
      // one take of a stack moved before it was a stack: the stack goes there, unless it has a place of its own
      const stackKey = spot.stack.key;
      if (!moved.has(stackKey) && !(stackFree(spot.stack) in free)) {
        moved.add(stackKey);
        moveStack(stacks.get(stackKey) ?? [key], to, zOf(fk));
      }
      continue;
    }
    spots.set(key, {
      ...spot,
      x: to.x,
      y: to.y,
      free: true,
      kept: true,
      z: zOf(fk) + STACK_SHOWN + 1,
      name: nameOf(spot),
    });
    const n = typeof key === 'number' ? shotNumber(settingsOf.get(key)?.settings) : null;
    const after = to.after ?? (key as number); // kept before `after` was: what came after this take
    const was = n ? leaders.get(n) : undefined;
    if (n && (!was || after < was.after || (after === was.after && fk < was.key)))
      leaders.set(n, { key: fk, spot: to, after });
  }

  // A take of a free shot made after it was moved (and work making one): beside it, left to right as they came.
  if (!leaders.size) return;
  // a take with a higher id than its shot had when the leader was freed, and work making one, in the order they came
  const followers = new Map<number, { key: Key; order: number }[]>();
  for (const [key, spot] of spots) {
    if (spot.free || (spot.stack && !spot.spread) || freeKey(key) in free) continue;
    const made = settingsOf.get(key);
    const n = made && shotNumber(made.settings);
    const leader = n ? leaders.get(n) : undefined;
    if (!n || !leader) continue;
    if (typeof key === 'number' && key <= leader.after) continue; // made before it was freed: stays in its row
    // work in progress comes after every finished take
    const order = typeof key === 'number' ? key : 1e15 + made.created;
    const list = followers.get(n);
    if (list) list.push({ key, order });
    else followers.set(n, [{ key, order }]);
  }
  for (const [n, list] of followers) {
    const leader = leaders.get(n)!;
    list
      .sort((a, b) => a.order - b.order || String(a.key).localeCompare(String(b.key)))
      .forEach(({ key }, i) => {
        const spot = spots.get(key)!;
        spots.set(key, {
          ...spot,
          x: leader.spot.x + (i + 1) * (FRAME + GAP),
          y: leader.spot.y,
          free: true,
          z: zOf(leader.key) + STACK_SHOWN + 1,
          name: nameOf(spot),
        });
      });
  }
}

/** Where dragged frames would land, by where the pointer is (canvas units): on a board (`card`), on the line between
 *  two shots or above the first (`gap`, a new shot there), in a shot (`band`), or on the empty canvas (none of them).
 *  The shots are the lanes left of x 0 (their names) out to a frame beyond the longest shot. */
export function dropTarget(bands: Band[], cards: BoardCard[], at: { x: number; y: number }, gap: number) {
  const card = cards.find((c) => at.x >= c.x && at.x <= c.x + c.w && at.y >= c.y && at.y <= c.y + c.h);
  if (card) return { card, gap: -1, band: undefined };
  const width = Math.max(1, ...bands.map((b) => b.row.keys.length)) * (FRAME + GAP);
  const across = at.x >= -LABEL - GAP / 2 && at.x <= width + FRAME;
  if (!across || !bands.length) return { card: undefined, gap: -1, band: undefined };
  if (gap >= 0) return { card: undefined, gap, band: undefined };
  const band = bands.find((b) => at.y >= b.y - GAP / 2 && at.y < b.y + b.h + SLATE + GAP / 2);
  return { card: undefined, gap: -1, band };
}
