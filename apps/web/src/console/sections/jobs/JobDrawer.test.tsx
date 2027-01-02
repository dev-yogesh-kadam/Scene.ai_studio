// Task 63: the console's job card shows the person's prompt and the final prompt the job sent (a prompt typed in the
// direct generator), or only the final prompt (an agent's job): from settings.prompt, never "the first long value".
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { MemoryRouter } from 'react-router';
import { ConsoleProvider, type ConsoleUser } from '../shared/context';
import { JobDrawer } from './JobDrawer';

const ADMIN: ConsoleUser = { id: 1, name: 'Ada', email: 'ada@example.com', role: 'admin', studio: { port: 8080 } };
const JOB = {
  id: 'abc123',
  name: 'Fox',
  user_name: 'Ada',
  user_email: 'ada@example.com',
  status: 'done',
  cost: 20,
  workflow: 'image/@nano_banana_pro',
  created: 1,
  started: 2,
  finished: 3,
  items: [],
};

function show(settings: Record<string, unknown>) {
  vi.stubGlobal(
    'fetch',
    vi.fn(
      async () =>
        new Response(JSON.stringify({ ...JOB, settings }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        }),
    ),
  );
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <ConsoleProvider user={ADMIN}>
          <JobDrawer id="abc123" onClose={() => {}} />
        </ConsoleProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

/** The section with this title (its h3) on the card. */
const section = (title: string) => screen.getByRole('heading', { name: title }).parentElement as HTMLElement;

afterEach(() => vi.unstubAllGlobals());

describe('the job card prompt', () => {
  it('a generator job shows Prompt, then Final prompt', async () => {
    const final = 'Studio photograph of a red fox beside a neon sign that reads "OPEN LATE".';
    show({ prompt: final, final_prompt: final, user_prompt: 'fox, sign "OPEN LATE"', values: { '2:value': final } });
    await waitFor(() => expect(screen.getByText('Final prompt')).toBeTruthy());
    expect(within(section('Prompt')).getByText('fox, sign "OPEN LATE"')).toBeTruthy();
    expect(within(section('Final prompt')).getByText(final)).toBeTruthy();
    const titles = screen
      .getAllByRole('heading')
      .map((n) => n.textContent)
      .filter((n) => /prompt/i.test(n || ''));
    expect(titles).toEqual(['Prompt', 'Final prompt']);
    expect(screen.queryByText('Setting 2:value')).toBeNull(); // the prompt is not listed again under Options
  });

  it('an agent job shows only its final prompt, even a short one', async () => {
    show({
      prompt: 'A fox.',
      values: { '2:value': 'A fox.', '9:value': 'a long setting that is not the prompt at all' },
    });
    await waitFor(() => expect(screen.getByText('Final prompt')).toBeTruthy());
    expect(screen.queryByText(/^Prompt$/)).toBeNull();
    expect(within(section('Final prompt')).getByText('A fox.')).toBeTruthy();
  });

  it('says when the words went as typed', async () => {
    const note = 'Sent as typed: the final prompt could not be written.';
    show({ prompt: 'a fox', final_prompt: 'a fox', user_prompt: 'a fox', final_prompt_note: note });
    await waitFor(() => expect(within(section('Final prompt')).getByText(note)).toBeTruthy());
    expect(within(section('Prompt')).getByText('a fox')).toBeTruthy();
  });
});
