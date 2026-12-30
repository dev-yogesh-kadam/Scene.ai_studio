// Task 37C: New skill writes a skill on the Skills page (name, command, "Use when", steps); Edit changes its steps too.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, test, vi } from 'vitest';
import { USE_STEP_NOTE, WriteDialog, type MySkill } from './MySkills';

function sent() {
  const calls: { url: string; method: string; body: unknown }[] = [];
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init: RequestInit = {}) => {
      calls.push({
        url: String(url),
        method: init.method || 'GET',
        body: init.body ? JSON.parse(String(init.body)) : null,
      });
      return new Response(JSON.stringify({ skill: {} }), { headers: { 'Content-Type': 'application/json' } });
    }),
  );
  return calls;
}

function show(skill?: MySkill) {
  const onClose = vi.fn();
  render(
    <QueryClientProvider client={new QueryClient()}>
      <WriteDialog skill={skill} onClose={onClose} />
    </QueryClientProvider>,
  );
  return onClose;
}

// jsdom has no modal dialogs: open and close as a browser would
HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) {
  this.setAttribute('open', '');
};
HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) {
  this.removeAttribute('open');
};

afterEach(() => vi.unstubAllGlobals());

test('a new skill is written with its name, command from the name, Use when and steps', async () => {
  const calls = sent();
  const onClose = show();
  expect(screen.getByText(USE_STEP_NOTE, { exact: false })).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'My Kite Reel!' } });
  expect(screen.getByLabelText(/^Command/)).toHaveValue('kite-reel');
  fireEvent.change(screen.getByLabelText('Use when'), { target: { value: 'Use when I ask for kites.' } });
  fireEvent.change(screen.getByLabelText('Steps'), { target: { value: '1. Plan two shots.' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save' }));
  await waitFor(() => expect(onClose).toHaveBeenCalled());
  expect(calls[0]).toEqual({
    url: '/api/skills/mine/new',
    method: 'POST',
    body: { title: 'My Kite Reel!', slug: 'kite-reel', desc: 'Use when I ask for kites.', text: '1. Plan two shots.' },
  });
});

test('editing one of my skills changes its steps too, and keeps its command', async () => {
  const calls = sent();
  const onClose = show({
    id: 'my-reel',
    row: 7,
    title: 'Reel',
    desc: 'd',
    version: '1',
    status: 'private',
    admin_note: '',
    blocked: false,
    source: '',
    published_id: '',
    left_out: [],
    scripts: false,
    text: '1. Old.',
    mine: true,
  });
  fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Reel two' } });
  expect(screen.getByLabelText(/^Command/)).toHaveValue('reel');
  fireEvent.change(screen.getByLabelText('Steps'), { target: { value: '1. New.' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save' }));
  await waitFor(() => expect(onClose).toHaveBeenCalled());
  expect(calls[0]).toMatchObject({
    url: '/api/skills/mine/7',
    method: 'PATCH',
    body: { title: 'Reel two', slug: 'reel', text: '1. New.' },
  });
});
