// Sending one press of Generate (Task 41, 38-price-shown-and-no-double-charge.md, Parts 2 and 3), the same for
// Create, the composer, Quick actions, motion graphics and the agent's retake:
//
// - The credits the page showed go with it as `max_credits`. The server never charges more: a higher price comes back
//   as a 409 (X-Scene-Confirm: price-changed) and the page asks "The price is now 48 credits. It was 40." with
//   Generate for 48 and Cancel. Yes sends it again with the new number.
// - Each press has an id (`submission`, a UUID). With no answer, a 502, a 504 or a tunnel error (520 to 524) the same
//   request is sent again by itself with the same id after 1 and 3 seconds; the server answers a repeat with the job
//   the first one made, so nothing is made or charged twice. If that fails too the page says NO_ANSWER and keeps the
//   id while the settings are unchanged, so pressing Generate again is safe. A clear answer of any kind (made, or
//   refused with a reason) ends the id: changed settings, or Generate after a success, is a new one.
// - A second press while one is on its way (a double click) sends nothing.

import { ApiError } from '../../../common/api';
import { ask } from '../../../common/components/Dialog';
import { creditsText, shownCredits } from '../../../common/format';

/** What a page keeps between presses (useRef(newSubmission()).current): the id of the press and the settings it was
 *  for, and whether one is on its way. */
export type Submission = { id: string; key: string; busy: boolean };
export const newSubmission = (): Submission => ({ id: '', key: '', busy: false });

export const NO_ANSWER = "Studio didn't answer. Press Generate again: it won't be charged twice.";
/** When the same request is sent again after no answer: 1 s, then 3 s later. */
export const RETRY_AFTER_MS = [1000, 3000];

/** The fields a request carries for this (taken out by the server before the settings are stored). */
export type PressFields = { submission: string; max_credits?: number };

/** A new id for one press: a UUID (crypto.randomUUID needs a secure page; the studio is also opened over plain http). */
export function newSubmissionId(): string {
  const c = globalThis.crypto;
  if (c && typeof c.randomUUID === 'function') return c.randomUUID();
  const bytes = new Uint8Array(16);
  if (c && typeof c.getRandomValues === 'function') c.getRandomValues(bytes);
  else for (let i = 0; i < 16; i++) bytes[i] = Math.floor(Math.random() * 256);
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('');
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

/** Whether the answer was lost on the way (none came: request() says so as status 0; or a gateway or the tunnel
 *  said so): the job may exist. */
export function lostAnswer(e: unknown): boolean {
  if (!(e instanceof ApiError)) return false;
  return e.status === 0 || e.status === 502 || e.status === 504 || (e.status >= 520 && e.status <= 524);
}

/** The key of one press: the settings it sends and each local file by name, size and time (another file under the same
 *  name is another press, with a new id). */
export const pressKey = (settings: unknown, files: File[] = []) =>
  JSON.stringify({ settings, files: files.map((f) => [f.name, f.size, f.lastModified, f.type]) });

/** The price now (stored units), when the server refused because it is higher than shown; else null. */
export function priceChangedTo(e: unknown): number | null {
  if (!(e instanceof ApiError) || e.status !== 409) return null;
  if (e.headers?.get('X-Scene-Confirm') !== 'price-changed') return null;
  const credits = (e.body as { credits?: unknown } | null)?.credits;
  return typeof credits === 'number' && Number.isFinite(credits) ? credits : null;
}

/** "The price is now 48 credits. It was 40." with Generate for 48 and Cancel. */
export const askPrice = (now: number, was: number) =>
  ask({
    title: `The price is now ${creditsText(now)}. It was ${shownCredits(was)}.`,
    confirm: `Generate for ${shownCredits(now)}`,
    cancel: 'Cancel',
  });

const pause = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));

export type Generation<T> = {
  /** kept by the page between presses */
  slot: Submission;
  /** the settings this press is for (JSON): another key is another press, with a new id */
  key: string;
  /** The credits shown (stored units, as /api/estimate gives them), or a function that waits for the price (Generate
   *  while pricing) and gives null when nothing should be sent (pricing failed: it is asked again). It may throw
   *  with words for why not (the balance is short). Undefined: none shown (no max_credits sent). */
  price?: number | null | (() => Promise<number | null>);
  /** one request: the settings with these fields added */
  send: (extra: PressFields) => Promise<T>;
  /** the price question; resolves true to send it for the new price */
  confirmPrice?: (now: number, was: number) => Promise<boolean>;
  sleep?: (ms: number) => Promise<void>;
};

/** Send one press of Generate. Resolves with the server's answer, or null when nothing was sent (a press already on
 *  its way, no price, or Cancel on the price question). Throws what refused it, or an Error saying NO_ANSWER. */
export async function submitGeneration<T>({
  slot,
  key,
  price,
  send,
  confirmPrice = askPrice,
  sleep = pause,
}: Generation<T>): Promise<T | null> {
  if (slot.busy) return null; // a double click: the first press is on its way
  slot.busy = true;
  try {
    let shown = typeof price === 'function' ? await price() : price;
    if (typeof price === 'function' && shown == null) return null;
    for (;;) {
      if (!slot.id || slot.key !== key) {
        slot.id = newSubmissionId();
        slot.key = key;
      }
      const extra: PressFields = { submission: slot.id };
      if (shown != null) extra.max_credits = shown;
      try {
        const made = await sendAgain(send, extra, sleep);
        slot.id = ''; // made: the next press is a new one
        return made;
      } catch (e) {
        if (lostAnswer(e)) throw new Error(NO_ANSWER, { cause: e }); // the id is kept: pressing again can't charge twice
        slot.id = ''; // a clear answer
        const now = priceChangedTo(e);
        if (now == null || shown == null) throw e;
        if (!(await confirmPrice(now, shown))) return null;
        shown = now;
      }
    }
  } finally {
    slot.busy = false;
  }
}

/** One request, sent again with the same fields after 1 and 3 seconds while its answer is lost. */
async function sendAgain<T>(send: (extra: PressFields) => Promise<T>, extra: PressFields, sleep: (ms: number) => Promise<void>) {
  for (let attempt = 0; ; attempt++) {
    try {
      return await send(extra);
    } catch (e) {
      if (!lostAnswer(e) || attempt >= RETRY_AFTER_MS.length) throw e;
      await sleep(RETRY_AFTER_MS[attempt]);
    }
  }
}

/** The settings with this press's fields, as multipart (POST /api/jobs). */
export function withPromise(settings: Record<string, unknown>, extra: PressFields, files: [string, File, string][] = []) {
  const data = new FormData();
  data.append('settings', JSON.stringify({ ...settings, ...extra }));
  for (const [field, file, name] of files) data.append(field, file, name);
  return data;
}
