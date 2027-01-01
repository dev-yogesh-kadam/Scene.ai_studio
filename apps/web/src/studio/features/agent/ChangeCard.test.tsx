// Task 52A: Change and Fix this open the message box with the shot attached (no form); the plan card says Stays,
// Changes and How before Generate, and the later shots that start from this one, none ticked; a ticked one is only a
// line put in the box after Generate, never made by itself.

import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { CHANGE_WORDS, ChangeLines, laterLine, offerLater, startChange } from './ChangeCard';
import type { AgentChat } from './chat';
import type { Change, Run } from './types';

const CHANGE: Change = {
  item: 812,
  name: 'Market run',
  way: 3,
  stays: 'face, camera, length',
  changes: 'jacket to red',
  how: 'a new still, then the clip · 24 credits · about 20 s + about 2 min',
  warn: 'The movement may differ a little.',
  alt: 'The clip edited by words would be 40 credits.',
  later: [
    { id: 900, name: 'Crate jump' },
    { id: 901, name: 'Hiding' },
  ],
};

function boxed() {
  const said: string[] = [];
  const box = {
    text: '',
    items: [] as number[],
    setText(text: string) {
      box.text = text;
      box.items = [];
      said.push(text);
    },
    attach(item: { id: number }) {
      box.items.push(item.id);
    },
    focus() {},
  };
  return box;
}

describe('a change of one shot', () => {
  it('opens the box with the shot attached, and the fault for Fix this', () => {
    const box = boxed();
    const chat = { box } as unknown as AgentChat;
    startChange(chat, { id: 812, name: 'Market run', kind: 'video' });
    expect(box.text).toBe(CHANGE_WORDS);
    expect(box.items).toEqual([812]);
    startChange(chat, { id: 812, name: 'Market run', kind: 'video' }, 'Her jacket is blue, not red.');
    expect(box.text).toBe(`${CHANGE_WORDS}fix this: Her jacket is blue, not red. `);
    expect(box.items).toEqual([812]);
  });

  it('says Stays, Changes and How, and offers the later shots with none ticked', () => {
    const ui: Run['ui'] = {};
    const chat = { patch: (target: object, fields: object) => Object.assign(target, fields) } as unknown as AgentChat;
    const run = { changes: [CHANGE], ui, state: 'proposed', steps: [] } as unknown as Run;
    render(<ChangeLines chat={chat} run={run} />);
    expect(screen.getByText('face, camera, length')).toBeTruthy();
    expect(screen.getByText('jacket to red')).toBeTruthy();
    expect(screen.getByText(CHANGE.how)).toBeTruthy();
    expect(screen.getByText(CHANGE.warn)).toBeTruthy();
    expect(screen.getByText(/Crate jump and Hiding start from this one/)).toBeTruthy();
    const boxes = screen.getAllByRole('checkbox') as HTMLInputElement[];
    expect(boxes.map((b) => b.checked)).toEqual([false, false]);
    expect(laterLine(run)).toBe('');
    fireEvent.click(boxes[1]);
    expect(ui.later).toEqual([901]);
    expect(laterLine(run)).toBe('Make Hiding again so it starts from the new take of Market run.');
  });

  it('puts the ticked later shots in the box only once the plan was approved', () => {
    const box = boxed();
    const chat = { box } as unknown as AgentChat;
    const run = { changes: [CHANGE], ui: { later: [900, 901] }, state: 'proposed', steps: [] } as unknown as Run;
    offerLater(chat, run);
    expect(box.text).toBe('');
    run.state = 'approved';
    offerLater(chat, run);
    expect(box.text).toBe('Make Crate jump, Hiding again so they start from the new take of Market run.');
  });

  it('shows nothing for a plan that changes no shot', () => {
    const { container } = render(<ChangeLines chat={{} as AgentChat} run={{ ui: {}, steps: [] } as unknown as Run} />);
    expect(container.innerHTML).toBe('');
  });
});
