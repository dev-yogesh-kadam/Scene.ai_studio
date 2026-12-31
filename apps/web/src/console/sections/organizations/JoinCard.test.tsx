// Join (31 Dec): the card is there only for the admin emails of org_join_emails (the server says allowed: false to
// everyone else), and a project's Join waits for the organization's.

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const answer = vi.hoisted(() => ({ current: {} as object }));
vi.mock('../../../common/api', () => ({ api: vi.fn(() => Promise.resolve(answer.current)) }));

import { JoinCard } from './Organizations';

function show() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <JoinCard org={{ ref: 'ORGabcdefghijklm', name: 'South Studio' }} after={() => {}} />
    </QueryClientProvider>,
  );
}

describe('JoinCard', () => {
  beforeEach(() => {
    answer.current = {};
  });

  it('is not there for anyone the server does not allow', async () => {
    answer.current = { allowed: false };
    const { container } = show();
    await waitFor(() => expect(container.textContent).toBe(''));
  });

  it('offers to join the organization first, then its projects', async () => {
    answer.current = { allowed: true, role: null, projects: [{ id: 2, name: 'Ad', role: null }] };
    show();
    expect(await screen.findByRole('button', { name: 'Join organization' })).toBeTruthy();
    expect(screen.getByText('Join the organization first')).toBeTruthy();
  });

  it('once in: change role, leave, and join a project', async () => {
    answer.current = { allowed: true, role: 'manager', projects: [{ id: 2, name: 'Ad', role: null }] };
    show();
    expect(await screen.findByRole('button', { name: 'Leave' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Join' })).toBeTruthy();
    expect(screen.getByText(/You're in South Studio as Manager/)).toBeTruthy();
  });
});
