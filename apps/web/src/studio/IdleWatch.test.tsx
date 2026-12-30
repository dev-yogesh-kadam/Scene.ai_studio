// Task 36: the warning window of the idle clock (IdleWatch.tsx), on fake timers: it says why and counts down, Stay
// signed in pings the studio and closes it, and the time running out signs out.

import { act, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';
import type { Me } from '@scene/shared/types/api';
import { IdleWatch } from './IdleWatch';
import { keptKey } from './typedText';

const MIN = 60_000;
const USER = {
  id: 3,
  email: 'a@b.c',
  name: 'Ada',
  role: 'user',
  credits: 0,
  created: 0,
  mfa_enabled: 0,
  idle_minutes: 120,
  idle_left: 7200,
} as Me;

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date('2026-12-28T10:00:00Z'));
  localStorage.clear();
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

test('the warning at 1:55, Stay signed in, then the sign-out after two hours with nothing done', async () => {
  const fetch = vi.fn(() =>
    Promise.resolve(new Response('{"ok": true}', { status: 200, headers: { 'content-type': 'application/json' } })),
  );
  vi.stubGlobal('fetch', fetch);
  const out = vi.fn();
  render(
    <MemoryRouter>
      <IdleWatch user={USER} onSignOut={out} />
    </MemoryRouter>,
  );
  await act(() => vi.advanceTimersByTimeAsync(115 * MIN - 1000));
  expect(screen.queryByRole('alertdialog')).toBeNull();
  await act(() => vi.advanceTimersByTimeAsync(1000));
  expect(screen.getByRole('alertdialog')).toHaveTextContent(
    'You’ll be signed out in 5 minutes because you’ve been away.',
  );
  expect(screen.getByTestId('idle-countdown')).toHaveTextContent('Signing out in 5:00');
  await act(() => vi.advanceTimersByTimeAsync(61_000));
  expect(screen.getByTestId('idle-countdown')).toHaveTextContent('Signing out in 3:59');

  fireEvent.click(screen.getByRole('button', { name: 'Stay signed in' }));
  await act(() => vi.advanceTimersByTimeAsync(1000));
  expect(fetch).toHaveBeenCalledWith('/api/auth/active', expect.objectContaining({ method: 'POST' }));
  expect(screen.queryByRole('alertdialog')).toBeNull();
  expect(out).not.toHaveBeenCalled();

  await act(() => vi.advanceTimersByTimeAsync(120 * MIN));
  expect(out).toHaveBeenCalledWith('idle', false);
  expect(fetch).toHaveBeenCalledTimes(1); // the clock never pinged by itself
});

test('a ping refused by the studio signs out', async () => {
  const fetch = vi.fn(() =>
    Promise.resolve(
      new Response('{"detail": "You were signed out after 2 hours away."}', {
        status: 401,
        headers: { 'content-type': 'application/json' },
      }),
    ),
  );
  vi.stubGlobal('fetch', fetch);
  const out = vi.fn();
  render(
    <MemoryRouter>
      <IdleWatch user={USER} onSignOut={out} />
    </MemoryRouter>,
  );
  await act(() => vi.advanceTimersByTimeAsync(116 * MIN));
  fireEvent.click(screen.getByRole('button', { name: 'Stay signed in' }));
  await act(() => vi.advanceTimersByTimeAsync(0));
  expect(fetch).toHaveBeenCalledTimes(1);
  expect(out).toHaveBeenCalledWith('idle', false);
});

test('scrolling done by the page and events sent by a script never count as activity', async () => {
  const fetch = vi.fn(() =>
    Promise.resolve(new Response('{"ok": true}', { status: 200, headers: { 'content-type': 'application/json' } })),
  );
  vi.stubGlobal('fetch', fetch);
  const out = vi.fn();
  const { container } = render(
    <MemoryRouter>
      <div data-testid="chat" style={{ overflow: 'auto', height: 50 }}>
        <div style={{ height: 500 }} />
      </div>
      <IdleWatch user={USER} onSignOut={out} />
    </MemoryRouter>,
  );
  const chat = container.querySelector('[data-testid="chat"]') as HTMLElement;
  for (let minute = 0; minute < 125; minute += 5) {
    await act(() => vi.advanceTimersByTimeAsync(5 * MIN));
    chat.scrollTop += 40; // the agent's reply followed as it is written
    chat.dispatchEvent(new Event('scroll'));
    window.dispatchEvent(new Event('scroll'));
    fireEvent.mouseMove(window, { clientX: minute, clientY: 3 }); // a script's events (not trusted)
    fireEvent.keyDown(window, { key: 'a' });
    fireEvent.wheel(window);
  }
  expect(fetch).not.toHaveBeenCalled();
  expect(out).toHaveBeenCalledWith('idle', false);
});

test('no clock in an admin’s read-only view', async () => {
  const fetch = vi.fn();
  vi.stubGlobal('fetch', fetch);
  const out = vi.fn();
  render(
    <MemoryRouter>
      <IdleWatch user={{ ...USER, idle_minutes: 0 }} onSignOut={out} />
    </MemoryRouter>,
  );
  await act(() => vi.advanceTimersByTimeAsync(5 * 60 * MIN));
  fireEvent.mouseMove(window);
  expect(out).not.toHaveBeenCalled();
  expect(fetch).not.toHaveBeenCalled();
});

test('text put back after signing in says so in one line, and Discard empties the box', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn(() =>
      Promise.resolve(new Response('{"ok": true}', { status: 200, headers: { 'content-type': 'application/json' } })),
    ),
  );
  localStorage.setItem(
    keptKey('/home'),
    JSON.stringify({ user: 3, at: Date.now(), fields: [{ key: 'textarea|Prompt#0', text: 'A fox at dawn' }] }),
  );
  render(
    <MemoryRouter initialEntries={['/home']}>
      <textarea aria-label="Prompt" data-keep-typed="" />
      <IdleWatch user={USER} onSignOut={vi.fn()} />
    </MemoryRouter>,
  );
  expect(screen.queryByText('Your unsent text was put back')).toBeNull();
  await act(async () => {
    await import('./RestoreTyped'); // the part that puts text back loads only when some is kept
  });
  await act(() => vi.advanceTimersByTimeAsync(400));
  const box = screen.getByRole('textbox', { name: 'Prompt' }) as HTMLTextAreaElement;
  expect(box.value).toBe('A fox at dawn');
  expect(screen.getByText('Your unsent text was put back')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Discard' }));
  expect(box.value).toBe('');
  expect(screen.queryByText('Your unsent text was put back')).toBeNull();
  expect(localStorage.getItem(keptKey('/home'))).toBeNull();
  await act(() => vi.advanceTimersByTimeAsync(3000));
  expect(box.value).toBe(''); // not put back again
});
