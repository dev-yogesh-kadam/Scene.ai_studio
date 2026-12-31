import { render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ClaudeAccounts, type AccountsData, type ClaudeAccount } from './ClaudeAccounts';

const MAIN: ClaudeAccount = {
  id: 4,
  kind: 'subscription',
  label: 'Main account',
  active: true,
  status: 'ok',
  last_error: '',
  fixed: false,
  owner_id: 1,
  limit: null,
  priority: 0,
  email: 'owner@example.com',
  last4: '',
  plan: 'max',
  chats: 2,
  running: 1,
  cooldown_until: null,
  resting: false,
  signing_in: false,
  signed_in: true,
  session: { utilization: 0.27, resets_at: null },
  week: { utilization: 0.5, resets_at: null },
};
const DATA: AccountsData = { accounts: [MAIN], parallel: 6, running: 1 };

function serve(...answers: { status?: number; body: unknown }[]) {
  const sent: { url: string; method: string }[] = [];
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: string, init?: RequestInit) => {
      sent.push({ url: String(input), method: init?.method ?? 'GET' });
      const next = answers.shift() ?? { body: DATA };
      return new Response(JSON.stringify(next.body), {
        status: next.status ?? 200,
        headers: { 'Content-Type': 'application/json' },
      });
    }),
  );
  return sent;
}

describe('the Claude accounts list', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('shows only the Studio login and no fallback or ownership controls', async () => {
    serve({ body: DATA });
    render(<ClaudeAccounts />);
    const row = await screen.findByTestId('claude-account');
    expect(within(row).getByText('Studio Claude')).toBeInTheDocument();
    expect(screen.queryByRole('combobox')).toBeNull();
    expect(
      screen.queryByText(/Add API key|Main account|Take over automatically|Everyone signed in|Admins only/),
    ).toBeNull();
    expect(screen.getByText('Sign in again')).toBeInTheDocument();
  });
});
