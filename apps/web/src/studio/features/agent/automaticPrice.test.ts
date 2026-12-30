// Task 41 review: an automatic retake never waits on a price dialog no one sees. A higher price is taken by itself
// when the rise fits what is neither spent nor reserved; else it is not made, and says why.

import { describe, expect, it, vi } from 'vitest';
import { automaticPrice, retake } from './checks';
import type { AgentChat } from './chat';
import type { Run, Step } from './types';

describe('automaticPrice', () => {
  it('takes a higher price by itself when the rise fits what is free', async () => {
    // 1000 left, 400 reserved (this retake's 400 among them): 600 free, a rise of 100 fits
    const rule = automaticPrice({ credits: 1000, reservedCredits: 400 }, 400);
    expect(await rule.confirm(500)).toBe(true);
    expect(rule.said.words).toBe('');
  });

  it('does not make it when the rise does not fit, and says the new price', async () => {
    const rule = automaticPrice({ credits: 1000, reservedCredits: 900 }, 400);
    expect(await rule.confirm(600)).toBe(false); // a rise of 200, 100 free
    expect(rule.said.words).toBe('Not made: the price rose to 60 credits.');
  });
});

describe('automaticPrice reserves the rise', () => {
  it('two retakes of one burst never count on the same free credits', async () => {
    const chat = { credits: 1000, reservedCredits: 800 }; // two retakes of 400 reserved: 200 free
    const one = automaticPrice(chat, 400);
    const two = automaticPrice(chat, 400);
    expect(await one.confirm(550)).toBe(true); // a rise of 150 fits the 200 free...
    expect(chat.reservedCredits).toBe(950); // ...and is reserved
    expect(one.said.extra).toBe(150);
    expect(await two.confirm(550)).toBe(false); // only 50 free now
    expect(two.said.words).toBe('Not made: the price rose to 55 credits.');
    expect(await one.confirm(560)).toBe(true); // asked again higher: only the new rise is added
    expect(one.said.extra).toBe(160);
    expect(chat.reservedCredits).toBe(960);
  });
});

describe('a retake pressed twice', () => {
  // Task 50: no retake is made by itself any more (no reservation); one press is still one retake
  it('the second press, while the first is on its way, sends nothing; the first is queued', async () => {
    let answer: (r: Response) => void = () => {};
    const sent = vi.fn(() => new Promise<Response>((r) => (answer = r)));
    vi.stubGlobal('fetch', sent);
    const chat = {
      credits: 1000,
      changed: () => {},
      save: async () => {},
      work: () => {},
      env: { onJobs: () => {}, queued: () => {} },
      startedJobs: () => [],
    } as unknown as AgentChat;
    const step = {
      name: 'Shot 1',
      retake: { prompt: 'Again', credits: 400, settings: { workflow: 'video/x' } },
    } as unknown as Step;
    const first = retake(chat, {} as Run, step);
    await retake(chat, {} as Run, step); // a press on its way: nothing sent
    expect(sent).toHaveBeenCalledTimes(1);
    answer(
      new Response(JSON.stringify({ id: 'j1', credits: 400 }), { headers: { 'Content-Type': 'application/json' } }),
    );
    await first;
    expect(step.take2?.job).toBe('j1');
    expect(chat.credits).toBe(600);
    vi.unstubAllGlobals();
  });
});
