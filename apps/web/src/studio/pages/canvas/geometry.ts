// The canvas's measures and the shapes its layout is made of. A frame is FRAME canvas units wide; its height follows
// the picture. The saved layout (GET/PUT /api/boards/canvas) is a Layout, exactly as the classic canvas saved it; the
// frames moved freely are kept beside it (marks.ts, /api/boards/canvas-marks).

import type { Item } from '../../../common/media/item';

export const FRAME = 240; // width of every frame, in canvas units
export const SLATE = 24; // room under a frame for its line of facts
export const LABEL = 144; // room left of a row for the name of its shot
export const GAP = 48;
// The selection's bar (Selection.tsx) is part of the canvas, fixed under its frame's line of facts: BAR_GAP below the
// facts, BAR_H high and FRAME wide. Every row of frames keeps BAR_ROOM free below its facts (arrange.ts), selected or
// not, so the bar never lies on the next row and nothing moves when a frame is clicked. Columns keep GAP.
export const BAR_GAP = 8;
export const BAR_H = 52;
export const BAR_ROOM = BAR_GAP + BAR_H + BAR_GAP;
export const BAR_MIN_ZOOM = 0.25; // further out its buttons are too small to press safely: no bar
export const SNAP = 8;
export const MIN_ZOOM = 0.1;
export const MAX_ZOOM = 3; // 300%: close enough to check a face or a hand
export const ACTIVE = ['queued', 'running'];
// A job that failed stays on the canvas, where its result would have been, saying why, for this long: a frame that just
// vanished would look like the studio losing work.
export const STACK_STEP = 6; // how far each earlier take peeks out from behind the one on top, up and to the right
export const STACK_SHOWN = 3; // earlier takes drawn behind it; more are there, one switch away
export const BOARD_PAD = 20; // inside a board, around its frames
export const BOARD_HEAD = 64; // the board's title, with room for it to grow as the canvas zooms out
export const ENTRY_NAME = 22; // the name of an entry, above its frame

// The boards left of the shots, left to right: the final video (every clip patched into one), the outputs, then the
// module's NeuralCore by type. A picture that is a NeuralCore entry, or a finished cut, sits on its board and not in a
// shot row.
export const BOARDS: [string, string][] = [
  ['final', 'Final video'],
  ['outputs', 'Outputs'],
  ['character', 'Characters'],
  ['background', 'Locations'],
  ['prop', 'Props'],
  ['outfit', 'Outfits'],
  ['style', 'Styles'],
  ['voice', 'Voices'],
  ['script', 'Scripts'],
  ['other', 'Other'],
];
export const BOARD_LABEL: Record<string, string> = Object.fromEntries(BOARDS);
export const FINAL_CUTS = ['edit/assemble', 'edit/film']; // the whole film (backend/scene/placement.py FINISHED)

// The edits that make a finished cut (placement.CUTS): the agent's own ffmpeg cut, besides the two above.
const CUTS = ['edit/ffmpeg', ...FINAL_CUTS];

/** The whole film (placement.is_final): an assembled film, as before Task 29, or a finished cut (CUTS) that is a video
 *  and whose job put it on Final video. A picture or a voiceover naming Final video is not one. */
export function isFinalCut(item: { workflow: string; kind?: string; settings?: unknown }) {
  if (FINAL_CUTS.includes(item.workflow)) return true;
  const said = (item.settings as { board?: unknown } | null | undefined)?.board;
  return (
    CUTS.includes(item.workflow) &&
    (item.kind ?? 'video') === 'video' &&
    typeof said === 'string' &&
    said.trim().toLowerCase() === 'final video'
  );
}

/** A key on the canvas: a library item id, 'job:<id>' while it is being made, or 'kit:<id>' for a NeuralCore file. */
export type Key = number | string;

/** One shot: its frames left to right. shot: the story shot number of a row the agent's numbered shots made. */
export type Row = { id: number; name: string; keys: Key[]; shot?: number };

/** The saved layout. picks: which take of a stack the user put on top, {stack key: {key, count}}; a new take (count
 *  changes) goes on top again. */
export type Layout = { rows: Row[]; count: number; picks: Record<string, { key: Key; count: number }> };

export type Stack = { key: string; members: Key[]; shot?: number };

/** Where its row puts a frame. On a stack: how deep it is, which take, and the stack. */
export type Spot = {
  x: number;
  y: number;
  h: number;
  depth?: number;
  stack?: Stack;
  takeNo?: number;
  spread?: boolean; // a take laid out beside the others, not stacked on them
  label?: string;
  board?: boolean;
  entry?: KitEntry;
  output?: boolean; // a take on the Outputs board: its name is not written on it
  home?: string; // the board it is on (BOARDS' id, or 'named:<name>')
  shot?: string; // the name of the shot it is in (a row's, or a shot on Outputs)
  free?: boolean; // moved freely (marks.ts): drawn where it was dropped, above the rows and the boards
  kept?: boolean; // its own place (or its stack's) is in the marks: it can be put back
  z?: number; // a free frame's place in the pile: the one moved last on top
  name?: string; // a free frame's label: its shot's name and take, as it no longer stands beside them
  newer?: number; // the approved take of a stack (Task 57): how many takes of its shot came after it
  approvedTakes?: number; // on an approved take, when more than one of its stack is approved (its stack changed since)
};

/** The approved take of a stack that counts (approval.winner_first on the server): the latest approved, then the
 *  higher id. `approvedAt`: when a key was approved, -1 when it isn't. */
export function winnerOf(members: Key[], approvedAt: (key: Key) => number) {
  let best: Key | undefined;
  for (const key of members) {
    const at = approvedAt(key);
    if (at < 0) continue;
    const was = best === undefined ? -1 : approvedAt(best);
    if (best === undefined || at > was || (at === was && Number(key) > Number(best))) best = key;
  }
  return best;
}

export type Band = { row: Row; y: number; h: number };

export type BoardCard = {
  id: string; // BOARDS' id, or 'named:<name>'
  label: string;
  count: number;
  x: number;
  y: number;
  w: number;
  h: number;
  names: { text: string; x: number; y: number; final?: boolean }[];
  // A board laid out in shots (Outputs): the name of each shot down its left side, and a line between two shots.
  shots?: { text: string; x: number; y: number; h: number }[];
  lines?: { x: number; y: number; w: number }[];
};

export const SHOT_COLUMN = 96; // on a board laid out in shots, room left of a shot's takes for its name

export type KitEntry = {
  id: number;
  name: string;
  type?: string;
  tag?: string;
  kind: string;
  item?: number | null;
  url?: string;
};

/** Named boards and their stacks, as finished jobs placed them (GET /api/library/placement). */
export type Placed = { boards: { name: string; stacks?: { group: string; items?: number[] }[] }[] };

export const clamp = (n: number, low: number, high: number) => Math.max(low, Math.min(high, n));

export const heightOf = (item?: Item) => {
  const c = item?.context ?? {};
  return Math.round(FRAME * (c.width && c.height ? c.height / c.width : 9 / 16));
};

/** A frame's place in its shot, counted as takes from the left; a take on a stack says which of how many it is. */
export const take = (spot: Spot) => spot.label || `Take ${Math.round(spot.x / (FRAME + GAP)) + 1}`;

/** The number of the story shot a job was made for (its settings' shot_number, see backend/scene/placement.py), or
 *  null. Results with one sit in the row of that shot, rows in order of their numbers, and a retake stacks on it. */
export const shotNumber = (settings: unknown) => {
  const n = (settings as { shot_number?: unknown } | null | undefined)?.shot_number;
  return typeof n === 'number' && Number.isInteger(n) && n > 0 ? n : null;
};

/** The clips a final cut was made of, by library id (its settings' clips: ids, or {id}). */
export const clipsOf = (settings: unknown): number[] => {
  const s = settings as { clips?: unknown; inputs?: unknown } | null | undefined;
  // an assembled film's clips, or the inputs an ffmpeg cut read ([{name, item}])
  const clips = Array.isArray(s?.clips) ? s.clips : Array.isArray(s?.inputs) ? s.inputs : null;
  return clips
    ? clips
        .map((c) =>
          typeof c === 'number'
            ? c
            : ((c as { id?: unknown; item?: unknown } | null)?.id ?? (c as { item?: unknown } | null)?.item),
        )
        .filter((id): id is number => typeof id === 'number')
    : [];
};

/** The frame something was made from: sent with the job, or the first clip of an edit. */
export const parentOf = (settings: unknown): Key | null => {
  const s = settings as { parent?: Key; clips?: { id?: Key }[] } | null | undefined;
  return (s && (s.parent || (Array.isArray(s.clips) && s.clips[0] && s.clips[0].id))) || null;
};

/** What a row is called: the name given to it, its shot number, or, for a row with no number, the next numbers after
 *  the highest one, so two rows are never both called "Shot 3". */
export function rowName(rows: Row[], row: Row, plain = false) {
  if (row.name && !plain) return row.name;
  if (row.shot) return `Shot ${row.shot}`;
  const top = Math.max(0, ...rows.filter((r) => r.shot).map((r) => r.shot ?? 0));
  return `Shot ${top + rows.filter((r) => !r.shot).indexOf(row) + 1}`;
}

/** rowName(rows, row) for the rows of `rows`, each name worked out once: the highest shot number and each unnumbered
 *  row's place among the unnumbered ones are found once for all rows, not again for every row (arrange() names them
 *  all). The same names as rowName gives. */
export function rowNamer(rows: Row[]) {
  let top: number | null = null;
  let unnumbered: Map<Row, number> | null = null;
  return (row: Row) => {
    if (row.name) return row.name;
    if (row.shot) return `Shot ${row.shot}`;
    top ??= Math.max(0, ...rows.filter((r) => r.shot).map((r) => r.shot ?? 0));
    if (!unnumbered) {
      unnumbered = new Map();
      let i = 0;
      for (const r of rows) {
        if (r.shot) continue;
        if (!unnumbered.has(r)) unnumbered.set(r, i); // indexOf: the first place it is at
        i++;
      }
    }
    return `Shot ${top + (unnumbered.get(row) ?? -1) + 1}`;
  };
}

/** A stack's members put in the order they are drawn: the one on top first. The newest is on top unless the user
 *  switched to another take since the last one came, or one is approved (Task 57): the approved take stays on top
 *  when a new take arrives (the user may still look at another by switching to it). */
export function stacked(layout: Layout, key: string, members: Key[], approvedAt?: (key: Key) => number) {
  const pick = layout.picks[key];
  const top =
    pick && pick.count === members.length && members.includes(pick.key)
      ? pick.key
      : ((approvedAt && winnerOf(members, approvedAt)) ?? members[0]);
  return [top, ...members.filter((k) => k !== top)];
}

/** The layout as saved, made safe to use: rows with keys, a count, picks. */
export function readLayout(saved: unknown): Layout {
  const s = (saved ?? {}) as Partial<Layout>;
  return {
    rows: Array.isArray(s.rows) ? s.rows.filter((row) => row && Array.isArray(row.keys)) : [],
    count: Number(s.count) || 0,
    picks: s.picks && typeof s.picks === 'object' && !Array.isArray(s.picks) ? s.picks : {},
  };
}

/** The frames' outer edges, in canvas units. A box with its own width (`w`: a text or a stroke) has no line of facts
 *  under it. */
export function bounds(list: { x: number; y: number; h: number; w?: number }[]) {
  return {
    x: Math.min(...list.map((b) => b.x)),
    y: Math.min(...list.map((b) => b.y)),
    right: Math.max(...list.map((b) => b.x + (b.w ?? FRAME))),
    bottom: Math.max(...list.map((b) => b.y + b.h + (b.w === undefined ? SLATE : 0))),
  };
}

/** The frame the bar goes under: the lowest of the selected ones (its bottom edge), the leftmost when two are equally
 *  low. */
export function barFrame(spots: Spot[]) {
  let best: Spot | undefined;
  for (const spot of spots) {
    if (!best) best = spot;
    else {
      const low = spot.y + spot.h - (best.y + best.h);
      if (low > 0.5 || (Math.abs(low) <= 0.5 && spot.x < best.x)) best = spot;
    }
  }
  return best;
}

/** Where the bar is, in canvas units: under the frame's line of facts, its left edge on the frame's. */
export const barBox = (spot: Spot) => ({ x: spot.x, y: spot.y + spot.h + SLATE + BAR_GAP, w: FRAME, h: BAR_H });
