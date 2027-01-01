// Task 53: What needs attention on Scene Director's panel: at most 7 lines then Show all, the empty line, a click opens
// the module on what the line is about, Dismiss takes the line away, and it is asked again after a job ends.

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

const calls = vi.hoisted(() => ({ api: vi.fn(), busy: { n: 0 } }));
vi.mock('../../../common/api', () => ({ api: calls.api }));
vi.mock('../../live', () => ({ useBusyJobs: () => calls.busy.n }));

import Attention, { goQuery, type Line } from './Attention';

const line = (n: number, more: Partial<Line> = {}): Line => ({
  key: 'failed:' + n,
  kind: 'failed',
  text: `A render failed in “Module ${n}”`,
  detail: '',
  module: n,
  module_name: 'Module ' + n,
  go: { module: n, tab: 't' + n },
  facts: '0123456789abcdef',
  ...more,
});

function show(onOpen = vi.fn(), onDirector = vi.fn(), version = '') {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const view = render(
    <QueryClientProvider client={client}>
      <Attention project={5} version={version} onOpen={onOpen} onDirector={onDirector} />
    </QueryClientProvider>,
  );
  return { ...view, client, onOpen, onDirector };
}

describe('what needs attention', () => {
  it('says so when nothing is waiting', async () => {
    calls.api.mockResolvedValue({ lines: [], dismissed: 0, shown: 7 });
    show();
    await waitFor(() => expect(screen.getByText('Nothing is waiting.')).toBeTruthy());
    expect(calls.api).toHaveBeenCalledWith('/api/director/5/attention');
  });

  it('shows 7 lines, then Show all', async () => {
    calls.api.mockResolvedValue({ lines: Array.from({ length: 9 }, (_, i) => line(i + 1)), dismissed: 0, shown: 7 });
    show();
    await waitFor(() => expect(screen.getAllByRole('listitem')).toHaveLength(7));
    fireEvent.click(screen.getByRole('button', { name: 'Show all · 9' }));
    expect(screen.getAllByRole('listitem')).toHaveLength(9);
  });

  it('opens the module on what the line is about, or the Director’s card', async () => {
    calls.api.mockResolvedValue({
      lines: [line(1), line(2, { kind: 'plan', text: 'Plan waiting for you', go: { module: 2, director: true } })],
      dismissed: 0,
      shown: 7,
    });
    const { onOpen, onDirector } = show();
    fireEvent.click(await screen.findByText('A render failed in “Module 1”'));
    expect(onOpen).toHaveBeenCalledWith(1, '?agent=AGTt1&panel=agent');
    fireEvent.click(screen.getByText('Plan waiting for you'));
    expect(onDirector).toHaveBeenCalledWith(2);
    expect(goQuery({ module: 1, item: 9 })).toBe('?open=9');
    expect(goQuery({ module: 1, entry: 4 })).toBe('?entry=4&panel=kit');
    expect(goQuery({ module: 1 })).toBe('');
  });

  it('dismisses a line for this person', async () => {
    calls.api.mockReset();
    calls.api.mockResolvedValueOnce({ lines: [line(1)], dismissed: 0, shown: 7 }).mockResolvedValueOnce({ ok: true });
    show();
    fireEvent.click(await screen.findByRole('button', { name: 'Dismiss: A render failed in “Module 1”' }));
    await waitFor(() => expect(screen.getByText('Nothing is waiting.')).toBeTruthy());
    expect(calls.api).toHaveBeenLastCalledWith('/api/director/5/attention/dismiss', {
      method: 'POST',
      json: { key: 'failed:1', facts: '0123456789abcdef' },
    });
  });

  it('is asked again after a job ends, not otherwise', async () => {
    calls.api.mockReset();
    calls.api.mockResolvedValue({ lines: [], dismissed: 0, shown: 7 });
    calls.busy.n = 2;
    const { rerender, client } = show();
    await waitFor(() => expect(calls.api).toHaveBeenCalledTimes(1));
    const again = () => (
      <QueryClientProvider client={client}>
        <Attention project={5} version="" onOpen={vi.fn()} onDirector={vi.fn()} />
      </QueryClientProvider>
    );
    calls.busy.n = 3; // a job started: nothing asked
    rerender(again());
    expect(calls.api).toHaveBeenCalledTimes(1);
    calls.busy.n = 2; // one ended
    rerender(again());
    await waitFor(() => expect(calls.api).toHaveBeenCalledTimes(2));
  });
});
