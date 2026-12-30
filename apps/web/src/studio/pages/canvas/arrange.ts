// Where everything goes on the canvas, worked out from the saved layout, the library, the jobs, the NeuralCore and the
// frames moved freely. Every shot is a row. Work made from scratch starts a new row at the bottom; work made from a
// frame (continued from it, re-run, trimmed, split) joins that frame's row at the right end. A numbered shot's takes sit
// side by side at the left of its row. The boards left of the shots hold the NeuralCore's entries, the outputs and the
// final video. A frame moved freely (free.ts) keeps its place in its row or on its board (an empty place there, where
// "Put back" returns it) and is drawn where it was dropped. Dropped on a shot (dropInto) a frame joins that shot. Texts
// and drawings (ink.ts) are not arranged: they stay where they were put.
// Pure: it returns a new layout and changes nothing it is given.

import type { Job } from '@scene/shared/types/api';
import { timing } from '@scene/shared/monitor';
import type { Item } from '../../../common/media/item';
import {
  ACTIVE,
  BAR_ROOM,
  BOARD_HEAD,
  BOARD_LABEL,
  BOARD_PAD,
  BOARDS,
  ENTRY_NAME,
  FINAL_CUTS,
  isFinalCut,
  FRAME,
  GAP,
  LABEL,
  SLATE,
  SHOT_COLUMN,
  STACK_SHOWN,
  STACK_STEP,
  clipsOf,
  heightOf,
  parentOf,
  shotNumber,
  stacked,
  rowNamer,
  type Band,
  type BoardCard,
  type Key,
  type KitEntry,
  type Layout,
  type Placed,
  type Row,
  type Spot,
  type Stack,
  winnerOf,
} from './geometry';
import { placeFree } from './free';
import type { Free } from './marks';

/** A job as the live connection gives it, with the settings it was sent with. */
export type CanvasJob = Job & { settings?: Record<string, unknown>; error?: string; reason?: string; summary?: string };

/** What of a job places it on the canvas: all arrange() (and placeFree) reads of one. Its progress (step, eta,
 *  position) is not in it, so a job only moving on lays nothing out again; its frame reads that from the live jobs. */
export type PlacingJob = Pick<
  CanvasJob,
  'id' | 'status' | 'project_id' | 'workflow' | 'name' | 'created' | 'finished'
> & {
  settings?: Record<string, unknown>;
};

/** The settings that place a job: its board, shot number, parent and clips (parentOf, shotNumber, boardFor). */
const PLACING_SETTINGS = ['board', 'shot_number', 'parent', 'clips'] as const;

/** A job with only what places it. */
export function placingJob(job: CanvasJob): PlacingJob {
  const { id, status, project_id, workflow, name, created, finished } = job;
  const out: PlacingJob = { id, status, project_id, workflow, name, created, finished };
  const s = job.settings;
  if (s && typeof s === 'object') {
    const kept: Record<string, unknown> = {};
    for (const key of PLACING_SETTINGS) if (key in s) kept[key] = s[key];
    out.settings = kept;
  } else if ('settings' in job) out.settings = s;
  return out;
}

/** The live jobs with only what places them (a stable function: the query's select, see useCanvasLayout). */
export const placingJobs = (jobs: readonly CanvasJob[]) => jobs.map(placingJob);

export type OnBoard = { board: string; name: string; stack?: Stack };

export type Arranged = {
  layout: Layout;
  spots: Map<Key, Spot>;
  bands: Band[];
  cards: BoardCard[];
  onBoard: Map<number, OnBoard>;
  jobs: PlacingJob[]; // the jobs drawn as frames: running or waiting (their progress: the live jobs, by id)
};

type Input = {
  layout: Layout;
  items: Item[];
  jobs: PlacingJob[];
  entries: KitEntry[];
  placed: Placed;
  project: number;
  now: number; // seconds
  free?: Record<string, Free>; // the frames moved freely (marks.ts)
};

const copy = (layout: Layout): Layout => ({
  rows: layout.rows.map((row) => ({ ...row, keys: [...row.keys] })),
  count: layout.count,
  picks: { ...layout.picks },
});

/** The board a name given by a job goes on: one of the usual boards by its label ("Characters"), or one of its own. */
const boardOf = (name: string) => {
  const known = BOARDS.find(([, label]) => label.toLowerCase() === String(name).toLowerCase());
  return known ? known[0] : 'named:' + name;
};

/** A work in progress drawn on a board: a job whose result goes there. n: the story shot it makes, if any. */
type Pending = { key: string; board: string; name: string; n: number | null; created: number };

/** How long a result its job sent to a board may wait to be placed there by the server (a moment, usually) and still be
 *  drawn on that board meanwhile, rather than in the shots for a moment and then on the board. */
const PLACING = 600;

/** arrange(), timed for the studio's speed numbers (Task 45: canvas_layout, sent only for measured pages). */
export function arrange(input: Input): Arranged {
  const from = performance.now();
  const done = arrangeNow(input);
  timing('canvas_layout', performance.now() - from, done.spots.size);
  return done;
}

function arrangeNow({ layout: saved, items, jobs: every, entries, placed, project, now, free = {} }: Input): Arranged {
  // an export for Premiere is a job too, but it makes a download, not a frame: never drawn on the canvas
  const all = every.filter((j) => j.workflow !== 'edit/premiere');
  const layout = copy(saved);
  const mine = (j: PlacingJob) => !project || j.project_id === project;
  // The board a job's result goes on (placement.py): the one its settings name, if the canvas has it; the whole film on
  // Final video. Null: the result goes in the shots.
  const shown = new Set([...BOARDS.map(([id]) => id), ...placed.boards.map((b) => boardOf(b.name))]);
  const boardFor = (settings: unknown, workflow: string) => {
    const said = (settings as { board?: unknown } | null | undefined)?.board;
    const name = typeof said === 'string' ? said.trim() : '';
    if (FINAL_CUTS.includes(workflow) && (!name || boardOf(name) === 'outputs')) return 'final';
    const board = name ? boardOf(name) : null;
    return board && shown.has(board) ? board : null;
  };
  // Only work in progress is drawn; a job that failed leaves nothing on the canvas (the chat says why).
  const jobs = all.filter((j) => ACTIVE.includes(j.status) && mine(j));
  const known = new Set(items.map((i) => i.id));
  // the jobs whose results are here (looked up, never searched for in the items)
  const made = new Set<unknown>(items.map((i) => i.job_id));
  // A job that has just finished keeps its place until what it made comes in (a moment later), so the result lands
  // where the job was and the shots never trade places. Two minutes at most: a job may make nothing to show here.
  // (A job making something for a board holds no place in the shots: it is drawn on its board, see pending.)
  const landing = all.filter(
    (j) =>
      j.status === 'done' &&
      mine(j) &&
      j.finished &&
      now - j.finished < 120 &&
      !made.has(j.id) &&
      !boardFor(j.settings, j.workflow),
  );
  const live = new Set([...jobs, ...landing].map((j) => 'job:' + j.id));

  // Kept for the time of this call, in step with every change to the rows below, so nothing is searched for again:
  // each row's place (rows are only added at the end until the placing is done), the rows each key is in, and the
  // row of each shot number (the first one, as a search would find).
  const at = new Map<Row, number>();
  const holding = new Map<Key, Set<Row>>();
  const shotRows = new Map<unknown, Row>();
  const hold = (key: Key, row: Row) => {
    const rows = holding.get(key);
    if (rows) rows.add(row);
    else holding.set(key, new Set([row]));
  };
  /** Takes a key out of every row it is in. */
  const takeOut = (key: Key) => {
    for (const row of holding.get(key) ?? []) row.keys = row.keys.filter((k) => k !== key);
    holding.delete(key);
  };
  layout.rows.forEach((row, i) => {
    at.set(row, i);
    for (const key of row.keys) hold(key, row);
    if (!shotRows.has(row.shot)) shotRows.set(row.shot, row);
  });
  /** The first row the key is in. */
  const rowOf = (key: Key) => {
    let first: Row | undefined;
    for (const row of holding.get(key) ?? []) if (!first || at.get(row)! < at.get(first)!) first = row;
    return first;
  };
  const newRow = () => {
    const row: Row = { id: ++layout.count, name: '', keys: [] };
    at.set(row, layout.rows.push(row) - 1);
    return row;
  };
  // The row of a numbered shot, made when its first take comes.
  const shotRow = (n: number) => {
    const found = shotRows.get(n);
    if (found) return found;
    const row = Object.assign(newRow(), { shot: n });
    shotRows.set(n, row);
    return row;
  };
  const add = (row: Row, key: Key) => {
    row.keys.push(key);
    hold(key, row);
  };

  const onBoard = new Map<number, OnBoard>();
  for (const e of entries)
    if (e.item && known.has(e.item))
      onBoard.set(e.item, { board: e.tag && e.tag in BOARD_LABEL ? e.tag : 'other', name: e.name });
  for (const item of items)
    if (isFinalCut(item) && !onBoard.has(item.id)) onBoard.set(item.id, { board: 'final', name: item.name });
  // A result its job put on a named board ("Characters", "Outputs") sits there, on the stack of what it is a version of.
  const named = new Map(items.map((i) => [i.id, i]));
  for (const board of placed.boards) {
    for (const s of board.stacks || []) {
      const members = (s.items || []).filter((id) => known.has(id));
      if (!members.length) continue;
      const stack = { key: `board:${board.name}:${s.group}`, members };
      // A finished cut placed on Outputs before Final video was a board of its own moves there.
      const home = isFinalCut(named.get(members[0])!) ? 'final' : boardOf(board.name);
      for (const id of members) onBoard.set(id, { board: home, name: named.get(id)!.name, stack });
    }
  }
  // A result just made for a board, not placed there yet: on that board already, where its job was drawn, so it never
  // shows in the shots for a moment and then jumps.
  for (const item of items) {
    if (onBoard.has(item.id) || now - item.created > PLACING) continue;
    const board = boardFor(item.settings, item.workflow);
    if (board) onBoard.set(item.id, { board, name: item.name });
  }
  // A job making something for a board is drawn on that board, where its result will be (an agent's shot: on Outputs,
  // in the row of its shot number), never in the shots: the result stays where its job was.
  const pending: Pending[] = [];
  for (const job of all) {
    if (!ACTIVE.includes(job.status) || !mine(job)) continue;
    const board = boardFor(job.settings, job.workflow);
    if (board)
      pending.push({ key: 'job:' + job.id, board, name: job.name, n: shotNumber(job.settings), created: job.created });
  }
  const pendingKeys = new Set(pending.map((p) => p.key));
  for (const item of [...items].reverse()) {
    // oldest first, so shots are numbered in the order they were made
    if (onBoard.has(item.id)) continue;
    const n = shotNumber(item.settings);
    if (n) {
      // a numbered shot is always in its own row, wherever it was dragged
      const row = shotRow(n);
      if (!holding.get(item.id)?.has(row)) {
        takeOut(item.id);
        add(row, item.id);
      }
      continue;
    }
    if (rowOf(item.id)) continue;
    const held = item.job_id && rowOf('job:' + item.job_id); // finished work takes the place its job was holding
    if (held) {
      held.keys.splice(held.keys.indexOf('job:' + item.job_id), 0, item.id);
      hold(item.id, held);
    } else add(rowOf(parentOf(item.settings) ?? '') || newRow(), item.id);
  }
  for (const job of [...jobs].reverse()) {
    const key = 'job:' + job.id;
    if (pendingKeys.has(key)) {
      takeOut(key);
      continue;
    }
    if (rowOf(key) || made.has(job.id)) continue;
    const n = shotNumber(job.settings);
    add(n ? shotRow(n) : rowOf(parentOf(job.settings) ?? '') || newRow(), key);
  }
  for (const row of layout.rows)
    row.keys = row.keys.filter((key) =>
      typeof key === 'number' ? known.has(key) && !onBoard.has(key) : live.has(key),
    );
  layout.rows = layout.rows.filter((row) => row.keys.length);
  // Numbered shots first, in the order of their numbers; the other rows after them, as they were.
  layout.rows = [
    ...layout.rows.filter((row) => row.shot).sort((a, b) => (a.shot ?? 0) - (b.shot ?? 0)),
    ...layout.rows.filter((row) => !row.shot),
  ];
  const stacksShown = new Set(layout.rows.map((row) => `shot:${row.shot}`));
  for (const key of Object.keys(layout.picks))
    if (!stacksShown.has(key) && !key.startsWith('board:')) delete layout.picks[key];

  // the approved take of a stack (Task 57): on top when a new take arrives, and it says how many came after it
  const approvedAt = (key: Key) => {
    const found = typeof key === 'number' ? named.get(key) : undefined;
    return found?.approval === 'approved' ? Number(found.approval_at) || 0 : -1;
  };
  const approvedKey = (key: Key) => approvedAt(key) >= 0;
  /** What an approved take's spot says (Task 57): the winner how many takes came after it (`newest`: the stack's
   *  members, the newest first), and every approved take when more than one of its stack is. */
  const approvedFacts = (key: Key, newest: Key[]): Partial<Spot> => {
    if (!approvedKey(key)) return {};
    const count = newest.filter(approvedKey).length;
    const winner = winnerOf(newest, approvedAt) === key;
    return {
      ...(winner && newest.indexOf(key) > 0 ? { newer: newest.indexOf(key) } : {}),
      ...(count > 1 ? { approvedTakes: count } : {}),
    };
  };
  const heights = new Map(items.map((i) => [i.id as Key, heightOf(i)]));
  const jobOf = new Map(all.map((j) => ['job:' + j.id, j]));
  const settingsOf = (key: Key) => (typeof key === 'number' ? named.get(key)?.settings : jobOf.get(key)?.settings);
  const madeAt = (key: Key) =>
    (typeof key === 'number' ? named.get(key)?.created : jobOf.get(String(key))?.created) || 0;
  const sizeOf = (key: Key) => heights.get(key) || heightOf();
  const spots = new Map<Key, Spot>();
  const bands: Band[] = [];

  // Spots for a stack whose top is at (x, y): earlier takes behind it, each a little up and to the right.
  const stackSpots = (stack: Stack, order: Key[], x: number, y: number, extra: Partial<Spot> = {}) => {
    const place = new Map<Key, number>(); // a member's place in the stack (the first, as indexOf finds)
    stack.members.forEach((key, i) => place.has(key) || place.set(key, i));
    order.forEach((key, depth) => {
      const takeNo = stack.members.length - (place.get(key) ?? -1); // the oldest is take 1
      const shown = Math.min(depth, STACK_SHOWN);
      spots.set(key, {
        x: x + shown * STACK_STEP,
        y: y - shown * STACK_STEP,
        h: sizeOf(key),
        depth,
        stack,
        takeNo,
        label: stack.shot ? `Take ${takeNo} of ${stack.members.length}` : '',
        ...approvedFacts(key, stack.members),
        ...extra,
      });
    });
  };

  const nameOf = rowNamer(layout.rows);
  let y = 0;
  for (const row of layout.rows) {
    const sizes = row.keys.map(sizeOf);
    const shot = nameOf(row);
    // A numbered row's takes of its shot sit side by side at the left, the newest first (so work in progress is never
    // hidden behind older takes); the rest of the row (work made from them: a trim, an upscale) follows them.
    const newest = row.shot
      ? row.keys.filter((key) => shotNumber(settingsOf(key)) === row.shot).sort((a, b) => madeAt(b) - madeAt(a))
      : [];
    // the approved take first, then the others newest first (Task 57)
    const top = winnerOf(newest, approvedAt);
    const members = top === undefined ? newest : [top, ...newest.filter((key) => key !== top)];
    const taken = new Set(members);
    const rest = row.keys.filter((key) => !taken.has(key));
    if (members.length) {
      const stack = { key: `shot:${row.shot}`, members: newest, shot: row.shot };
      members.forEach((key, i) => {
        const takeNo = newest.length - newest.indexOf(key); // the oldest is take 1
        spots.set(key, {
          x: i * (FRAME + GAP),
          y,
          h: sizeOf(key),
          depth: 0,
          stack,
          takeNo,
          spread: true,
          label: `Take ${takeNo} of ${members.length}`,
          shot,
          ...approvedFacts(key, newest),
        });
      });
    }
    rest.forEach((key, i) => spots.set(key, { x: (i + members.length) * (FRAME + GAP), y, h: sizeOf(key), shot }));
    bands.push({ row, y, h: Math.max(...sizes) });
    y += Math.max(...sizes) + SLATE + BAR_ROOM + GAP; // the selection's bar has its room under every row
  }

  const cards = placeBoards({
    layout,
    items,
    entries,
    placed,
    onBoard,
    bands,
    heights,
    spots,
    stackSpots,
    pending,
    approvedAt,
    approvedFacts,
  });
  placeFree({ spots, free, items, jobs: all });
  return { layout, spots, bands, cards, onBoard, jobs };
}

type BoardInput = {
  layout: Layout;
  items: Item[];
  entries: KitEntry[];
  placed: Placed;
  onBoard: Map<number, OnBoard>;
  bands: Band[];
  heights: Map<Key, number>;
  spots: Map<Key, Spot>;
  stackSpots: (stack: Stack, order: Key[], x: number, y: number, extra?: Partial<Spot>) => void;
  pending: Pending[]; // jobs making something for a board, drawn there
  approvedAt: (key: Key) => number; // when a take was approved, -1 when it isn't (Task 57)
  approvedFacts: (key: Key, newest: Key[]) => Partial<Spot>;
};

type Entry = { key: Key; name: string; h: number; lift?: number; stack?: Stack; order?: Key[]; entry?: KitEntry };

/** The takes on Outputs the newest final video is made of. A final cut names its clips (often trimmed copies), and
 *  each is followed back through what it was made from to the take on Outputs. */
export function inFinal(items: Item[], outputs: Item[]) {
  const on = new Set(outputs.map((i) => i.id));
  const byId = new Map(items.map((i) => [i.id, i]));
  const final = items.filter(isFinalCut).sort((a, b) => b.created - a.created)[0];
  const found = new Set<number>();
  for (const clip of final ? clipsOf(final.settings) : []) {
    let id: Key | null = clip;
    for (let hops = 0; typeof id === 'number' && hops < 8; hops++) {
      if (on.has(id)) {
        found.add(id);
        break;
      }
      id = parentOf(byId.get(id)?.settings);
      if (typeof id === 'string' && /^\d+$/.test(id)) id = Number(id);
    }
  }
  return found;
}

/** The Outputs board in shots, as drawn on paper: one row a shot, in the order of the shots' numbers, and every take
 *  and correction of a shot on its row, the oldest at the left and each new one added at the right. Nothing is stacked
 *  behind anything. A result with no shot number is a shot of its own (or of the stack its job put it on). */
export function outputShots(
  list: Item[],
  onBoard: Map<number, OnBoard>,
  heights: Map<Key, number>,
  making: Pending[] = [],
) {
  const rows = new Map<string, { n: number | null; first: number; items: Item[]; making: Pending[] }>();
  const rowFor = (key: string, n: number | null, created: number) => {
    const row = rows.get(key) ?? { n, first: created, items: [], making: [] };
    rows.set(key, row);
    row.first = Math.min(row.first, created);
    return row;
  };
  for (const item of list) {
    const n = shotNumber(item.settings);
    rowFor(n ? 'shot:' + n : onBoard.get(item.id)?.stack?.key || 'item:' + item.id, n, item.created).items.push(item);
  }
  // A shot being made is drawn where it will land: at the right end of its shot's row, or as a new shot at the end.
  for (const job of making) rowFor(job.n ? 'shot:' + job.n : job.key, job.n, job.created).making.push(job);
  const ordered = [...rows.entries()].sort(
    ([, a], [, b]) => (a.n ?? Infinity) - (b.n ?? Infinity) || a.first - b.first,
  );
  let next = Math.max(0, ...ordered.map(([, r]) => r.n ?? 0));
  return ordered.map(([key, row]) => {
    const oldest = [...row.items].sort((a, b) => a.created - b.created || a.id - b.id);
    // members newest first, as every stack's are; takes count from the oldest
    const stack: Stack = {
      key: 'outputs:' + key,
      members: oldest.map((i) => i.id).reverse(),
      shot: row.n ?? undefined,
    };
    return {
      label: `Shot ${row.n ?? ++next}`,
      list: [
        ...oldest.map((i): Entry => ({
          key: i.id,
          name: onBoard.get(i.id)?.name ?? i.name,
          h: heights.get(i.id) || heightOf(i),
          stack: oldest.length > 1 ? stack : undefined,
        })),
        ...[...row.making]
          .sort((a, b) => a.created - b.created)
          .map((job): Entry => ({ key: job.key, name: job.name, h: heightOf() })),
      ],
    };
  });
}

// The boards, side by side left of the names of the shots, their tops level with the first shot. Each holds its
// entries two to a row: the name of the entry above its frame.
function placeBoards({
  layout,
  items,
  entries,
  placed,
  onBoard,
  bands,
  heights,
  spots,
  stackSpots,
  pending,
  approvedAt,
  approvedFacts,
}: BoardInput) {
  const boards: [string, string][] = [
    ...BOARDS,
    ...placed.boards
      .filter((b) => boardOf(b.name).startsWith('named:'))
      .map((b): [string, string] => ['named:' + b.name, b.name]),
  ];
  const groups = new Map<string, Entry[]>(boards.map(([id]) => [id, []]));
  const outputs: Item[] = [];
  // each stack's order worked out once, not again for each of its takes
  const orders = new Map<Stack, Key[]>();
  const orderOf = (stack: Stack) => {
    let order = orders.get(stack);
    if (!order) orders.set(stack, (order = stacked(layout, stack.key, stack.members, approvedAt)));
    return order;
  };
  for (const item of items) {
    const where = onBoard.get(item.id);
    if (!where) continue;
    if (where.board === 'outputs') {
      // laid out in shots below (outputShots): every take its own frame
      outputs.push(item);
      groups.get('outputs')!.push({ key: item.id, name: where.name, h: 0 });
      continue;
    }
    // A stack is one card: its top take, with the others behind it.
    const order = where.stack && where.stack.members.length > 1 ? orderOf(where.stack) : null;
    if (order && order[0] !== item.id) continue;
    // The takes behind peek out above it: the card is that much taller, so they stay clear of the entry's name.
    const lift = order ? Math.min(order.length - 1, STACK_SHOWN) * STACK_STEP : 0;
    (groups.get(where.board) || groups.get('other')!).push({
      key: item.id,
      name: where.name,
      h: (heights.get(item.id) || heightOf()) + lift,
      lift,
      stack: order ? where.stack : undefined,
      order: order ?? undefined,
    });
  }
  for (const e of entries) {
    if (e.item && onBoard.has(e.item)) continue; // shown by its library item
    const board = e.tag && e.tag in BOARD_LABEL ? e.tag : 'other';
    groups
      .get(board)!
      .push({ key: 'kit:' + e.id, name: e.name, h: e.kind === 'image' ? Math.round(FRAME * 0.75) : 96, entry: e });
  }
  // what is being made for a board, after what it holds (on Outputs: in its shot's row, see outputShots)
  for (const job of pending)
    (groups.get(job.board) || groups.get('other')!).push({
      key: job.key,
      name: job.name,
      h: job.board === 'outputs' ? 0 : heightOf(),
    });
  const used = boards.filter(([id]) => groups.get(id)!.length);
  const shots = outputShots(
    outputs,
    onBoard,
    heights,
    pending.filter((job) => job.board === 'outputs'),
  );
  const final = inFinal(items, outputs);
  // every row on a board, the last too, keeps the selection's bar's room under its line of facts, inside the card
  const rowHeight = (list: Entry[]) => ENTRY_NAME + Math.max(...list.map((e) => e.h)) + SLATE + BAR_ROOM + GAP / 2;
  const shotHeight = (row: { list: Entry[] }) => rowHeight(row.list);
  const sizes = used.map(([id, label]) => {
    const list = groups.get(id)!;
    if (id === 'outputs') {
      const cols = Math.max(1, ...shots.map((row) => row.list.length));
      const w = BOARD_PAD * 2 + SHOT_COLUMN + cols * FRAME + ((cols - 1) * GAP) / 2;
      const h = BOARD_HEAD + BOARD_PAD + shots.reduce((sum, row) => sum + shotHeight(row), 0);
      return { id, label, list, rows: [] as Entry[][], w, h };
    }
    const cols = list.length > 1 ? 2 : 1;
    const rows: Entry[][] = [];
    for (let i = 0; i < list.length; i += cols) rows.push(list.slice(i, i + cols));
    const w = BOARD_PAD * 2 + cols * FRAME + ((cols - 1) * GAP) / 2;
    const h = BOARD_HEAD + BOARD_PAD + rows.reduce((sum, row) => sum + rowHeight(row), 0);
    return { id, label, list, rows, w, h };
  });
  const total = sizes.reduce((sum, s) => sum + s.w + GAP, 0);
  let x = -LABEL - GAP - total;
  const top = bands.length ? bands[0].y - GAP / 3 : 0;
  const cards: BoardCard[] = [];
  for (const s of sizes) {
    const count = s.list.filter((e) => !String(e.key).startsWith('job:')).length; // what it holds, not what is coming
    const card: BoardCard = { id: s.id, label: s.label, count, x, y: top, w: s.w, h: s.h, names: [] };
    let y = top + BOARD_HEAD;
    if (s.id === 'outputs') {
      card.shots = [];
      card.lines = [];
      shots.forEach((row, r) => {
        const h = shotHeight(row);
        if (r) card.lines!.push({ x: x + BOARD_PAD, y: y - GAP / 4, w: s.w - BOARD_PAD * 2 });
        // the shot's name beside its frames and their line of facts (not the bar's room under them)
        card.shots!.push({
          text: row.label,
          x: x + BOARD_PAD,
          y: y + ENTRY_NAME,
          h: h - ENTRY_NAME - BAR_ROOM - GAP / 2,
        });
        row.list.forEach((e, i) => {
          const ex = x + BOARD_PAD + SHOT_COLUMN + i * (FRAME + GAP / 2);
          // no clip names on Outputs: only a take in the final video says so, with its shot
          if (final.has(e.key as number)) card.names.push({ text: `${row.label} · Final`, x: ex, y, final: true });
          const n = row.list.length;
          spots.set(
            e.key,
            e.stack
              ? {
                  x: ex,
                  y: y + ENTRY_NAME,
                  h: e.h,
                  board: true,
                  output: true,
                  stack: e.stack,
                  depth: 0,
                  spread: true,
                  takeNo: i + 1,
                  label: `Take ${i + 1} of ${n}`,
                  home: s.id,
                  shot: row.label,
                  ...approvedFacts(e.key, [...row.list.map((x) => x.key)].reverse()),
                }
              : { x: ex, y: y + ENTRY_NAME, h: e.h, board: true, output: true, home: s.id, shot: row.label },
          );
        });
        y += h;
      });
      cards.push(card);
      x += s.w + GAP;
      continue;
    }
    for (const row of s.rows) {
      row.forEach((e, i) => {
        const ex = x + BOARD_PAD + i * (FRAME + GAP / 2);
        card.names.push({ text: e.name, x: ex, y });
        if (e.order && e.stack)
          stackSpots(e.stack, e.order, ex, y + ENTRY_NAME + (e.lift ?? 0), { board: true, home: s.id });
        else spots.set(e.key, { x: ex, y: y + ENTRY_NAME, h: e.h, board: true, entry: e.entry, home: s.id });
      });
      y += rowHeight(row);
    }
    cards.push(card);
    x += s.w + GAP;
  }
  return cards;
}

/** Where a dragged frame would start a new shot: in the gap above the first shot, between two shots, or under the last
 *  one, near the line there. The index the new shot takes (bands.length: after the last), or -1 when the pointer is
 *  not on such a line (over a shot it joins that one; further below the last, it is dropped freely). */
export function gapAt(bands: Band[], y: number) {
  if (!bands.length) return -1;
  if (y > bands[0].y - GAP && y < bands[0].y + 12) return 0;
  for (let i = 1; i < bands.length; i++) {
    if (y > bands[i - 1].y + bands[i - 1].h + SLATE - 12 && y < bands[i].y + 12) return i;
  }
  const last = bands[bands.length - 1];
  const bottom = last.y + last.h + SLATE;
  if (y > bottom - 12 && y < bottom + BAR_ROOM + GAP) return bands.length;
  return -1;
}

/** The line between two shots: in the middle of the space below the bar's room under the upper one. */
export const lineBetween = (upper: Band, lower: Band) => (upper.y + upper.h + SLATE + BAR_ROOM + lower.y) / 2;

export const gapLine = (bands: Band[], i: number) =>
  i === 0
    ? bands[0].y - GAP / 2
    : i >= bands.length
      ? bands[i - 1].y + bands[i - 1].h + SLATE + BAR_ROOM + GAP / 2
      : lineBetween(bands[i - 1], bands[i]);

/** Frames dropped at canvas x into the shot of `band` (or into the gap `gap`, a new shot there, bands.length: after the
 *  last; with neither, below the last row, a new shot at the end): the layout with them moved, at that place in the
 *  row. */
export function dropInto(
  saved: Layout,
  bands: Band[],
  ids: number[],
  drop: { x: number; middle: number },
  gap: number,
) {
  const layout = copy(saved);
  const band = bands.find((b) => drop.middle < b.y + b.h + SLATE + GAP / 2);
  const at = Math.max(0, Math.round(drop.x / (FRAME + GAP)));
  for (const row of layout.rows) row.keys = row.keys.filter((key) => !ids.includes(key as number));
  // Dropped on the line between two shots (or above the first): a new shot there, between them.
  const fresh: Row | null = gap >= 0 ? { id: ++layout.count, name: '', keys: [] } : null;
  const rowById = (id: number) => layout.rows.find((r) => r.id === id);
  if (fresh && gap < bands.length) layout.rows.splice(layout.rows.indexOf(rowById(bands[gap].row.id)!), 0, fresh);
  else if (fresh) layout.rows.push(fresh);
  let row = fresh || (band ? rowById(band.row.id) : undefined);
  if (!row) row = layout.rows[layout.rows.push({ id: ++layout.count, name: '', keys: [] }) - 1];
  row.keys.splice(Math.min(fresh ? 0 : at, row.keys.length), 0, ...ids);
  return layout;
}

/** The arrow keys move the selected frames: left and right along their shot, up and down into the shot above or
 *  below (past the last, a new shot). Numbered takes stay in their stack. */
export function nudge(saved: Layout, ids: number[], key: 'ArrowLeft' | 'ArrowRight' | 'ArrowUp' | 'ArrowDown') {
  const layout = copy(saved);
  const rowIndex = (id: number) => layout.rows.findIndex((r) => r.keys.includes(id));
  const moving = ids.filter((id) => rowIndex(id) >= 0 && !layout.rows[rowIndex(id)].shot);
  if (!moving.length) return null;
  if (key === 'ArrowLeft' || key === 'ArrowRight') {
    const by = key === 'ArrowLeft' ? -1 : 1;
    for (const id of by < 0 ? moving : [...moving].reverse()) {
      const row = layout.rows[rowIndex(id)];
      const at = row.keys.indexOf(id);
      const to = at + by;
      if (to < 0 || to >= row.keys.length || moving.includes(row.keys[to] as number)) continue;
      row.keys.splice(at, 1);
      row.keys.splice(to, 0, id);
    }
    return layout;
  }
  const by = key === 'ArrowUp' ? -1 : 1;
  const from = rowIndex(moving[0]);
  let to = from + by;
  while (to >= 0 && to < layout.rows.length && layout.rows[to].shot) to += by; // a numbered shot holds its own takes
  if (to < 0) return null;
  for (const row of layout.rows) row.keys = row.keys.filter((k) => !moving.includes(k as number));
  if (to >= layout.rows.length) layout.rows.push({ id: ++layout.count, name: '', keys: [...moving] });
  else layout.rows[to].keys.push(...moving);
  layout.rows = layout.rows.filter((r) => r.keys.length);
  return layout;
}
