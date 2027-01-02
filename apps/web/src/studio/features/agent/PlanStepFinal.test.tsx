// Task 63: a plan step's card shows its prompt as the Final prompt (the words the job sends), and MiniMax H3's card says
// that its realism trigger word goes in front of it.

import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { PlanStep, addsReferenceLabels, addsTriggerWord } from './PlanStep';
import type { AgentChat } from './chat';
import type { Run, Step } from './types';

const chat = { patch: () => {}, working: false } as unknown as AgentChat;

function opened(workflow: string) {
  const step = {
    name: 'Asha at the stall',
    prompt: 'the main character walks to the stall',
    open: true,
    settings: { workflow },
  } as Step;
  render(
    <ol>
      <PlanStep chat={chat} run={{ state: 'answered', steps: [step] } as unknown as Run} step={step} />
    </ol>,
  );
}

describe('the final prompt on a plan card', () => {
  it('is labelled Final prompt', () => {
    opened('video/@seedance_2_5');
    expect(screen.getByText('Final prompt')).toBeTruthy();
    expect(screen.queryByText('+ realism trigger word')).toBeNull();
  });

  it("says MiniMax H3's trigger word", () => {
    opened('video/@h3_all_in_one');
    expect(screen.getByText('+ realism trigger word')).toBeTruthy();
    expect(addsTriggerWord({ settings: { workflow: 'video/@fast_h3' } })).toBe(false);
  });
});

describe("MiniMax H3's reference labels", () => {
  const picture = { id: 0, asset: 3, name: 'Asha', slot: 'ref_1', label: 'Reference 1', kind: 'image' };
  it('are said only for H3 with a reference picture', () => {
    const h3 = { settings: { workflow: 'video/@h3_all_in_one' } };
    expect(addsReferenceLabels({ ...h3, uses: [picture] } as unknown as Step)).toBe(true);
    expect(addsReferenceLabels({ ...h3, uses: [{ ...picture, kind: 'audio' }] } as unknown as Step)).toBe(false);
    expect(addsReferenceLabels({ ...h3, uses: [] } as unknown as Step)).toBe(false);
    expect(
      addsReferenceLabels({ settings: { workflow: 'video/@seedance_2_5' }, uses: [picture] } as unknown as Step),
    ).toBe(false);
  });

  it('show beside the trigger word on the card', () => {
    const step = {
      name: 'Asha',
      prompt: 'Asha walks',
      open: true,
      settings: { workflow: 'video/@h3_all_in_one' },
      uses: [picture],
    } as unknown as Step;
    render(
      <ol>
        <PlanStep chat={chat} run={{ state: 'answered', steps: [step] } as unknown as Run} step={step} />
      </ol>,
    );
    expect(screen.getByText('+ realism trigger word')).toBeTruthy();
    expect(screen.getByText('+ H3 adds reference labels')).toBeTruthy();
  });
});
