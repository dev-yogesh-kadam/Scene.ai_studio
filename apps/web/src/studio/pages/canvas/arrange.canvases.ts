// Canvases for arrange()'s tests (Task 46): random ones with something of every kind on them (rows, numbered shots and
// their takes, boards and their stacks, picks, free frames, NeuralCore files, final cuts, waiting, running and just
// finished jobs, and saved layouts with keys that are gone, twice in a row or in two rows), and big ones for the time
// checks. A seed gives the same canvas every time.

import type { Item } from '../../../common/media/item';
import type { CanvasJob } from './arrange';
import type { KitEntry, Layout, Placed, Row } from './geometry';
import type { Free } from './marks';

export type Canvas = {
  layout: Layout;
  items: Item[];
  jobs: CanvasJob[];
  entries: KitEntry[];
  placed: Placed;
  project: number;
  now: number;
  free?: Record<string, Free>;
};

/** A small seeded random number maker (mulberry32): the same seed, the same numbers. */
export function seeded(seed: number) {
  let a = seed >>> 0;
  const next = () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
  const int = (lo: number, hi: number) => lo + Math.floor(next() * (hi - lo + 1));
  const chance = (p: number) => next() < p;
  const pick = <T>(list: readonly T[]): T => list[Math.floor(next() * list.length)];
  return { next, int, chance, pick };
}

const NOW = 100_000;
const WORKFLOWS = [
  'image/flux',
  'image/flux',
  'video/wan',
  'video/wan',
  'edit/trim',
  'edit/upscale',
  'edit/assemble',
  'edit/film',
  'edit/ffmpeg',
  'audio/voice',
];
const BOARD_NAMES = [
  'Outputs',
  'outputs',
  ' Outputs ',
  'Characters',
  'Locations',
  'Final video',
  'final video',
  'Props',
  'Mood',
  'Extras',
  '',
];
const TAGS = ['character', 'background', 'prop', 'outfit', 'style', 'voice', 'script', 'other', 'weird', undefined];

/** A random canvas: `size` sets about how many items it has. */
export function randomCanvas(seed: number, size = 24): Canvas {
  const r = seeded(seed);
  const project = r.chance(0.1) ? 0 : 1;
  const count = r.int(0, size);
  const ids = new Set<number>();
  while (ids.size < count) ids.add(r.int(1, size * 6 + 5));
  const idList = [...ids];
  const jobIds = Array.from({ length: r.int(0, 10) }, (_, i) => 'j' + (i + 1));
  const anyJob = () => r.pick([...jobIds, 'j99']);
  const anyId = () => (idList.length && r.chance(0.85) ? r.pick(idList) : r.int(1, 999));

  const settings = (kind: 'item' | 'job'): Record<string, unknown> | undefined => {
    if (r.chance(0.15)) return undefined;
    const s: Record<string, unknown> = {};
    if (r.chance(0.4)) s.shot_number = r.pick([1, 2, 3, 4, 5, 2, 3, 0, 2.5, '3', -1]);
    if (r.chance(0.3)) s.parent = r.pick([anyId(), String(anyId()), 'job:' + anyJob(), 'kit:1']);
    if (r.chance(0.35)) s.board = r.pick(BOARD_NAMES);
    if (r.chance(0.15))
      s.clips = Array.from({ length: r.int(0, 4) }, () => (r.chance(0.5) ? anyId() : { id: anyId() }));
    if (r.chance(0.08)) s.inputs = Array.from({ length: r.int(1, 3) }, () => ({ name: 'clip', item: anyId() }));
    if (kind === 'item' && r.chance(0.5)) s.prompt = 'a prompt ' + r.int(1, 99);
    return s;
  };

  // the library lists the newest first; sometimes not quite in order
  const sorted = [...idList].sort((a, b) => b - a);
  if (r.chance(0.15)) sorted.reverse();
  const items: Item[] = sorted.map((id) => {
    const workflow = r.pick(WORKFLOWS);
    const item: Item = {
      id,
      name: `Item ${id}`,
      kind: r.pick(['image', 'video', 'video', 'audio']),
      workflow,
      filename: `${id}.png`,
      created: r.chance(0.2) ? NOW - r.int(0, 900) : id * 10 + r.int(0, 30),
    };
    if (r.chance(0.8))
      item.context = r.chance(0.8) ? { width: r.pick([1600, 900, 1024]), height: r.pick([900, 1600, 1024]) } : {};
    const s = settings('item');
    if (s) item.settings = s;
    if (r.chance(0.35)) item.job_id = anyJob();
    else if (r.chance(0.1)) item.job_id = null;
    return item;
  });

  const jobs: CanvasJob[] = jobIds.map((id, i) => {
    const status = r.pick(['queued', 'running', 'running', 'done', 'done', 'failed']);
    const job = {
      id,
      name: id,
      workflow: r.chance(0.08) ? 'edit/premiere' : r.pick(WORKFLOWS),
      kind: 'image',
      status,
      created: NOW - r.int(0, 2000) + i,
      started: null,
      finished: status === 'done' || status === 'failed' ? (r.chance(0.8) ? NOW - r.int(0, 300) : null) : null,
      est_seconds: null,
      eta_seconds: r.int(0, 90),
      step: r.int(0, 30),
      steps: 30,
      node: '',
      clip: 1,
      clips: 1,
      position: status === 'queued' ? r.int(1, 5) : null,
      cost: 0,
      project_id: r.pick([1, 1, 1, 2, null]),
      prompt: 'p',
      workflow_title: 'w',
      items: [],
    } as CanvasJob;
    const s = settings('job');
    if (s) job.settings = s;
    return job;
  });

  const entries: KitEntry[] = Array.from({ length: r.int(0, 6) }, (_, i) => {
    const e: KitEntry = {
      id: i + 1,
      name: `Entry ${i + 1}`,
      kind: r.pick(['image', 'text']),
      tag: r.pick(TAGS),
      url: `/e${i}.png`,
    };
    if (r.chance(0.6)) e.item = anyId();
    return e;
  });

  const placed: Placed = {
    boards: Array.from({ length: r.int(0, 4) }, () => ({
      name: r.pick(BOARD_NAMES.filter(Boolean)),
      ...(r.chance(0.9)
        ? {
            stacks: Array.from({ length: r.int(0, 3) }, (_, g) => ({
              group: 'g' + g,
              ...(r.chance(0.9) ? { items: Array.from({ length: r.int(0, 4) }, anyId) } : {}),
            })),
          }
        : {}),
    })),
  };

  // a saved layout: often the one arrange() would keep, with a few things changed by hand and by time
  const anyKey = () =>
    r.chance(0.75) ? anyId() : r.chance(0.7) ? 'job:' + anyJob() : r.pick(['kit:1', 'job:', String(anyId())]);
  let rowCount = r.int(0, 8);
  const rows: Row[] = Array.from({ length: rowCount }, (_, i) => {
    const row: Row = {
      id: i + 1,
      name: r.chance(0.2) ? 'Named ' + i : '',
      keys: Array.from({ length: r.int(0, 5) }, anyKey),
    };
    if (r.chance(0.3)) row.shot = r.pick([1, 2, 3, 4, 5, 3]);
    return row;
  });
  rowCount += r.int(0, 3);
  const picks: Layout['picks'] = {};
  for (let i = r.int(0, 4); i > 0; i--) {
    const key = r.pick([
      'shot:1',
      'shot:2',
      'shot:3',
      'shot:9',
      'shot:undefined',
      'board:Characters:g0',
      'board:Outputs:g1',
      'outputs:shot:1',
    ]);
    picks[key] = { key: anyKey(), count: r.int(1, 4) };
  }
  const layout: Layout = { rows, count: rowCount, picks };

  let free: Record<string, Free> | undefined;
  if (r.chance(0.6)) {
    free = {};
    for (let i = r.int(0, 6); i > 0; i--) {
      const key = r.pick([
        String(anyId()),
        String(anyId()),
        'job:' + anyJob(),
        'kit:' + r.int(1, 6),
        'stack:shot:' + r.int(1, 5),
        'stack:board:Characters:g0',
        'stack:board:Outputs:g' + r.int(0, 2),
      ]);
      free[key] = {
        x: r.int(-3000, 3000),
        y: r.int(-3000, 3000),
        z: r.int(0, 9),
        at: r.int(0, 100),
        ...(r.chance(0.5) ? { after: anyId() } : {}),
      };
    }
  }

  return { layout, items, jobs, entries, placed, project, now: NOW, ...(free ? { free } : {}) };
}

const big = (id: number, settings?: Item['settings']): Item => ({
  id,
  name: `Item ${id}`,
  kind: 'video',
  workflow: 'video/wan',
  filename: `${id}.mp4`,
  created: id,
  context: { width: 1600, height: 900 },
  ...(settings ? { settings } : {}),
});
const none: Layout = { rows: [], count: 0, picks: {} };
const plain = {
  jobs: [] as CanvasJob[],
  entries: [] as KitEntry[],
  placed: { boards: [] } as Placed,
  project: 1,
  now: NOW,
};

/** n frames, each its own shot (the library's order: newest first). */
export const separateFrames = (n: number): Canvas => ({
  ...plain,
  layout: none,
  items: Array.from({ length: n }, (_, i) => big(n - i)),
});

/** n frames as numbered shots of `takes` takes each. */
export const numberedShots = (n: number, takes = 4): Canvas => ({
  ...plain,
  layout: none,
  items: Array.from({ length: n }, (_, i) => big(n - i, { shot_number: Math.floor((n - i - 1) / takes) + 1 })),
});

/** n frames as takes on Outputs (`takes` to a shot), placed there by their jobs. */
export const outputTakes = (n: number, takes = 4): Canvas => {
  const items = Array.from({ length: n }, (_, i) =>
    big(n - i, { shot_number: Math.floor((n - i - 1) / takes) + 1, board: 'Outputs' }),
  );
  const stacks: { group: string; items: number[] }[] = [];
  for (const item of [...items].reverse()) {
    const group = 's' + String(item.settings!.shot_number);
    const found = stacks.find((s) => s.group === group);
    if (found) found.items.unshift(item.id);
    else stacks.push({ group, items: [item.id] });
  }
  return { ...plain, layout: none, items, placed: { boards: [{ name: 'Outputs', stacks }] } };
};
