// Task 50: the panel only shows the verdict the server kept with a result. A clear problem nobody answered is one line
// under the shot, with the reference and the frame and Keep it / Make again / Use as new reference; small issues and
// passed ones show nothing in the chat; someone else's conversation shows the note without buttons. Nothing in the run
// waits on a check.

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { AgentChat } from './chat';
import type { Review, Run, Step } from './types';

const reviewItem = vi.fn();
const answerReview = vi.fn();
const makeReference = vi.fn();
vi.mock('@scene/shared/api/agent', async () => {
  const real = await vi.importActual<typeof import('@scene/shared/api/agent')>('@scene/shared/api/agent');
  return {
    ...real,
    reviewItem: (...a: unknown[]) => reviewItem(...a),
    answerReview: (...a: unknown[]) => answerReview(...a),
    makeReference: (...a: unknown[]) => makeReference(...a),
  };
});
const asked = vi.fn(async () => true);
vi.mock('../../../common/components/Dialog', async () => {
  const real = await vi.importActual<typeof import('../../../common/components/Dialog')>(
    '../../../common/components/Dialog',
  );
  return { ...real, ask: (...a: unknown[]) => asked(...(a as [])) };
});
const { ShotNote } = await import('./Review');
const { carryOn, checkWords, freshVerdicts, VERDICT_TRIES } = await import('./checks');

const CLEAR: Review = {
  passed: false,
  problem: 'The cap is silver. The approved product has a black cap.',
  checks: [{ check: 'product', level: 'major', note: 'silver cap' }],
  compared: [{ asset: 5, name: 'Steel bottle', type: 'prop' }],
  by: 'auto',
};

const chatOf = (over: Partial<AgentChat> = {}) =>
  ({
    readOnly: false,
    working: false,
    credits: 1000,
    patch: (target: object, change: object) => Object.assign(target, change),
    changed: () => {},
    save: async () => {},
    ...over,
  }) as unknown as AgentChat;

const stepOf = (review: Review | undefined, kind = 'image') =>
  ({ name: 'Bottle on a table', kind, settings: {}, made: 12, job: 'j', review }) as unknown as Step;
const RUN = { steps: [], ui: {} } as unknown as Run;

beforeEach(() => {
  reviewItem.mockReset().mockResolvedValue({
    verdict: CLEAR,
    retake: { prompt: 'black cap', credits: 400, settings: { workflow: 'image/x' } },
  });
  answerReview.mockReset();
  makeReference.mockReset();
  asked.mockClear();
});

describe('the note under a shot', () => {
  it('a clear problem shows its words, the reference beside the frame, and the three buttons', async () => {
    render(<ShotNote chat={chatOf()} run={RUN} step={stepOf(CLEAR)} />);
    expect(screen.getByText(CLEAR.problem as string)).toBeTruthy();
    expect(screen.getByAltText('Steel bottle').getAttribute('src')).toBe('/api/kit/5/file');
    expect(screen.getByAltText('Bottle on a table').getAttribute('src')).toBe('/api/library/12/poster');
    expect(screen.getByRole('button', { name: 'Keep it' })).toBeTruthy();
    expect(await screen.findByRole('button', { name: 'Make again · 40 cr' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Use as new reference' })).toBeTruthy();
    expect(reviewItem).toHaveBeenCalledWith({ item: 12 }); // the priced retake of the kept verdict, not queued
  });

  it('Keep it saves the answer and the note goes away for good', async () => {
    answerReview.mockResolvedValue({ verdict: { ...CLEAR, answer: { word: 'keep', at: 1 } } });
    const step = stepOf(CLEAR);
    const { container, rerender } = render(<ShotNote chat={chatOf()} run={RUN} step={step} />);
    fireEvent.click(screen.getByRole('button', { name: 'Keep it' }));
    await waitFor(() => expect(answerReview).toHaveBeenCalledWith(12, 'keep'));
    await waitFor(() => expect(step.review?.answer?.word).toBe('keep'));
    rerender(<ShotNote chat={chatOf()} run={RUN} step={step} />);
    expect(container.textContent).toBe('');
  });

  it("Use as new reference asks first, then makes the picture the entry's", async () => {
    makeReference.mockResolvedValue({ verdict: { ...CLEAR, answer: { word: 'reference', at: 1 } } });
    const step = stepOf(CLEAR);
    render(<ShotNote chat={chatOf()} run={RUN} step={step} />);
    fireEvent.click(screen.getByRole('button', { name: 'Use as new reference' }));
    await waitFor(() => expect(makeReference).toHaveBeenCalledWith(12, 5));
    expect(asked).toHaveBeenCalledTimes(1);
  });

  it('Make again queues the priced retake only on the click, then says the answer', async () => {
    const jobs = vi.fn(
      async () =>
        new Response(JSON.stringify({ id: 'j2', credits: 400 }), { headers: { 'Content-Type': 'application/json' } }),
    );
    vi.stubGlobal('fetch', jobs);
    answerReview.mockResolvedValue({ verdict: { ...CLEAR, answer: { word: 'retake', at: 1 } } });
    const step = stepOf(CLEAR);
    const chat = chatOf({
      work: () => {},
      env: { onJobs: () => {}, queued: () => {} },
      startedJobs: () => [],
    } as unknown as Partial<AgentChat>);
    render(<ShotNote chat={chat} run={RUN} step={step} />);
    const button = await screen.findByRole('button', { name: 'Make again · 40 cr' });
    expect(jobs).not.toHaveBeenCalled(); // nothing starts before the click
    fireEvent.click(button);
    await waitFor(() => expect(answerReview).toHaveBeenCalledWith(12, 'retake'));
    expect(step.take2?.job).toBe('j2');
    expect(String((jobs.mock.calls[0] as unknown[])[0])).toContain('/api/jobs');
    vi.unstubAllGlobals();
  });

  it('a clip shows no note at all: clip notes are held for Tasks 51/52 (the user, 30 Dec)', () => {
    const { container } = render(<ShotNote chat={chatOf()} run={RUN} step={stepOf(CLEAR, 'video')} />);
    expect(container.textContent).toBe('');
    expect(screen.queryByRole('button', { name: 'Use as new reference' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Keep it' })).toBeNull();
  });

  it("someone else's conversation shows the note without buttons, and prices nothing", () => {
    render(<ShotNote chat={chatOf({ readOnly: true })} run={RUN} step={stepOf(CLEAR)} />);
    expect(screen.getByText(CLEAR.problem as string)).toBeTruthy();
    expect(screen.queryAllByRole('button')).toHaveLength(0);
    expect(reviewItem).not.toHaveBeenCalled();
  });

  it('an answered problem, a small issue and a passed shot show nothing', () => {
    const minor: Review = { passed: true, checks: [{ check: 'clean', level: 'minor', note: 'soft' }], by: 'auto' };
    const fine: Review = { passed: true, checks: [{ check: 'who', level: 'fine' }], by: 'auto' };
    for (const review of [{ ...CLEAR, answer: { word: 'keep' } }, minor, fine, undefined]) {
      const { container, unmount } = render(<ShotNote chat={chatOf()} run={RUN} step={stepOf(review)} />);
      expect(container.textContent).toBe('');
      unmount();
    }
    expect(reviewItem).not.toHaveBeenCalled();
  });

  it('an older verdict the server did not keep for reuse is offered no retake (no new check is asked for)', () => {
    render(<ShotNote chat={chatOf()} run={RUN} step={stepOf({ ...CLEAR, by: undefined })} />);
    expect(screen.getByRole('button', { name: 'Keep it' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: /Make again/ })).toBeNull();
    expect(reviewItem).not.toHaveBeenCalled();
  });
});

describe('what the agent is told about each step', () => {
  it('a clear problem not answered is said so; one kept is not to be raised again; none says nothing', () => {
    expect(checkWords({ review: CLEAR })).toBe(` — its check: ${CLEAR.problem} (not answered by the user yet)`);
    expect(checkWords({ review: { ...CLEAR, answer: { word: 'keep' } } })).toMatch(
      /kept it as it is \(do not raise it again\)/,
    );
    expect(checkWords({ review: { passed: true, checks: [{ level: 'minor' }] } })).toBe('');
    expect(checkWords({})).toBe('');
  });

  it('the run goes on at once when every shot is made: it never waits on a check', () => {
    const sent = vi.fn(async () => {});
    const step = { name: 'Shot 1', kind: 'image', settings: {}, job: 'j1', made: 12, madeAt: Date.now() } as Step;
    const run = { state: 'approved', continues: true, steps: [step], ui: {}, plan: 3 } as unknown as Run;
    const chat = chatOf({
      runs: [run],
      busy: false,
      halted: false,
      pending: null,
      generating: () => false,
      jobOf: () => ({ id: 'j1', status: 'done' }),
      send: sent,
    } as unknown as Partial<AgentChat>);
    carryOn(chat);
    expect(sent).toHaveBeenCalledTimes(1);
    expect((sent.mock.calls[0] as unknown as [{ text: string }])[0].text).toContain('“Shot 1”: item 12 (image)');
  });
});

describe('the verdicts that come after a result is ready (freshVerdicts)', () => {
  const reply = (review: Review | null) =>
    vi.fn(
      async () =>
        new Response(JSON.stringify({ id: 1, review: review && JSON.stringify(review) }), {
          headers: { 'Content-Type': 'application/json' },
        }),
    );
  const runWith = (...steps: Partial<Step>[]) =>
    [
      { steps: steps.map((x) => ({ name: 'S', kind: 'image', settings: {}, madeAt: Date.now(), ...x })), ui: {} },
    ] as unknown as Run[];

  it("someone else's conversation is filled with the verdict but never saved", async () => {
    const fetched = reply(CLEAR);
    vi.stubGlobal('fetch', fetched);
    const save = vi.fn(async () => {});
    const runs = runWith({ made: 501, uses: [{ asset: 5, name: 'Steel bottle', label: '' }] });
    const chat = chatOf({ readOnly: true, runs, save } as unknown as Partial<AgentChat>);
    await freshVerdicts(chat);
    expect(fetched).toHaveBeenCalledTimes(1);
    expect(runs[0].steps[0].review?.problem).toBe(CLEAR.problem);
    expect(save).not.toHaveBeenCalled();
    vi.unstubAllGlobals();
  });

  it('a step with nothing to compare with is not asked about; one that continues a shot is', async () => {
    const fetched = reply(null);
    vi.stubGlobal('fetch', fetched);
    const runs = runWith(
      { made: 502 },
      { made: 503, uses: [{ id: 9, name: 'A still', label: '' }] },
      { made: 504, after: { step: 0 } },
    );
    await freshVerdicts(chatOf({ runs } as unknown as Partial<AgentChat>));
    expect(fetched).toHaveBeenCalledTimes(1);
    expect(String((fetched.mock.calls[0] as unknown[])[0])).toContain('/api/library/504');
    vi.unstubAllGlobals();
  });

  it('a result with no verdict is given up on after a few tries', async () => {
    const fetched = reply(null);
    vi.stubGlobal('fetch', fetched);
    const runs = runWith({ made: 505, after: { step: 0 } });
    const chat = chatOf({ runs } as unknown as Partial<AgentChat>);
    for (let i = 0; i < VERDICT_TRIES + 3; i++) await freshVerdicts(chat);
    expect(fetched).toHaveBeenCalledTimes(VERDICT_TRIES);
    vi.unstubAllGlobals();
  });
});
