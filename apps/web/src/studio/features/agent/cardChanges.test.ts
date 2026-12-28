// The settings changed on an approval card (cardChanges.ts): two quick changes both count, a refused one keeps the
// old values and says why, a late answer is dropped, approving waits for the price, and what was chosen by hand
// is told to the agent and put back on the new plan unless the note changes it.

import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { AgentChat } from './chat';
import type { Run, Step } from './types';

type Answer = { resolve: (s: Step) => void; reject: (e: Error) => void; step: Step; change: Record<string, unknown> };
const asked: Answer[] = [];
vi.mock('@scene/shared/api/agent', () => ({
  changeStep: (step: Step, change: Record<string, unknown>) =>
    new Promise<Step>((resolve, reject) => asked.push({ resolve, reject, step, change })),
}));

const { applyToAll, changeStep, keptOf, keptWords, reapply, settled } = await import('./cardChanges');

const chat = { changed: () => {}, save: () => Promise.resolve(true) } as unknown as AgentChat;
const flush = () => new Promise((r) => setTimeout(r, 0));

function step(extra: Partial<Step> = {}): Step {
  return {
    name: 'Street',
    kind: 'video',
    credits: 40,
    workflow_title: 'Seedance 2.5',
    settings: { workflow: 'video/@seedance_2_5' },
    current: { orientation: 'landscape', ratio: '16:9', resolution: 480, duration: 6, sound: 'off' },
    menu: {
      workflows: [
        { id: 'video/@seedance_2_5', title: 'Seedance 2.5', kind: 'video', credits: 40 },
        { id: 'video/@kling_4_0', title: 'Kling 4.0', kind: 'video', why: "Kling 4.0 can't take these 2 pictures." },
      ],
      shapes: true,
      ratios: ['16:9', '9:16', '1:1', '4:3'],
      resolutions: [480, 720],
      durations: [4, 5, 6, 7, 8],
      sound: {
        mode: 'switch',
        choices: [
          { id: 'on', label: 'With sound' },
          { id: 'off', label: 'Silent' },
        ],
      },
    },
    ...extra,
  };
}
const plan = (...steps: Step[]): Run =>
  ({ instruction: '', reply: '', steps, total: 0, state: 'proposed', at: 0, ui: {} }) as unknown as Run;
/** The server's answer: the step with these values now, at this price. */
const made = (from: Step, current: Record<string, unknown>, credits: number): Step => ({
  ...from,
  current: { ...from.current, ...current },
  credits,
});

beforeEach(() => {
  asked.length = 0;
});

describe('changes on a card', () => {
  it('two quick changes both count: the second is built from the answer to the first', async () => {
    const run = plan(step());
    const first = changeStep(chat, run, 0, { sound: 'on' }, { hand: true });
    const second = changeStep(chat, run, 0, { duration: 8 }, { hand: true });
    await flush();
    expect(asked).toHaveLength(1); // one at a time
    expect(run.steps[0].updating).toBe(true);
    asked[0].resolve(made(asked[0].step, { sound: 'on' }, 50));
    await first;
    await flush();
    expect(asked).toHaveLength(2);
    expect(asked[1].step.current?.sound).toBe('on'); // from the first answer, not the step before it
    expect(run.steps[0].updating).toBe(true); // the second is still on its way: Generate waits
    asked[1].resolve(made(asked[1].step, { duration: 8 }, 70));
    await second;
    expect(run.steps[0].current).toMatchObject({ sound: 'on', duration: 8 });
    expect(run.steps[0].updating).toBe(false);
    expect(run.total).toBe(70);
    expect(run.steps[0].hand).toEqual({ sound: 'on', duration: 8 });
  });

  it('a refused change keeps the old values and says why', async () => {
    const run = plan(step());
    const done = changeStep(chat, run, 0, { ratio: '4:3' });
    await flush();
    asked[0].reject(new Error('Seedance 2.5 has no 4:3.'));
    expect(await done).toBe(false);
    expect(run.steps[0].current?.ratio).toBe('16:9');
    expect(run.steps[0].cardError).toBe('Seedance 2.5 has no 4:3.');
    expect(run.steps[0].updating).toBe(false);
  });

  it('an answer that comes after the plan was approved or turned down is dropped', async () => {
    const run = plan(step());
    const done = changeStep(chat, run, 0, { duration: 4 });
    await flush();
    run.state = 'approved';
    asked[0].resolve(made(asked[0].step, { duration: 4 }, 10));
    expect(await done).toBe(false);
    expect(run.steps[0].current?.duration).toBe(6);
  });

  it('approving waits for every change to be priced', async () => {
    const run = plan(step());
    void changeStep(chat, run, 0, { resolution: 720 });
    let ready = false;
    void settled(run).then(() => (ready = true));
    await flush();
    expect(ready).toBe(false);
    asked[0].resolve(made(asked[0].step, { resolution: 720 }, 90));
    await flush();
    await flush();
    expect(ready).toBe(true);
    expect(run.total).toBe(90);
  });

  it('a ratio change is sent exactly, and a shot that starts where this one ends follows it', async () => {
    const run = plan(step(), step({ name: 'Next', after: { step: 0 } }));
    const done = changeStep(chat, run, 0, { ratio: '4:3', orientation: 'landscape' });
    await flush();
    expect(asked[0].change).toEqual({ ratio: '4:3', orientation: 'landscape' });
    asked[0].resolve(made(asked[0].step, { ratio: '4:3' }, 40));
    await done;
    await flush();
    expect(asked[1].change).toEqual({ ratio: '4:3', orientation: 'landscape', chained: true });
  });
});

describe('use for all videos in this plan', () => {
  it('goes to every other video; those that cannot take it stay and say why', async () => {
    const started = step({ name: 'Start', start: { id: 3, name: 'First' } });
    const narrow = step({ name: 'Narrow' });
    narrow.menu = { ...narrow.menu!, ratios: ['16:9', '9:16'] };
    const run = plan(step({ current: { ...step().current, ratio: '4:3' } }), step({ name: 'Other' }), started, narrow);
    applyToAll(chat, run, 0, 'ratio');
    await flush();
    expect(asked.map((a) => a.step.name)).toEqual(['Other']);
    expect(asked[0].change).toEqual({ ratio: '4:3', orientation: 'landscape' });
    expect(started.cardError).toMatch(/keeps that picture's shape/);
    expect(narrow.cardError).toBe('Seedance 2.5 has no 4:3.');
  });

  it('a model that cannot make a step is not chosen for it', () => {
    const run = plan(step({ settings: { workflow: 'video/@kling_4_0' } }), step({ name: 'Two' }));
    applyToAll(chat, run, 0, 'workflow');
    expect(run.steps[1].cardError).toBe("Kling 4.0 can't take these 2 pictures.");
  });
});

describe('what I chose wins', () => {
  const chosen = () =>
    plan(
      step({
        hand: { sound: 'on', duration: 8, ratio: '9:16', workflow: 'video/@kling_4_0', workflowTitle: 'Kling 4.0' },
      }),
      step({ name: 'Plain' }),
    );

  it('is told to the agent, except what the note changes', () => {
    const kept = keptOf(chosen(), 'make it 10 seconds long and use another model');
    expect(kept).toEqual([{ name: 'Street', index: 0, kind: 'video', hand: { sound: 'on', ratio: '9:16' } }]);
    expect(keptWords(kept)).toBe(
      'Keep these settings I chose on the card, unless my words above change them:\n- step 1 “Street”: ratio 9:16, with sound',
    );
    expect(keptOf(chosen(), 'make the kite red')[0].hand).toMatchObject({ workflow: 'video/@kling_4_0', duration: 8 });
    expect(keptOf(chosen(), 'try kling for this')[0].hand.workflow).toBeUndefined(); // the model is named
    expect(keptWords([])).toBe('');
  });

  it('is put back on the new plan through the same change', async () => {
    const kept = keptOf(chosen(), 'make the kite red');
    const next = plan(step({ name: 'Other first' }), step());
    reapply(chat, next, kept);
    await flush();
    expect(asked).toHaveLength(1);
    expect(asked[0].step.name).toBe('Street');
    expect(asked[0].change).toEqual({ sound: 'on', duration: 8, ratio: '9:16', orientation: 'portrait' }); // Kling can't
    expect(next.steps[1].hand?.sound).toBeUndefined(); // chosen by hand only once the studio made it
    expect(next.steps[1].cardNote).toBe(
      "Not kept from the plan before: your model (Kling 4.0): Kling 4.0 can't take these 2 pictures.",
    );
    asked[0].resolve(made(asked[0].step, { sound: 'on', duration: 8, ratio: '9:16' }, 77));
    await settled(next);
    expect(next.steps[1].hand).toMatchObject({ sound: 'on', duration: 8, ratio: '9:16' });
    expect(next.steps[1].cardNote).toMatch(/^Not kept/); // still said after the change
  });

  it('finds the same shot first, then the same name', async () => {
    const before = plan(step({ name: 'Old name', shot_id: 'ab12cd34', hand: { duration: 4 } }));
    const kept = keptOf(before, 'brighter');
    expect(kept[0].shot_id).toBe('ab12cd34');
    const next = plan(step({ name: 'Old name' }), step({ name: 'Renamed', shot_id: 'ab12cd34' }));
    reapply(chat, next, kept);
    await flush();
    expect(asked.map((a) => a.step.name)).toEqual(['Renamed']);
  });
});

describe('settled', () => {
  it('waits for the change a shot that starts where this one ends is given after it', async () => {
    const run = plan(step(), step({ name: 'Next', after: { step: 0 } }));
    void changeStep(chat, run, 0, { ratio: '9:16', orientation: 'portrait' });
    let ready = false;
    void settled(run).then(() => (ready = true));
    await flush();
    asked[0].resolve(made(asked[0].step, { ratio: '9:16' }, 40));
    await flush();
    await flush();
    expect(asked).toHaveLength(2); // the chained one, queued inside the first answer
    expect(ready).toBe(false);
    asked[1].resolve(made(asked[1].step, { ratio: '9:16' }, 40));
    await new Promise((r) => setTimeout(r, 80));
    expect(ready).toBe(true);
  });
});
