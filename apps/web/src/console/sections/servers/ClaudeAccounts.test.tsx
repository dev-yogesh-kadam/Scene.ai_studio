import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ClaudeAccounts, accountWords, budgetWords, type AccountsData, type ClaudeAccount } from './ClaudeAccounts';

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
const KEY: ClaudeAccount = {
  ...MAIN,
  id: 7,
  kind: 'api_key',
  label: 'Team key',
  owner_id: null,
  email: '',
  last4: 'a1b2',
  plan: '',
  chats: 0,
  running: 0,
  signed_in: undefined,
  priority: 1,
};
const DATA: AccountsData = {
  accounts: [MAIN, KEY],
  owners: [{ id: 1, name: 'Ada', email: 'ada@example.com', role: 'admin' }],
  parallel: 6,
  running: 1,
  subscriptions_off: false,
};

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

  it('words: a subscription by its email and plan, a key by its last 4, never the key', () => {
    expect(accountWords(MAIN)).toBe('Signed in as owner@example.com · Max');
    expect(accountWords(KEY)).toBe('API key · …a1b2 · key works');
    expect(accountWords({ ...KEY, status: 'invalid', last_error: 'Anthropic refused the API key.' })).toBe(
      'API key · …a1b2 · refused: Anthropic refused the API key.',
    );
  });

  it('lists each account: usage, chats, calls, its owner; a key has no owner', async () => {
    serve({ body: DATA });
    render(<ClaudeAccounts />);
    const rows = await screen.findAllByTestId('claude-account');
    expect(rows).toHaveLength(2);
    expect(within(rows[0]).getByTestId('claude-account-usage')).toHaveTextContent(
      'This 5-hour window: 27% · This week: 50%',
    );
    expect(rows[0]).toHaveTextContent('2 chats use it · 1 call running');
    expect(within(rows[0]).getByLabelText('Owner of Main account')).toHaveValue('1');
    expect(within(rows[1]).queryByLabelText(/Owner of/)).not.toBeInTheDocument();
    expect(rows[1]).toHaveTextContent('priority 1');
    expect(screen.getByText('1 of 6 calls running on this PC.', { exact: false })).toBeInTheDocument();
  });

  it('does not offer sharing when the server only accepts numeric owners', async () => {
    serve({ body: DATA });
    render(<ClaudeAccounts />);
    expect(await screen.findByText(/Update the Studio server/)).toBeInTheDocument();
    expect(screen.queryByRole('option', { name: 'Everyone signed in' })).toBeNull();
  });

  it('shows shared access separately from admins only', async () => {
    serve({ body: { ...DATA, supports_sharing: true, accounts: [{ ...MAIN, owner_id: null, shared: true }] } });
    render(<ClaudeAccounts />);
    expect(await screen.findByLabelText('Owner of Main account')).toHaveValue('everyone');
    expect(screen.getByText(/All signed-in Studio users/)).toBeInTheDocument();
  });

  it('a key without a budget never takes over; one with a budget says what it spent', () => {
    expect(budgetWords(null)).toBe('No monthly budget: this key never takes over a chat whose account ran out.');
    expect(budgetWords({ monthly_usd: 50, spent_usd: 41.5, reserved_usd: 0, share: 0.83 })).toBe(
      'Spent $41.50 of $50.00 this month (an estimate): the admins were told.',
    );
    expect(budgetWords({ monthly_usd: 50, spent_usd: 50, reserved_usd: 0, share: 1 })).toContain(
      'not used for the agent until next month',
    );
  });

  it('sets a key’s budget and the takeover settings', async () => {
    const user = userEvent.setup();
    const takeover = { mode: 'auto' as const, return_home: true };
    const sent = serve(
      { body: { ...DATA, takeover } },
      {
        body: {
          ...DATA,
          takeover,
          accounts: [MAIN, { ...KEY, budget: { monthly_usd: 40, spent_usd: 0, reserved_usd: 0, share: 0 } }],
        },
      },
      { body: { ...DATA, takeover: { ...takeover, mode: 'ask' } } },
    );
    render(<ClaudeAccounts />);
    const [, key] = await screen.findAllByTestId('claude-account');
    expect(within(key).getByTestId('claude-key-budget')).toHaveTextContent('never takes over');
    await user.type(within(key).getByLabelText('Monthly budget of Team key'), '40');
    await user.click(within(key).getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(screen.getByText(/Spent \$0\.00 of \$40\.00/)).toBeInTheDocument());
    await user.selectOptions(screen.getByLabelText('Takeover'), 'ask');
    await waitFor(() => expect(screen.getByLabelText('Takeover')).toHaveValue('ask'));
    expect(sent.map((s) => s.method + ' ' + s.url).slice(1)).toEqual([
      'PUT /api/admin/claude-connection/accounts/7/budget',
      'PUT /api/admin/claude-connection/accounts/takeover',
    ]);
    expect(within(screen.getAllByTestId('claude-account')[0]).queryByTestId('claude-key-budget')).toBeNull(); // a subscription has none
  });

  it('removing an account chats use asks again, with how many, then removes it', async () => {
    const user = userEvent.setup();
    const sent = serve(
      { body: DATA },
      { status: 409, body: { detail: '2 chats use Main account. Remove it anyway?' } },
      { body: { ...DATA, accounts: [KEY] } },
    );
    const asked: string[] = [];
    vi.stubGlobal('confirm', (said: string) => {
      asked.push(said);
      return true;
    });
    render(<ClaudeAccounts />);
    const [main] = await screen.findAllByTestId('claude-account');
    await user.click(within(main).getByRole('button', { name: 'Remove' }));
    await waitFor(() => expect(screen.getAllByTestId('claude-account')).toHaveLength(1)); // its card goes with it
    expect(asked[1]).toContain('2 chats use Main account');
    expect(sent.map((s) => s.method + ' ' + s.url).slice(1)).toEqual([
      'DELETE /api/admin/claude-connection/accounts/4',
      'DELETE /api/admin/claude-connection/accounts/4?confirm=true',
    ]);
  });
});
