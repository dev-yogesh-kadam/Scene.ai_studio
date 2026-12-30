// Task 41, Part 1: the price belongs to the settings it was asked for. A slow first answer that arrives after a fast
// second one is dropped (and its question cancelled); Generate while pricing waits for the price; Generate after a
// failure asks again and sends nothing.

import { act, renderHook, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { SETTINGS_CHANGED, useGenerationQuote } from './useGenerationQuote';

type Q = { credits: number };

/** A question per call, answered when the test says (resolve/reject), its signal kept. */
function questions() {
  const asked: { key: string; signal: AbortSignal; resolve: (q: Q) => void; reject: (e: Error) => void }[] = [];
  const ask = vi.fn(
    (key: string, signal: AbortSignal) =>
      new Promise<Q>((resolve, reject) => {
        asked.push({ key, signal, resolve, reject });
      }),
  );
  return { asked, ask };
}

const WAIT = 5;

describe('useGenerationQuote', () => {
  it('drops a slow first answer that arrives after a fast second one, and cancels it', async () => {
    const { asked, ask } = questions();
    const { result, rerender } = renderHook(({ key }) => useGenerationQuote<Q>(key, ask, WAIT), {
      initialProps: { key: '5 s' },
    });
    await waitFor(() => expect(asked).toHaveLength(1));
    rerender({ key: '15 s' });
    await waitFor(() => expect(asked).toHaveLength(2));
    expect(asked[0].signal.aborted).toBe(true); // the older question is cancelled
    act(() => asked[1].resolve({ credits: 150 })); // the fast second answer
    await waitFor(() => expect(result.current.state).toBe('ready'));
    act(() => asked[0].resolve({ credits: 50 })); // the slow first one, late
    await new Promise((r) => setTimeout(r, 20));
    expect(result.current.quote).toEqual({ credits: 150 });
    expect(result.current.state).toBe('ready');
  });

  it('shows the older price only as pricing while the new one is worked out', async () => {
    const { asked, ask } = questions();
    const { result, rerender } = renderHook(({ key }) => useGenerationQuote<Q>(key, ask, WAIT), {
      initialProps: { key: 'a' },
    });
    await waitFor(() => expect(asked).toHaveLength(1));
    expect(result.current.state).toBe('pricing');
    act(() => asked[0].resolve({ credits: 40 }));
    await waitFor(() => expect(result.current.state).toBe('ready'));
    rerender({ key: 'b' });
    expect(result.current.state).toBe('pricing');
    expect(result.current.quote).toEqual({ credits: 40 }); // shown faded by the page, never as the price
  });

  it('Generate while pricing waits for the price', async () => {
    const { asked, ask } = questions();
    const { result } = renderHook(() => useGenerationQuote<Q>('a', ask, WAIT));
    let got: Q | null | undefined;
    void result.current.settled().then((q) => (got = q));
    await waitFor(() => expect(asked).toHaveLength(1));
    expect(got).toBeUndefined();
    act(() => asked[0].resolve({ credits: 48 }));
    await waitFor(() => expect(got).toEqual({ credits: 48 }));
  });

  it('after a failure shows no number, and Generate asks again without sending', async () => {
    const { asked, ask } = questions();
    const { result } = renderHook(() => useGenerationQuote<Q>('a', ask, WAIT));
    await waitFor(() => expect(asked).toHaveLength(1));
    act(() => asked[0].reject(new Error('The studio is busy.')));
    await waitFor(() => expect(result.current.state).toBe('failed'));
    expect(result.current.quote).toBeNull();
    expect(result.current.error).toBe('The studio is busy.');
    let got: Q | null | undefined;
    await act(async () => {
      got = await result.current.settled();
    });
    expect(got).toBeNull(); // nothing to send with
    await waitFor(() => expect(asked).toHaveLength(2)); // the price is asked again
    expect(result.current.state).toBe('pricing');
    act(() => asked[1].resolve({ credits: 40 }));
    await waitFor(() => expect(result.current.state).toBe('ready'));
  });

  it("a press waiting for the price of A is never sent with B's price, and says the settings changed", async () => {
    const { asked, ask } = questions();
    const { result, rerender } = renderHook(({ key }) => useGenerationQuote<Q>(key, ask, WAIT), {
      initialProps: { key: 'A' as string | null },
    });
    await waitFor(() => expect(asked).toHaveLength(1));
    let said = '';
    void result.current.settled().then(
      () => (said = 'sent'),
      (e: Error) => (said = e.message),
    );
    rerender({ key: 'B' });
    await waitFor(() => expect(said).toBe(SETTINGS_CHANGED)); // not silent: the page shows why nothing was sent
    await waitFor(() => expect(asked).toHaveLength(2));
    act(() => asked[1].resolve({ credits: 99 })); // B's price reaches no press made for A
    await waitFor(() => expect(result.current.state).toBe('ready'));
    expect(said).toBe(SETTINGS_CHANGED);
    // settings gone (no form): the same
    let gone = '';
    rerender({ key: 'C' });
    void result.current.settled().then(
      () => (gone = 'sent'),
      (e: Error) => (gone = e.message),
    );
    rerender({ key: null });
    await waitFor(() => expect(gone).toBe(SETTINGS_CHANGED));
  });

  it('a new balance while a press waits asks again, and the press goes on with the new price', async () => {
    const { asked, ask } = questions();
    const { result, rerender } = renderHook(({ balance }) => useGenerationQuote<Q>('A', ask, WAIT, balance), {
      initialProps: { balance: '500' },
    });
    await waitFor(() => expect(asked).toHaveLength(1));
    let got: Q | null | undefined;
    void result.current.settled().then((q) => (got = q));
    rerender({ balance: '400' }); // the live balance changed: the same settings are priced again
    await waitFor(() => expect(asked).toHaveLength(2));
    expect(asked[0].signal.aborted).toBe(true);
    expect(asked[1].key).toBe('A');
    await new Promise((r) => setTimeout(r, 10));
    expect(got).toBeUndefined(); // still waiting, not dropped
    act(() => asked[1].resolve({ credits: 48 }));
    await waitFor(() => expect(got).toEqual({ credits: 48 }));
  });

  it('a press waiting for the price gets null when the page closes', async () => {
    const { asked, ask } = questions();
    const { result, unmount } = renderHook(() => useGenerationQuote<Q>('A', ask, WAIT));
    await waitFor(() => expect(asked).toHaveLength(1));
    let got: Q | null | undefined;
    void result.current.settled().then((q) => (got = q));
    unmount();
    await waitFor(() => expect(got).toBeNull());
  });

  it('Try again asks for the same settings once more', async () => {
    const { asked, ask } = questions();
    const { result } = renderHook(() => useGenerationQuote<Q>('a', ask, WAIT));
    await waitFor(() => expect(asked).toHaveLength(1));
    act(() => asked[0].reject(new Error('no')));
    await waitFor(() => expect(result.current.state).toBe('failed'));
    act(() => result.current.retry());
    await waitFor(() => expect(asked).toHaveLength(2));
    expect(asked[1].key).toBe('a');
  });
});
