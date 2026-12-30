// The price of a generation as the page shows it (Task 41, 38-price-shown-and-no-double-charge.md, Part 1): Create,
// the composer, Quick actions and motion graphics ask with it. Each question belongs to the exact settings it was
// asked for (the JSON that would be sent): a change cancels the older question (AbortController) and an answer for
// other settings is dropped, so a slow first answer never replaces a newer price. While a new price is worked out the
// old one is shown faded (state "pricing"), never as the price; after a failure no number is shown, only the reason
// and Try again. No price is asked again only because time passed: the server never charges more than the page
// showed (max_credits), so an old price is harmless.

import { useCallback, useEffect, useRef, useState } from 'react';

export type QuoteState = 'pricing' | 'ready' | 'failed';

/** Why a press waiting for its price sent nothing: its settings changed before the price came (shown near Generate). */
export const SETTINGS_CHANGED = 'Settings changed while pricing: press Generate again.';

/** How long the page waits after the last change before it asks (typing does not ask on every key). */
export const QUOTE_WAIT_MS = 150;

type Answer<Q> = { token: string; quote: Q | null; state: 'ready' | 'failed'; error: string };

export type GenerationQuote<Q> = {
  /** The newest price: for these settings when `state` is ready, the older one (show it faded) while pricing, null
   *  after a failure. */
  quote: Q | null;
  state: QuoteState;
  /** Why pricing failed (state failed), else ''. */
  error: string;
  /** Ask again for the same settings (Try again). */
  retry: () => void;
  /** The price of the settings shown now, once it is known: at once when ready, after the answer while pricing. Null
   *  when pricing failed (called then, it asks again and does not wait: Generate after a failure sends nothing), and
   *  when the page closes. Rejects with SETTINGS_CHANGED when those settings change (or go) before their price came:
   *  a press is never sent with another's price, and the page says why it sent nothing. */
  settled: () => Promise<Q | null>;
};

/** `key`: the settings as they would be sent (JSON), or null when there is nothing to price. `ask(key, signal)`: one
 *  question for exactly those settings. `refresh`: what else asks for the price again without changing the settings
 *  (the balance, a module's limit): a press waiting for the price goes on with the new answer. */
export function useGenerationQuote<Q>(
  key: string | null,
  ask: (key: string, signal: AbortSignal) => Promise<Q>,
  wait = QUOTE_WAIT_MS,
  refresh = '',
): GenerationQuote<Q> {
  const [round, setRound] = useState(0);
  const [answer, setAnswer] = useState<Answer<Q>>({ token: '', quote: null, state: 'failed', error: '' });
  const token = key == null ? '' : `${round}#${refresh}#${key}`;
  const asking = useRef(ask);
  const now = useRef({ token, key, answer });
  // Generate while pricing: each press waits for the price of the settings it was pressed with, never another's:
  // when those settings change, go, or the page closes, it gets null and sends nothing. Asked again for the same
  // settings (the balance changed), it waits on for that answer.
  const waiters = useRef<{ key: string; resolve: (q: Q | null) => void; reject: (e: Error) => void }[]>([]);
  const release = useCallback((which: (key: string) => boolean, quote: Q | null | Error) => {
    const mine = waiters.current.filter((w) => which(w.key));
    waiters.current = waiters.current.filter((w) => !which(w.key));
    mine.forEach((w) => (quote instanceof Error ? w.reject(quote) : w.resolve(quote)));
  }, []);
  useEffect(() => {
    asking.current = ask;
    now.current = { token, key, answer };
  });
  useEffect(() => () => release(() => true, null), [release]); // the page closed

  useEffect(() => {
    // other settings now (or none): a press for the old ones sends nothing, and says so (never silent)
    release((waiting) => waiting !== key, new Error(SETTINGS_CHANGED));
    if (!token || key == null) return;
    const controller = new AbortController();
    const settle = (next: Answer<Q>) => {
      now.current = { token, key, answer: next };
      setAnswer(next);
      release((waiting) => waiting === key, next.state === 'ready' ? next.quote : null);
    };
    const timer = setTimeout(() => {
      asking.current(key, controller.signal).then(
        (quote) => {
          // an answer for other settings (or one asked again since) is dropped
          if (controller.signal.aborted || now.current.token !== token) return;
          settle({ token, quote, state: 'ready', error: '' });
        },
        (e: unknown) => {
          if (controller.signal.aborted || now.current.token !== token) return;
          if ((e as Error)?.name === 'AbortError') return;
          settle({ token, quote: null, state: 'failed', error: (e as Error)?.message || String(e) });
        },
      );
    }, wait);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [token, key, wait, release]);

  const retry = useCallback(() => setRound((n) => n + 1), []);
  const settled = useCallback((): Promise<Q | null> => {
    const { token: shown, key: settings, answer: last } = now.current;
    if (!shown || settings == null) return Promise.resolve(null);
    if (last.token === shown && last.state === 'ready') return Promise.resolve(last.quote);
    if (last.token === shown && last.state === 'failed') {
      setRound((n) => n + 1); // Generate after a failure: the price is asked again, nothing is sent
      return Promise.resolve(null);
    }
    return new Promise((resolve, reject) => waiters.current.push({ key: settings, resolve, reject }));
  }, []);

  const current = answer.token === token && !!token;
  return {
    quote: answer.quote,
    state: current ? answer.state : 'pricing',
    error: current && answer.state === 'failed' ? answer.error : '',
    retry,
    settled,
  };
}
