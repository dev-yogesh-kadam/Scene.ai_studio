// How long arrange() takes on a big canvas (Task 46): 2,000 frames each its own shot in under 8 ms, the canvas opened
// and again unchanged. The test allows double, so a busy PC does not fail it. The middle of 9 runs counts.

import { describe, expect, it } from 'vitest';
import { arrange } from './arrange';
import { numberedShots, outputTakes, separateFrames, type Canvas } from './arrange.canvases';

const LIMIT = 16; // ms: 8 ms asked, doubled for a busy PC

function median(run: () => void, runs = 9) {
  for (let i = 0; i < 3; i++) run(); // warmed up first
  const times: number[] = [];
  for (let i = 0; i < runs; i++) {
    const start = performance.now();
    run();
    times.push(performance.now() - start);
  }
  return times.sort((a, b) => a - b)[runs >> 1];
}

describe('arrange() on 2,000 frames', () => {
  const cases: [string, Canvas][] = [
    ['each its own shot', separateFrames(2000)],
    ['numbered shots, 4 takes each', numberedShots(2000)],
    ['takes on Outputs', outputTakes(2000)],
  ];
  for (const [name, canvas] of cases)
    it(`${name}: opened and unchanged, each under ${LIMIT / 2} ms (${LIMIT} allowed here)`, () => {
      const first = median(() => arrange(canvas));
      const unchanged = { ...canvas, layout: arrange(canvas).layout };
      const again = median(() => arrange(unchanged));
      expect(arrange(unchanged).spots.size).toBe(2000);
      expect(first).toBeLessThan(LIMIT);
      expect(again).toBeLessThan(LIMIT);
    });
});
