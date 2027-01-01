// Task 53: What needs attention is asked only while Scene Director's panel shows (a closed panel is still mounted).

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

const calls = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock('../../../common/api', () => ({ api: calls.api }));
vi.mock('../../live', () => ({ useBusyJobs: () => 0 }));

import { DirectorPanel, type useDirector } from './Director';

const control = (open: boolean) =>
  ({
    url: '/api/director/5',
    run: null,
    busy: false,
    error: '',
    open,
    setOpen: vi.fn(),
    request: vi.fn(),
    act: vi.fn(),
    query: { error: null, refetch: vi.fn() },
    project: 5,
  }) as unknown as ReturnType<typeof useDirector>;

const show = (open: boolean) =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <DirectorPanel d={control(open)} onOpen={vi.fn()} />
    </QueryClientProvider>,
  );
const asked = () => calls.api.mock.calls.filter(([url]) => String(url).endsWith('/attention')).length;

describe('the attention list and the panel', () => {
  it('asks nothing while the panel is closed, and asks once it shows', async () => {
    calls.api.mockResolvedValue({ lines: [], dismissed: 0, shown: 7 });
    show(false);
    await new Promise((done) => setTimeout(done, 50));
    expect(asked()).toBe(0);
    show(true);
    await waitFor(() => expect(asked()).toBe(1));
  });
});
