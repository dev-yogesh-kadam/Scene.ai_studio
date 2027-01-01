// Task 51B: the plan card shows Draft, Standard or Final beside its title; each step's why is one short line under the
// closed step (at most 90 characters, the whole line opened); an empty why stays empty.

import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { PlanStep, WHY_CLOSED, whyShort } from './PlanStep';
import { makingLabel } from './PlanView';
import type { AgentChat } from './chat';
import type { Run, Step } from './types';

const LONG =
  'MiniMax H3 for the moving camera; starts on the approved still of Asha; reuses the market location from shot 2 and its light';

describe('why on the closed step', () => {
  it('is cut at a word to at most 90 characters, and empty stays empty', () => {
    const short = whyShort(LONG);
    expect(short.length).toBeLessThanOrEqual(WHY_CLOSED);
    expect(short.endsWith('…')).toBe(true);
    expect(LONG.startsWith(short.slice(0, -1))).toBe(true);
    expect(whyShort('MiniMax H3: the moving camera')).toBe('MiniMax H3: the moving camera');
    expect(whyShort('')).toBe('');
    expect(whyShort(undefined)).toBe('');
  });

  it('shows under a closed step, and not twice when it is opened', () => {
    const chat = { patch: () => {}, working: false } as unknown as AgentChat;
    const step = { name: 'Asha at the stall', prompt: 'Asha walks', why: LONG, open: false } as unknown as Step;
    const run = { state: 'answered', steps: [step] } as unknown as Run;
    const { rerender } = render(
      <ol>
        <PlanStep chat={chat} run={run} step={step} />
      </ol>,
    );
    expect(screen.getByText(whyShort(LONG))).toBeTruthy();
    expect(screen.queryByText(LONG)).toBeNull();
    const opened = { ...step, open: true } as Step;
    rerender(
      <ol>
        <PlanStep chat={chat} run={{ ...run, steps: [opened] } as Run} step={opened} />
      </ol>,
    );
    expect(screen.getByText(LONG)).toBeTruthy();
    expect(screen.queryByText(whyShort(LONG))).toBeNull();
  });
});

describe('the choice on the plan card', () => {
  it('names Draft, Standard or Final', () => {
    expect(makingLabel('draft')).toBe('Draft');
    expect(makingLabel('final')).toBe('Final');
    expect(makingLabel('standard')).toBe('Standard');
    expect(makingLabel('other')).toBe('');
  });
});
