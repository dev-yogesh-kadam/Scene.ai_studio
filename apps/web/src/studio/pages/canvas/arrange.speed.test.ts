// arrange() on large canvases (Task 45): 100, 500 and 2,000 frames (and 5,000 for scripts/speed.py) whose layout
// already holds them all (an unchanged layout: what arrange() does on every redraw). It checks that every frame gets a
// place and the layout comes back unchanged. scripts/speed.py runs it with SCENE_SPEED=1 and reads the line
// "SCENE_SPEED {...}" it prints (the median and the slowest of RUNS calls per size). The times are printed, never
// asserted: a test machine's speed is not the studio's.
import { describe, expect, it } from 'vitest';
import type { Item } from '../../../common/media/item';
import { arrange } from './arrange';
import type { Layout } from './geometry';

const OUT = import.meta.env.SCENE_SPEED === '1'; // vitest puts the process's environment here
const SIZES = OUT ? [100, 500, 2000, 5000] : [100, 500, 2000];
const RUNS = OUT ? 20 : 5;

function canvas(frames: number) {
  const items: Item[] = [];
  const rows: Layout['rows'] = [];
  for (let id = 1; id <= frames; id++) {
    items.push({
      id,
      name: `Item ${id}`,
      kind: id % 5 ? 'image' : 'video',
      workflow: 'image/flux',
      filename: `${id}.png`,
      created: id,
      context: { width: 1600, height: 900 },
      // every fourth frame made from the one before (it joins that row), every tenth a numbered shot's take
      settings: id % 4 === 0 ? { parent: id - 1 } : id % 10 === 0 ? { shot_number: id / 10 } : {},
    } as Item);
  }
  const base = { items, jobs: [], entries: [], placed: { boards: [] }, project: 1, now: 100000 };
  const first = arrange({ ...base, layout: { rows, count: 0, picks: {} } });
  return { base, layout: first.layout };
}

describe('arrange() on large canvases', () => {
  it('places every frame of an unchanged layout and leaves the layout as it was', () => {
    const times: Record<string, { median_ms: number; slowest_ms: number }> = {};
    for (const frames of SIZES) {
      const { base, layout } = canvas(frames);
      const took: number[] = [];
      let last = arrange({ ...base, layout });
      for (let n = 0; n < RUNS; n++) {
        const from = performance.now();
        last = arrange({ ...base, layout });
        took.push(performance.now() - from);
      }
      expect(last.spots.size).toBe(frames);
      expect(JSON.stringify(last.layout)).toBe(JSON.stringify(layout));
      took.sort((a, b) => a - b);
      times[String(frames)] = {
        median_ms: Math.round(took[Math.floor(RUNS / 2)] * 100) / 100,
        slowest_ms: Math.round(took[RUNS - 1] * 100) / 100,
      };
    }
    console.log('SCENE_SPEED ' + JSON.stringify(times));
  }, 120_000);
});
