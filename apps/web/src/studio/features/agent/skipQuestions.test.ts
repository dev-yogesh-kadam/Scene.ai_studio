// Task 38: a question card closed with Skip or Esc ends the asking. The card is marked skipped and the agent is told
// in one message (the server answers it in one line, with no model call); while the agent works it waits its turn.

import { describe, expect, it, vi } from 'vitest';
import type { AgentChat } from './chat';
import type { Run } from './types';

vi.mock('@scene/shared/api/agent', () => ({
  animate: vi.fn(),
  compactSession: vi.fn(),
  getPlan: vi.fn(),
  rateItem: vi.fn(),
  reroll: vi.fn(),
  stopPlan: vi.fn(),
  storyboard: vi.fn(),
  makePlan: vi.fn(),
  startPlan: vi.fn(),
  changeStep: vi.fn(),
}));

const { CARD_SKIPPED, skipQuestions } = await import('./actions');

function chatFor(busy = false) {
  const sent: unknown[] = [];
  const chat = {
    busy,
    sent,
    generating: () => false,
    changed: () => {},
    save: () => Promise.resolve(true),
    patch: (target: Record<string, unknown>, change: Record<string, unknown>) => Object.assign(target, change),
    send: (typed: unknown) => {
      sent.push(typed);
      return Promise.resolve();
    },
  };
  return chat as unknown as AgentChat & { sent: unknown[] };
}

const asking = () =>
  ({ questions: [{ text: 'Where will it run?', options: ['Reels', 'YouTube'] }] }) as unknown as Run;

describe('skipping the question card', () => {
  it('marks the card skipped and tells the agent once', () => {
    const chat = chatFor();
    const run = asking();
    skipQuestions(chat, run);
    expect(run.questionsSkipped).toBe(true);
    expect(chat.sent).toEqual([{ text: CARD_SKIPPED, shown: 'Skipped', ids: [], parts: [{ text: 'Skipped' }] }]);
  });

  it('a single question is skipped the same way', () => {
    const chat = chatFor();
    const run = { question: { text: 'Which look?', options: ['A', 'B'] } } as unknown as Run;
    skipQuestions(chat, run);
    expect(run.question?.skipped).toBe(true);
    expect(chat.sent).toHaveLength(1);
  });

  it('only closes the card while the agent works, and keeps what was queued', () => {
    const chat = chatFor(true);
    const run = asking();
    run.queuedAnswer = { text: 'Retake shot 2', shown: 'Retake shot 2', ids: [], parts: [] };
    skipQuestions(chat, run);
    expect(run.questionsSkipped).toBe(true);
    expect(chat.sent).toEqual([]);
    expect(run.queuedAnswer?.text).toBe('Retake shot 2');
  });
});
