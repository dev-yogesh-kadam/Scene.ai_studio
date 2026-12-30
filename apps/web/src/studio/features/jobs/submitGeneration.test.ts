// Task 41, Parts 2 and 3 on the page: one press of Generate sends one job, never for more than the price shown.

import { describe, expect, it, vi } from 'vitest';
import { ApiError } from '../../../common/api';
import {
  NO_ANSWER,
  RETRY_AFTER_MS,
  lostAnswer,
  pressKey,
  newSubmission,
  newSubmissionId,
  submitGeneration,
  type PressFields,
} from './submitGeneration';

type Made = { id: string; credits: number };
const made: Made = { id: 'job1', credits: 40 };
const noSleep = vi.fn(async () => {});

/** A server: each call answers the next of `answers` (an Error is thrown), and the fields each call carried. */
function server(...answers: (Made | Error)[]) {
  const sent: PressFields[] = [];
  const send = vi.fn(async (fields: PressFields) => {
    sent.push(fields);
    const next = answers.shift() ?? made;
    if (next instanceof Error) throw next;
    return next;
  });
  return { sent, send };
}

const priceChanged = (credits: number) =>
  new ApiError(409, 'The price is now 4.8 credits. It was 4.', { detail: '…', credits }, new Headers({ 'X-Scene-Confirm': 'price-changed' }));

describe('submitGeneration', () => {
  it('sends the price shown and an id; a lost answer is sent again with the same id after 1 and 3 s', async () => {
    const slot = newSubmission();
    const { sent, send } = server(new ApiError(0, 'offline'), new ApiError(502, 'bad gateway'), made);
    const sleep = vi.fn(async () => {});
    expect(await submitGeneration({ slot, key: 'k', price: 40, send, sleep })).toEqual(made);
    expect(sent).toHaveLength(3);
    expect(new Set(sent.map((s) => s.submission)).size).toBe(1);
    expect(sent.every((s) => s.max_credits === 40)).toBe(true);
    expect(sleep.mock.calls.map((c) => (c as unknown[])[0])).toEqual(RETRY_AFTER_MS);
  });

  it('when every try is lost it says so and keeps the id: Generate again sends the same id', async () => {
    const slot = newSubmission();
    const lost = () => new ApiError(524, 'tunnel');
    const first = server(lost(), lost(), lost());
    await expect(submitGeneration({ slot, key: 'k', price: 40, send: first.send, sleep: noSleep })).rejects.toThrow(
      NO_ANSWER,
    );
    expect(first.sent).toHaveLength(3);
    const again = server(made);
    await submitGeneration({ slot, key: 'k', price: 40, send: again.send, sleep: noSleep });
    expect(again.sent[0].submission).toBe(first.sent[0].submission);
    // changed settings: a new id
    const changed = server(made);
    await submitGeneration({ slot, key: 'other', price: 40, send: changed.send, sleep: noSleep });
    expect(changed.sent[0].submission).not.toBe(first.sent[0].submission);
  });

  it('a new id after a success: making the same thing again on purpose works', async () => {
    const slot = newSubmission();
    const { sent, send } = server(made, made);
    await submitGeneration({ slot, key: 'k', price: 40, send, sleep: noSleep });
    await submitGeneration({ slot, key: 'k', price: 40, send, sleep: noSleep });
    expect(sent[0].submission).not.toBe(sent[1].submission);
  });

  it('a double click sends once', async () => {
    const slot = newSubmission();
    const { sent, send } = server(made);
    const [one, two] = await Promise.all([
      submitGeneration({ slot, key: 'k', price: 40, send, sleep: noSleep }),
      submitGeneration({ slot, key: 'k', price: 40, send, sleep: noSleep }),
    ]);
    expect(sent).toHaveLength(1);
    expect([one, two]).toEqual([made, null]);
  });

  it('Generate while pricing waits for the price, then sends it as the most', async () => {
    const slot = newSubmission();
    const { sent, send } = server(made);
    let give: (n: number | null) => void = () => {};
    const waiting = submitGeneration({
      slot,
      key: 'k',
      price: () => new Promise<number | null>((r) => (give = r)),
      send,
      sleep: noSleep,
    });
    await Promise.resolve();
    expect(sent).toHaveLength(0);
    // a second press while it waits: nothing more
    expect(await submitGeneration({ slot, key: 'k', price: 40, send, sleep: noSleep })).toBeNull();
    give(48);
    expect(await waiting).toEqual(made);
    expect(sent).toEqual([{ submission: expect.any(String), max_credits: 48 }]);
  });

  it('Generate after a failed price sends nothing', async () => {
    const { sent, send } = server(made);
    expect(await submitGeneration({ slot: newSubmission(), key: 'k', price: async () => null, send })).toBeNull();
    expect(sent).toHaveLength(0);
  });

  it('a higher price is asked about: yes sends it for the new number, cancel sends nothing more', async () => {
    const yes = server(priceChanged(48), made);
    const asked: [number, number][] = [];
    const confirmPrice = async (now: number, was: number) => {
      asked.push([now, was]);
      return true;
    };
    expect(await submitGeneration({ slot: newSubmission(), key: 'k', price: 40, send: yes.send, confirmPrice })).toEqual(
      made,
    );
    expect(asked).toEqual([[48, 40]]);
    expect(yes.sent.map((s) => s.max_credits)).toEqual([40, 48]);
    const no = server(priceChanged(48));
    const answer = await submitGeneration({
      slot: newSubmission(),
      key: 'k',
      price: 40,
      send: no.send,
      confirmPrice: async () => false,
    });
    expect(answer).toBeNull();
    expect(no.sent).toHaveLength(1);
  });

  it('a refusal with a reason is said, and ends the id', async () => {
    const slot = newSubmission();
    const refused = server(new ApiError(402, 'North has 0.5 credits left.'), made);
    await expect(submitGeneration({ slot, key: 'k', price: 40, send: refused.send })).rejects.toThrow('0.5 credits');
    await submitGeneration({ slot, key: 'k', price: 40, send: refused.send });
    expect(refused.sent[0].submission).not.toBe(refused.sent[1].submission);
  });

  it('knows a lost answer from a clear one, and makes ids the server takes', () => {
    expect([0, 502, 504, 520, 522, 524].every((n) => lostAnswer(new ApiError(n, '')))).toBe(true);
    expect([400, 402, 409, 429, 500, 503, 525].some((n) => lostAnswer(new ApiError(n, '')))).toBe(false);
    // request() turns a fetch that got no answer into ApiError(0); anything else is not a lost answer
    expect(lostAnswer(new TypeError('x is not a function'))).toBe(false);
    expect(newSubmissionId()).toMatch(/^[A-Za-z0-9-]{8,64}$/);
  });

  it('another file under the same name is another press', () => {
    const one = new File(['one'], 'face.png', { type: 'image/png', lastModified: 1 });
    const other = new File(['another face'], 'face.png', { type: 'image/png', lastModified: 2 });
    expect(pressKey({ a: 1 }, [one])).toBe(pressKey({ a: 1 }, [one]));
    expect(pressKey({ a: 1 }, [one])).not.toBe(pressKey({ a: 1 }, [other]));
    expect(pressKey({ a: 1 })).not.toBe(pressKey({ a: 2 }));
  });
});
