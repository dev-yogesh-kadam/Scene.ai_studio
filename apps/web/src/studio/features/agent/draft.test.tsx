// The reply shown as it is written: a turn's "draft" lines (backend/scene/drafts.py), each the whole reply so far.

import { act, render, screen } from '@testing-library/react';
import { expect, test } from 'vitest';
import { AgentChat } from './chat';
import { LiveTurn } from './LiveTurn';
import { follow, pendingOf } from './turns';

const PLAN = { type: 'plan', reply: 'A dog on the beach.', steps: [], total: 0 };

test('draft lines replace each other, are never rows of the work, and the plan ends the turn', async () => {
  const chat = new AgentChat('main', async () => {});
  const pending = pendingOf(chat, 'turn00000001', { instruction: 'A dog', parts: [], auto: false });
  const seen: (string | undefined)[] = [];
  const end = await follow(chat, pending, async (onLine) => {
    for (const text of ['A dog', 'A dog on the', 'A dog on the beach.']) {
      onLine({ type: 'draft', text });
      seen.push(pending.draft);
    }
    onLine(PLAN);
  });
  expect(seen).toEqual(['A dog', 'A dog on the', 'A dog on the beach.']);
  expect(pending.events).toEqual([]);
  expect(end).toMatchObject({ kind: 'plan', answer: { reply: 'A dog on the beach.' } });
});

test('the turn being answered shows the draft once there is one', () => {
  const chat = new AgentChat('main', async () => {});
  const pending = pendingOf(chat, 'turn00000002', { instruction: 'A dog', parts: [], auto: false });
  const { rerender } = render(<LiveTurn chat={chat} pending={pending} />);
  expect(screen.queryByTestId('draft')).toBeNull();
  act(() => {
    pending.draft = 'A **dog** on the';
    rerender(<LiveTurn chat={chat} pending={{ ...pending }} />);
  });
  expect(screen.getByTestId('draft').textContent).toBe('A dog on the');
});

test('once the reply is being written, the work above it is one quiet row: its steps no longer push the words', () => {
  const chat = new AgentChat('main', async () => {});
  const pending = pendingOf(chat, 'turn00000003', { instruction: 'A dog', parts: [], auto: false });
  pending.events.push({ type: 'activity', id: 'r1', tool: 'book', state: 'done', icon: 'book', text: 'Read the book' });
  const { rerender } = render(<LiveTurn chat={chat} pending={pending} />);
  expect(screen.getByText('Read the book')).toBeInTheDocument();
  act(() => {
    pending.draft = 'A dog on the';
    rerender(<LiveTurn chat={chat} pending={{ ...pending }} />);
  });
  expect(screen.queryByText('Read the book')).toBeNull();
  expect(screen.getByText('Working')).toBeInTheDocument();
  expect(screen.getByTestId('draft').textContent).toBe('A dog on the');
});

test('an empty draft (the answer sent back to be fixed) takes the old reply away and the work shows again', () => {
  const chat = new AgentChat('main', async () => {});
  const pending = pendingOf(chat, 'turn00000004', { instruction: 'A dog', parts: [], auto: false });
  pending.events.push({ type: 'activity', id: 'r1', tool: 'find', state: 'running', icon: 'search', text: 'Finding a workflow' });
  pending.draft = 'Two shots of the beach';
  const { rerender } = render(<LiveTurn chat={chat} pending={pending} />);
  expect(screen.getAllByText('Finding a workflow')).toHaveLength(1); // only as the word under the dots, not as a row
  void follow(chat, pending, async (onLine) => onLine({ type: 'draft', text: '' }));
  act(() => rerender(<LiveTurn chat={chat} pending={{ ...pending }} />));
  expect(pending.draft).toBe('');
  expect(screen.queryByTestId('draft')).toBeNull();
  expect(screen.getAllByText('Finding a workflow')).toHaveLength(2); // its row is back
});
