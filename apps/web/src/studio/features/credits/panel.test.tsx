// Task 29, Fix 9: the balance panel shows my own daily and monthly limits as bars, and one notice, the first that is
// true. Units: 10 units = 1 credit (shownCredits).
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { standingKey, type Standing } from './credits';
import { spendStop } from './myLimits';
import { Panel } from './panel';

const REF = 'ORGabcdefghijklm';

function standing(over: Partial<Standing> = {}): Standing {
  return {
    ref: REF,
    name: 'Monsoon Films',
    role: 'member',
    balance: 100_000,
    day_limit: null,
    month_limit: null,
    used_today: 0,
    used_month: 0,
    left_today: null,
    left_month: null,
    day_resets: 0,
    month_resets: 0,
    day_resets_words: 'at midnight',
    month_resets_words: 'on 1 January',
    switched_off: false,
    day_raise: 0,
    month_raise: 0,
    low: null,
    ...over,
  };
}

function show(d: Standing, mine: unknown = null) {
  vi.stubGlobal(
    'fetch',
    vi.fn(
      async () =>
        new Response(JSON.stringify({ waiting: [], mine }), { headers: { 'Content-Type': 'application/json' } }),
    ),
  );
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } });
  client.setQueryData(standingKey(REF), d);
  const view = render(
    <QueryClientProvider client={client}>
      <Panel ref_={REF} close={() => {}} />
    </QueryClientProvider>,
  );
  return { client, view };
}

const period = (which: 'day' | 'month') => screen.getByTestId(`my-limit-${which}`);

describe('the balance panel (Task 29, Fix 9)', () => {
  afterEach(() => vi.unstubAllGlobals());

  // Changed on purpose in Task 35 (fix 1): the organization's balance moved under my limits (the button shows what I
  // may spend now)
  it('in order: the organization, Your limits, the balance, the notice, the link', () => {
    show(standing({ day_limit: 1000, used_today: 1000, left_today: 0 }));
    const text = document.body.textContent ?? '';
    const at = (words: string) => text.indexOf(words);
    expect(at('Monsoon Films')).toBeLessThan(at('Your limits'));
    expect(at('Your limits')).toBeLessThan(at('Today'));
    expect(at('Today')).toBeLessThan(at('This month'));
    expect(at('This month')).toBeLessThan(at('Organization balance'));
    expect(at('Organization balance')).toBeLessThan(at('10,000'));
    expect(at('10,000')).toBeLessThan(at("You've reached your daily limit"));
    expect(at("You've reached your daily limit")).toBeLessThan(at('Plan and credits'));
  });

  it('one live region only: the panel; nothing inside it is a live region of its own', () => {
    show(standing({ day_limit: 1000, left_today: 0, low: { topup: 1, after: 100_000, balance: 10_000 } }));
    const regions = document.querySelectorAll('[aria-live], [role="status"], [role="alert"], [role="log"]');
    expect(regions).toHaveLength(1);
    expect(regions[0]).toHaveTextContent('Your limits');
  });

  it('the low balance is the last notice: alone it shows; with no credits or a limit reached it does not', () => {
    const low = { topup: 7, after: 100_000, balance: 10_000 };
    let shown = show(standing({ role: 'admin', low }));
    expect(screen.getByText(/Credits are running low/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Got it' })).toBeInTheDocument();
    shown.view.unmount();
    shown = show(standing({ role: 'admin', balance: 0, low: { ...low, balance: 0 } }));
    expect(screen.getByText('The organization has no credits left. Ask its owner.')).toBeInTheDocument();
    expect(screen.queryByText(/Credits are running low/)).toBeNull();
    shown.view.unmount();
    show(standing({ role: 'admin', low, day_limit: 100, left_today: 0 }));
    expect(screen.getByText(/You've reached your daily limit/)).toBeInTheDocument();
    expect(screen.queryByText(/Credits are running low/)).toBeNull();
  });

  it('no limits: "No limit" and what was used, no bar', () => {
    show(standing({ used_today: 1200, used_month: 3400 }));
    expect(period('day')).toHaveTextContent('No limit');
    expect(period('day')).toHaveTextContent('120 used');
    expect(period('month')).toHaveTextContent('340 used');
    expect(screen.queryAllByRole('meter')).toEqual([]);
  });

  it('only a daily limit, at 24%: used, a bar with a name and a value, left, when it starts again', () => {
    show(standing({ day_limit: 5000, used_today: 1200, left_today: 3800 }));
    const day = period('day');
    expect(day).toHaveTextContent('120 of 500 used');
    expect(day).toHaveTextContent('380 left');
    expect(day).toHaveTextContent('Starts again at midnight');
    const bar = within(day).getByRole('meter', { name: 'Today, your limit' });
    expect(bar).toHaveAttribute('aria-valuenow', '1200');
    expect(bar).toHaveAttribute('aria-valuemax', '5000');
    expect(bar).toHaveAttribute('aria-valuetext', '120 of 500 used');
    expect(day).toHaveAttribute('data-state', 'ok');
    expect(period('month')).toHaveTextContent('No limit');
  });

  it('only a monthly limit at 80%: the warning, said in words', () => {
    show(standing({ month_limit: 15000, used_month: 12000, left_month: 3000 }));
    const month = period('month');
    expect(month).toHaveAttribute('data-state', 'almost');
    expect(month).toHaveTextContent('300 left · Almost used');
    expect(month).toHaveTextContent('Starts again on 1 January');
    expect(within(month).getByRole('meter')).toHaveAttribute('aria-valuetext', '1,200 of 1,500 used, Almost used');
    expect(screen.queryByTestId('credit-notice-limit')).toBeNull(); // nothing stops me: no notice
  });

  it('0%: an empty bar; both limits', () => {
    show(standing({ day_limit: 1000, month_limit: 2000, left_today: 1000, left_month: 2000 }));
    expect(screen.getAllByRole('meter')).toHaveLength(2);
    expect(period('day')).toHaveTextContent('0 of 100 used');
    expect(period('day').querySelector('[style]')).toHaveStyle({ width: '0%' });
  });

  it('the daily limit reached (and over): the bad colour, words, and Ask for more', () => {
    show(standing({ day_limit: 1000, used_today: 1300, left_today: 0, month_limit: 9000, left_month: 7700 }));
    const day = period('day');
    expect(day).toHaveAttribute('data-state', 'reached');
    expect(day).toHaveTextContent('Limit reached');
    expect(within(day).getByRole('meter')).toHaveAttribute('aria-valuenow', '1000'); // never past the end
    const notice = screen.getByTestId('credit-notice-limit');
    expect(notice).toHaveTextContent(
      "You've reached your daily limit. The organization still has credits. It starts again at midnight.",
    );
    expect(within(notice).getByRole('button', { name: 'Ask for more' })).toBeInTheDocument();
  });

  it('the monthly limit reached with a request waiting: "Request sent", no second ask', async () => {
    show(standing({ month_limit: 1000, used_month: 1000, left_month: 0 }), {
      id: 3,
      period: 'month',
      amount: 500,
      note: '',
      state: 'waiting',
      decision: null,
      granted: null,
    });
    expect(screen.getByTestId('credit-notice-limit')).toHaveTextContent(
      "You've reached your monthly limit. The organization still has credits. It starts again on 1 January.",
    );
    expect(await screen.findByText('Request sent')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Ask for more' })).toBeNull();
  });

  it("a limit of 0: you can't spend here, the bar full", () => {
    show(standing({ day_limit: 0, left_today: 0 }));
    const day = period('day');
    expect(day).toHaveTextContent("You can't spend here");
    expect(day).toHaveAttribute('data-state', 'reached');
    expect(day.querySelector('[style]')).toHaveStyle({ width: '100%' });
  });

  it('a raise is said', () => {
    show(standing({ day_limit: 2000, left_today: 2000, day_raise: 1000 }));
    expect(period('day')).toHaveTextContent('Includes 100 allowed for today');
  });

  it('one notice only, the first that is true: switched off, then no credits, then a limit', () => {
    show(standing({ switched_off: true, balance: 0, day_limit: 100, left_today: 0 }));
    expect(screen.getByText('Switched off for now. Ask the Studio admin.')).toBeInTheDocument();
    expect(screen.queryByText(/organization has no credits/)).toBeNull();
    expect(screen.queryByText(/reached your daily limit/)).toBeNull();
  });

  it('no credits: a Member asks its owner; an Owner the Studio admin', () => {
    const { view } = show(standing({ balance: 0, day_limit: 100, left_today: 0 }));
    expect(screen.getByText('The organization has no credits left. Ask its owner.')).toBeInTheDocument();
    expect(screen.queryByText(/reached your daily limit/)).toBeNull();
    view.unmount();
    show(standing({ role: 'owner', balance: 0 }));
    expect(screen.getByText('No credits left. Ask the Studio admin to add credits.')).toBeInTheDocument();
  });

  it('an Owner stopped by a limit gets a link to the limits, not Ask for more; an Admin asks', () => {
    const { view } = show(standing({ role: 'owner', day_limit: 100, left_today: 0 }));
    expect(screen.getByRole('link', { name: 'Your limits, in Manage team' })).toHaveAttribute('href', '/settings/team');
    expect(screen.queryByRole('button', { name: 'Ask for more' })).toBeNull();
    view.unmount();
    show(standing({ role: 'admin', month_limit: 100, left_month: 0 }));
    expect(screen.getByRole('button', { name: 'Ask for more' })).toBeInTheDocument();
  });

  it('changes live while open', async () => {
    const { client } = show(standing({ day_limit: 5000, used_today: 1000, left_today: 4000 }));
    expect(period('day')).toHaveTextContent('100 of 500 used');
    client.setQueryData(standingKey(REF), standing({ day_limit: 5000, used_today: 4500, left_today: 500 }));
    expect(await screen.findByText('450 of 500 used')).toBeInTheDocument();
    expect(period('day')).toHaveAttribute('data-state', 'almost');
  });

  it('what stops spending, for the dot on the balance', () => {
    expect(spendStop(standing())).toBeNull();
    expect(spendStop(standing({ switched_off: true }))).toBe('off');
    expect(spendStop(standing({ balance: 0 }))).toBe('empty');
    expect(spendStop(standing({ day_limit: 10, left_today: 0 }))).toBe('day');
    expect(spendStop(standing({ month_limit: 10, left_month: 0 }))).toBe('month');
  });
});

describe('the request for more, decided while the panel is open (Task 29 review)', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('"Request sent" turns back into Ask for more when the live connection says the request was decided', async () => {
    let mine: unknown = {
      id: 3,
      period: 'day',
      amount: 500,
      note: '',
      state: 'waiting',
      decision: null,
      granted: null,
    };
    vi.stubGlobal(
      'fetch',
      vi.fn(
        async () =>
          new Response(JSON.stringify({ waiting: [], mine }), { headers: { 'Content-Type': 'application/json' } }),
      ),
    );
    const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } });
    client.setQueryData(standingKey(REF), standing({ day_limit: 1000, used_today: 1000, left_today: 0 }));
    render(
      <QueryClientProvider client={client}>
        <Panel ref_={REF} close={() => {}} />
      </QueryClientProvider>,
    );
    expect(await screen.findByText('Request sent')).toBeInTheDocument();
    // declined: live.ts hears org_changed for this organization and loads ['org'] again
    mine = { ...(mine as object), state: 'declined', decision: 'decline' };
    await client.invalidateQueries({ queryKey: ['org'] });
    expect(await screen.findByRole('button', { name: 'Ask for more' })).toBeInTheDocument();
    expect(screen.queryByText('Request sent')).toBeNull();
  });
});

describe('the top bar number (Task 35, fix 1)', () => {
  it('is the smallest of what is left today, this month and the balance; the balance with no limit; none for a Viewer', async () => {
    const { spendNow, spendWords } = await import('./credits');
    expect(spendNow(standing({}))).toEqual({ credits: 100_000, by: 'balance' });
    expect(spendWords(spendNow(standing({}))!)).toBe('10,000 credits');
    const day = standing({ day_limit: 5000, left_today: 4000, month_limit: 9000, left_month: 8000 });
    expect(spendNow(day)).toEqual({ credits: 4000, by: 'day' });
    expect(spendWords(spendNow(day)!)).toBe('400 credits left today');
    const month = standing({ day_limit: 5000, left_today: 4000, month_limit: 9000, left_month: 2500 });
    expect(spendWords(spendNow(month)!)).toBe('250 credits left this month');
    expect(spendNow(standing({ balance: 0, day_limit: 5000, left_today: 4000 }))).toEqual({
      credits: 0,
      by: 'balance',
    });
    expect(spendNow(standing({ role: 'viewer' }))).toBeNull();
  });
});
