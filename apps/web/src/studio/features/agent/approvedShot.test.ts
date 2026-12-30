// Task 57B: a step that would make an approved shot again asks on the plan's card ("Shot 4 is approved. Make another
// take?"). Without the yes it is not priced (the server holds it, and it costs nothing); with the yes it is.
import { describe, expect, it } from 'vitest';
import { held, recount } from './shots';
import type { Run, Step } from './types';

const plan = (steps: Partial<Step>[]): Run => ({ steps, total: 0, state: 'proposed', ui: {} }) as unknown as Run;
const ask = { item: 7, ask: 'Shot 4 is approved. Make another take?' };

describe('a step on an approved shot', () => {
  it('is held and not priced until the yes on the card', () => {
    const run = plan([{ name: 'Shot 4', credits: 30, approved_shot: ask }, { name: 'Shot 5', credits: 20 }]);
    recount(run);
    expect(held(run.steps[0])).toBe(true);
    expect(run.total).toBe(20);
    run.steps[0].remake_yes = 7;
    recount(run);
    expect(held(run.steps[0])).toBe(false);
    expect(run.total).toBe(50);
  });

  it('takes a yes only to the approved take it names', () => {
    const step = { name: 'Shot 4', credits: 30, approved_shot: ask, remake_yes: 8 } as Step;
    expect(held(step)).toBe(true);
  });
});
