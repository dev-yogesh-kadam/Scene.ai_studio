// Task 41 review: motion graphics' price. A failed price shows its reason and Try again (no number); a double click on
// Render sends one render, for the price shown.

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { MotionTemplate } from '@scene/shared/api/make';
import { MotionForm } from './MotionForm';

const TEMPLATE: MotionTemplate = {
  id: 'title_card',
  title: 'Title card',
  description: 'Words on their own.',
  fields: [{ id: 'title', label: 'Title', default: 'Chapter one' }],
};

type Call = { url: string; body: Record<string, unknown> };

function studio(answer: (url: string, n: number) => Response | Promise<Response>) {
  const calls: Call[] = [];
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init: RequestInit = {}) => {
      calls.push({ url, body: init.body ? (JSON.parse(String(init.body)) as Record<string, unknown>) : {} });
      return answer(url, calls.filter((c) => c.url === url).length);
    }),
  );
  return calls;
}

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });

function show() {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MotionForm template={TEMPLATE} source={null} project={7} onBack={() => {}} />
    </QueryClientProvider>,
  );
}

afterEach(() => vi.unstubAllGlobals());

describe('MotionForm', () => {
  it('a failed price shows the reason and Try again, and Try again asks once more', async () => {
    const calls = studio((url, n) =>
      url.endsWith('/estimate') && n === 1 ? json({ detail: 'Pricing is down.' }, 503) : json({ credits: 50 }),
    );
    show();
    const failed = await screen.findByTestId('motion-price-failed');
    expect(failed).toHaveTextContent('Pricing is down.');
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    await waitFor(() => expect(calls.filter((c) => c.url.endsWith('/estimate'))).toHaveLength(2));
    await waitFor(() => expect(screen.queryByTestId('motion-price-failed')).toBeNull());
    expect(screen.getByRole('button', { name: /Render/ })).toHaveTextContent('5 cr');
  });

  it('a double click on Render sends one render, for the price shown', async () => {
    let finish: (r: Response) => void = () => {};
    const calls = studio((url) =>
      url.endsWith('/estimate')
        ? json({ credits: 50 })
        : new Promise<Response>((r) => (finish = r)),
    );
    show();
    const button = screen.getByRole('button', { name: /Render/ });
    await waitFor(() => expect(button).toHaveTextContent('5 cr'));
    await waitFor(() => expect(button.querySelector('.cost')?.getAttribute('style') ?? '').not.toContain('opacity'));
    act(() => {
      fireEvent.click(button);
      fireEvent.click(button);
    });
    await waitFor(() => expect(calls.filter((c) => c.url.endsWith('/motion/render'))).toHaveLength(1));
    const sent = calls.find((c) => c.url.endsWith('/motion/render'))!.body;
    expect(sent.max_credits).toBe(50);
    expect(String(sent.submission)).toMatch(/^[A-Za-z0-9-]{8,64}$/);
    await act(async () => finish(json({ job: 'j1', name: 'Chapter one', credits: 50 })));
    expect(await screen.findByText('Rendering. It will appear on the canvas.')).toBeInTheDocument();
    expect(calls.filter((c) => c.url.endsWith('/motion/render'))).toHaveLength(1);
  });

  it('Render pressed while pricing, then the settings change: nothing is sent, and it says so', async () => {
    const calls = studio((url) =>
      url.endsWith('/estimate') ? new Promise<Response>(() => {}) : json({ job: 'j1', name: 'x', credits: 50 }),
    );
    show();
    await waitFor(() => expect(calls.filter((c) => c.url.endsWith('/estimate'))).toHaveLength(1));
    fireEvent.click(screen.getByRole('button', { name: /Render/ })); // waits for the price
    fireEvent.change(screen.getByDisplayValue('Chapter one'), { target: { value: 'Chapter two' } });
    expect(await screen.findByText('Settings changed while pricing: press Render again.')).toBeInTheDocument();
    expect(calls.filter((c) => c.url.endsWith('/motion/render'))).toHaveLength(0);
  });
});
