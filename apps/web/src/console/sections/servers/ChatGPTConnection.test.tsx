import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, expect, it, vi } from 'vitest';
import { ChatGPTConnection } from './ChatGPTConnection';

afterEach(() => vi.unstubAllGlobals());

it('shows a private device code only until the admin cancels', async () => {
  const user = userEvent.setup();
  vi.stubGlobal(
    'fetch',
    vi.fn(
      async (input: string) =>
        new Response(
          JSON.stringify(
            String(input).endsWith('/login')
              ? { url: 'https://auth.openai.com/codex/device', code: 'TEST-CODE' }
              : { models: [] },
          ),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        ),
    ),
  );
  render(<ChatGPTConnection />);
  await user.click(screen.getByText('Sign in with ChatGPT'));
  expect(await screen.findByText('TEST-CODE')).toBeInTheDocument();
  expect(screen.getByRole('link')).toHaveAttribute('href', 'https://auth.openai.com/codex/device');
  await user.click(screen.getByText('Cancel'));
  expect(screen.queryByText('TEST-CODE')).toBeNull();
});

it('lists available models and prompts for pricing after login', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn(
      async () =>
        new Response(JSON.stringify({ models: ['chatgpt/gpt-test'] }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        }),
    ),
  );
  render(<ChatGPTConnection />);
  expect(await screen.findByText('gpt-test')).toBeInTheDocument();
  expect(screen.getByText(/Set credits per message/)).toBeInTheDocument();
  expect(screen.getByText('Sign out of ChatGPT')).toBeInTheDocument();
});
