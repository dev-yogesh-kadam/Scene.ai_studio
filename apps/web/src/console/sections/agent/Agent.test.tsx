// Task 37E: the Agent section's Skills tab is its fifth, and an admin's only (staff "skill-quality").
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { MemoryRouter } from 'react-router';
import { ConsoleProvider, type ConsoleUser } from '../shared/context';
import Agent from './Agent';

const ADMIN: ConsoleUser = { id: 1, name: 'Ada', email: 'ada@example.com', role: 'admin', studio: { port: 8080 } };
const SUPPORT: ConsoleUser = { ...ADMIN, id: 2, role: 'support', areas: ['agent', 'sessions', 'skill-quality'] };

function show(user: ConsoleUser) {
  const asked: string[] = [];
  vi.stubGlobal(
    'fetch',
    vi.fn((input: string) => {
      asked.push(String(input));
      return new Promise<Response>(() => {}); // never answers: the tabs are what is looked at
    }),
  );
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={['/agent']}>
        <ConsoleProvider user={user}>
          <Agent />
        </ConsoleProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return asked;
}

afterEach(() => vi.unstubAllGlobals());

describe('Agent section tabs', () => {
  it('gives an admin five tabs, Skills last, and Skills asks for the skills report', async () => {
    const asked = show(ADMIN);
    const tabs = screen.getByTestId('section-tabs');
    const names = Array.from(tabs.querySelectorAll('button')).map((b) => b.textContent);
    expect(names).toEqual(['Overview', 'Sessions', 'Runs', 'Settings', 'Skills']);
    await userEvent.click(screen.getByRole('button', { name: 'Skills' }));
    expect(asked.some((url) => url.includes('/api/admin/skill-quality'))).toBe(true);
  });

  it('never shows Skills to another role, even one whose areas name it', () => {
    show(SUPPORT);
    const tabs = screen.getByTestId('section-tabs');
    const names = Array.from(tabs.querySelectorAll('button')).map((b) => b.textContent);
    expect(names).not.toContain('Skills');
  });
});

describe('Agent settings: Context (Task 39B)', () => {
  it('shows the ceiling and the stage-end floor and saves them', async () => {
    const sent: { url: string; body?: string }[] = [];
    const report = {
      days: 7,
      totals: {},
      by_model: [],
      by_purpose: [],
      runs: [],
      models: [],
      roles: {},
      configured: {},
      langfuse: null,
      context: { ceiling: 120000, stage_floor: 60000 },
    };
    vi.stubGlobal(
      'fetch',
      vi.fn((input: string, init?: RequestInit) => {
        sent.push({ url: String(input), body: init?.body as string | undefined });
        const body = String(input).includes('/api/admin/agent/context')
          ? { context: { ceiling: 150000, stage_floor: 60000 } }
          : report;
        return Promise.resolve(
          new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } }),
        );
      }),
    );
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter initialEntries={['/agent?tab=settings']}>
          <ConsoleProvider user={ADMIN}>
            <Agent />
          </ConsoleProvider>
        </MemoryRouter>
      </QueryClientProvider>,
    );
    const ceiling = (await screen.findByLabelText('Ceiling (tokens)')) as HTMLInputElement;
    expect(ceiling.value).toBe('120000');
    expect((screen.getByLabelText('Stage-end floor (tokens)') as HTMLInputElement).value).toBe('60000');
    await userEvent.clear(ceiling);
    await userEvent.type(ceiling, '150000');
    const saves = screen.getAllByRole('button', { name: 'Save' });
    await userEvent.click(saves[saves.length - 1]);
    const put = sent.find((s) => s.url.includes('/api/admin/agent/context'));
    expect(put && JSON.parse(put.body || '{}')).toEqual({ ceiling: 150000, stage_floor: 60000 });
  });
});
