// Task 42: the Stop's summary under the plan, opening to a line per shot; a shot not stopped and a Stop that did not
// reach the studio each have Try again.

import { fireEvent, render, screen } from '@testing-library/react';
import { expect, test, vi } from 'vitest';
import type { AgentChat } from './chat';
import type { Run } from './types';

const stopEverything = vi.fn(() => Promise.resolve());
vi.mock('./stop', async () => {
  const real = await vi.importActual<typeof import('./stop')>('./stop');
  return { ...real, stopEverything: (...args: unknown[]) => stopEverything(...(args as [])) };
});
const { StopFailedLine, StopSummary, stopFailedHere } = await import('./StopSummary');
const { NOT_REACHED } = await import('./stop');

const run = {
  plan: 7,
  state: 'approved',
  steps: [],
  ui: {},
  stop: {
    at: 1,
    plans: [7],
    jobs: [],
    entries: [
      { plan: 7, step: 0, name: 'Harbour', job: 'a', outcome: 'sent', credits: 400 },
      { plan: 7, step: 1, name: 'Pier', job: 'b', outcome: 'not_stopped', credits: 400, reason: 'No answer.' },
      { plan: 7, step: 2, name: 'Gulls', job: null, outcome: 'not_started', credits: 0 },
    ],
    planStates: [{ id: 7, state: 'stopping', returned: 0, pending: true }],
  },
} as unknown as Run;

test('one line under the plan, a line per shot inside, and Try again for the one not stopped', () => {
  const chat = { stopping: false, stopFailed: null } as unknown as AgentChat;
  const { container } = render(<StopSummary chat={chat} run={run} />);
  expect(container.querySelector('summary')?.textContent).toBe(
    "Stopped. 1 shot not started, 1 is still being made and will be charged 40 credits, 1 not stopped. The plan's unused credits come back when it has ended.",
  );
  expect(screen.getByText(/It will be charged \(40 credits\) and go into the Library/)).toBeTruthy();
  expect(screen.getByText(/Not stopped: No answer/)).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
  expect(stopEverything).toHaveBeenCalledWith(chat, { plans: [7], jobs: [] });
});

test("a Stop that didn't reach the studio says so, with Try again", () => {
  stopEverything.mockClear();
  const targets = { plans: [7], jobs: ['r'] };
  const bare = { ...run, stop: undefined } as Run;
  const chat = { stopping: false, stopFailed: { run: bare, text: NOT_REACHED, targets } } as unknown as AgentChat;
  render(<StopSummary chat={chat} run={bare} />);
  expect(screen.getByRole('alert').textContent).toContain("Stop didn't reach Studio. Your shots are still being made.");
  fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
  expect(stopEverything).toHaveBeenCalledWith(chat, targets);
});

test('a failed Stop with no turn to show it under is said above the message box, with Try again', () => {
  stopEverything.mockClear();
  const targets = { plans: [], jobs: ['r'] };
  const chat = { stopping: false, stopFailed: { run: null, text: NOT_REACHED, targets } } as unknown as AgentChat;
  expect(stopFailedHere(chat)).toBe(true);
  render(<StopFailedLine chat={chat} />);
  expect(screen.getByRole('alert').textContent).toContain(NOT_REACHED);
  fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
  expect(stopEverything).toHaveBeenCalledWith(chat, targets);
  const shown = { stopping: false, stopFailed: { run, text: NOT_REACHED, targets } } as unknown as AgentChat;
  expect(stopFailedHere(shown)).toBe(false); // under its turn instead
});
