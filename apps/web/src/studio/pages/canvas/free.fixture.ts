// A canvas with something of every kind on it (rows, a numbered shot's takes, Outputs, a stack on Characters, a
// NeuralCore file, work in progress): what free.test.ts arranges to check that a canvas with no marks opens exactly as
// it did before free frames existed (free.baseline.json is what arrange() gave then, before Task 12).

import type { Item } from '../../../common/media/item';
import type { CanvasJob } from './arrange';
import type { KitEntry, Layout } from './geometry';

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

export const fixture = {
  layout: {
    rows: [
      { id: 1, name: '', keys: [1, 2] },
      { id: 2, name: 'Named', keys: [3] },
    ],
    count: 2,
    picks: {},
  } as Layout,
  items: [
    item(31, { settings: { board: 'Outputs', shot_number: 2 }, created: 31 }),
    item(30, { settings: { board: 'Outputs', shot_number: 2 }, created: 30 }),
    item(21),
    item(20),
    item(12, { settings: { shot_number: 1 } }),
    item(11, { settings: { shot_number: 1 } }),
    item(4, { context: { width: 900, height: 1600 } }),
    item(3),
    item(2, { settings: { parent: 1 } }),
    item(1),
  ],
  jobs: [
    { id: 'j1', name: 'j1', workflow: 'image/flux', status: 'running', created: 40, project_id: 1 },
  ] as CanvasJob[],
  entries: [
    { id: 5, name: 'Ada', kind: 'image', tag: 'character', url: '/ada.png' },
    { id: 6, name: 'Hall', kind: 'image', tag: 'background', url: '/hall.png' },
  ] as KitEntry[],
  placed: {
    boards: [
      { name: 'Outputs', stacks: [{ group: 's2', items: [31, 30] }] },
      { name: 'Characters', stacks: [{ group: 'ada', items: [21, 20] }] },
    ],
  },
  project: 1,
  now: 100000,
};
