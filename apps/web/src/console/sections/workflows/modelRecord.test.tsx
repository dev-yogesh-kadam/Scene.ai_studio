// Task 54: the model record in the console: every number with the jobs it stands on, "Too few to say" under 20.

import { describe, expect, it } from 'vitest';
import { FEW, recordCells, said } from './modelRecord';

describe('the model record', () => {
  it('says each number with its jobs, or too few', () => {
    expect(said('80 s', 42)).toBe('80 s · 42 jobs');
    expect(said(null, 7)).toBe(`${FEW} (7)`);
  });

  it('fills the list columns, too few where a number stands on under 20 jobs', () => {
    const cells = recordCells({
      times: { jobs: 30, usual: 80, slow: 200, wait: 4 },
      outcome: { jobs: 30, done: 29, failed: 1, users: 0, own_jobs: 30, rate: 0.967 },
      again: { jobs: 12, again: 2, rate: null },
    });
    expect(cells[0]).toBe('80 s');
    expect(cells[1]).toBe('97 %');
    expect(typeof cells[2]).not.toBe('string'); // a muted "Too few to say"
    expect(recordCells({ again: { jobs: 40, again: 5, rate: 0.125 } })[2]).toBe('1 in 8');
  });
});
