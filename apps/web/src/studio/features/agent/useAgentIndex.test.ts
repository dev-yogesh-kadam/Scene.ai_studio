// The tab list of the agent panel (useAgentIndex): a read that fails never saves over the list the studio keeps, a
// first tab is made only when the studio really has none, and a change waiting to be saved is sent when the page goes.

import { act, renderHook, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { useAgentIndex } from './useAgentIndex';

const KEPT = {
  tabs: [
    { id: 'one', name: 'Film', created: 1, updated: 1, spent: null },
    { id: 'two', name: 'Ad', created: 2, updated: 2, spent: null },
  ],
  open: ['one', 'two'],
  active: 'two',
};

type Sent = { method: string; url: string; body: unknown; keepalive?: boolean };

/** The studio: each read of the list answers the next of `reads` (an Error: the network failed); writes are noted. */
function studio(...reads: (object | Error)[]) {
  const sent: Sent[] = [];
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init: RequestInit = {}) => {
      const method = init.method || 'GET';
      sent.push({ method, url, body: init.body ? JSON.parse(String(init.body)) : null, keepalive: init.keepalive });
      if (method === 'GET') {
        const next = reads.shift() ?? new Error('offline');
        if (next instanceof Error) throw new TypeError('Failed to fetch');
        return new Response(JSON.stringify({ data: next, rev: 1 }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      return new Response(JSON.stringify({ ok: true }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    }),
  );
  return sent;
}

const writes = (sent: Sent[]) => sent.filter((s) => s.method !== 'GET');

describe('the tab list', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    history.replaceState(null, '', '/');
  });

  it('saves nothing when the read fails, says so, and shows the real list once a retry reads it', async () => {
    const sent = studio(new Error('offline'), KEPT);
    const { result } = renderHook(() => useAgentIndex(7));
    await waitFor(() => expect(result.current.problem).toMatch(/reach the studio|fetch/i));
    expect(result.current.loaded).toBe(false);
    expect(result.current.index.tabs).toEqual([]);
    await new Promise((r) => setTimeout(r, 700)); // past the save's wait: still nothing written
    expect(writes(sent)).toEqual([]);
    act(() => result.current.retry());
    await waitFor(() => expect(result.current.loaded).toBe(true));
    expect(result.current.problem).toBe('');
    expect(result.current.index.tabs.map((t) => t.name)).toEqual(['Film', 'Ad']);
    // no "Agent 1" was made: whatever is saved now is the real list
    for (const w of writes(sent))
      expect((w.body as { data: typeof KEPT }).data.tabs.map((t) => t.id)).toEqual(['one', 'two']);
  });

  it('makes a first tab only when the studio answered with none', async () => {
    const sent = studio({});
    const { result } = renderHook(() => useAgentIndex(7));
    await waitFor(() => expect(result.current.loaded).toBe(true));
    expect(result.current.index.tabs.map((t) => t.name)).toEqual(['Agent 1']);
    const saved = writes(sent).find((w) => w.url.startsWith('/api/boards/agent'));
    expect((saved?.body as { data: { tabs: { name: string }[] } }).data.tabs[0].name).toBe('Agent 1');
  });

  it('sends a change still waiting to be saved when the page is closed', async () => {
    const sent = studio(KEPT);
    const { result } = renderHook(() => useAgentIndex(7));
    await waitFor(() => expect(result.current.loaded).toBe(true));
    await new Promise((r) => setTimeout(r, 700));
    const before = writes(sent).length;
    act(() => result.current.change('one', { name: 'Renamed' }));
    window.dispatchEvent(new Event('pagehide'));
    const last = writes(sent).slice(before);
    expect(last).toHaveLength(1);
    expect(last[0].keepalive).toBe(true);
    expect((last[0].body as { data: typeof KEPT }).data.tabs[0].name).toBe('Renamed');
  });

  it("does not show the last project's tabs when another project's list fails to load", async () => {
    studio(KEPT, new Error('offline'));
    const { result, rerender } = renderHook(({ project }) => useAgentIndex(project), { initialProps: { project: 7 } });
    await waitFor(() => expect(result.current.loaded).toBe(true));
    rerender({ project: 8 });
    await waitFor(() => expect(result.current.problem).not.toBe(''));
    expect(result.current.index.tabs).toEqual([]);
    expect(result.current.loaded).toBe(false);
  });
});
