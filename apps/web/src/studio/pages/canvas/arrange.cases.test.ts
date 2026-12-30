// Task 46A: canvases with something of every kind on them (boards and their stacks, picks, free frames, NeuralCore
// files, final cuts, waiting, running and just finished jobs), with what arrange() gave for them before Task 46 made it
// faster (arrange.cases.json: random canvases from arrange.canvases.ts and the old arrange()'s result, written once,
// never again). The faster arrange() gives the same, to the last value; with only what places a job too.
// The old arrange() was also compared with the new one on 3,000 random canvases while Task 46A was built: none
// differed, so no canvas found a difference to keep here; these are a spread of the kinds it covered.

import { describe, expect, it } from 'vitest';
import { arrange, placingJobs, type Arranged } from './arrange';
import type { Canvas } from './arrange.canvases';
import cases from './arrange.cases.json';

/** Everything arrange() gives, in order (a Map's order is what the board draws in), as text would keep it. */
const result = (a: Arranged) =>
  JSON.parse(
    JSON.stringify({
      layout: a.layout,
      spots: [...a.spots.entries()],
      bands: a.bands,
      bandsAreRows: a.bands.map((b) => a.layout.rows.indexOf(b.row)),
      cards: a.cards,
      onBoard: [...a.onBoard.entries()],
      jobs: a.jobs,
    }),
  ) as { jobs: { id: string }[] };

describe('arrange() on canvases kept from before Task 46', () => {
  const list = cases as unknown as { seed: number; canvas: Canvas; want: ReturnType<typeof result> }[];
  it('has them', () => expect(list.length).toBeGreaterThanOrEqual(25));
  for (const { seed, canvas, want } of list)
    it(`canvas ${seed}`, () => {
      expect(result(arrange(structuredClone(canvas)))).toEqual(want);
      const slim = result(arrange({ ...structuredClone(canvas), jobs: placingJobs(canvas.jobs) }));
      expect({ ...slim, jobs: slim.jobs.map((j) => j.id) }).toEqual({ ...want, jobs: want.jobs.map((j) => j.id) });
    });
});
