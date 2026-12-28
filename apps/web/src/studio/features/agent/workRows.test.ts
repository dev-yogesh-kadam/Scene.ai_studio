import { describe, expect, it } from 'vitest';
import type { Activity } from './types';
import { MAX_ROWS, busyStep, capped, stopRunning, upsert } from './workRows';

const step = (id: string, state: Activity['state'], text: string, tool = 'look'): Activity => ({
  type: 'activity',
  id,
  tool,
  state,
  text,
  icon: 'look',
});

describe('the rows of a turn as they arrive', () => {
  it('updates a step in place by its id, keeping its place', () => {
    const rows: Activity[] = [];
    upsert(rows, step('s1', 'running', 'Looking at it'));
    upsert(rows, step('s2', 'running', 'Writing the pages of alibaug', 'page_build'));
    upsert(rows, step('s1', 'done', 'Looked at “Maya”'));
    expect(rows.map((r) => [r.id, r.state, r.text])).toEqual([
      ['s1', 'done', 'Looked at “Maya”'],
      ['s2', 'running', 'Writing the pages of alibaug'],
    ]);
  });

  it('shows each row once when a refresh sends the turn again from its start', () => {
    const lines = [step('s1', 'running', 'a'), step('s1', 'done', 'A'), step('s2', 'running', 'b')];
    const first: Activity[] = [];
    for (const line of lines) upsert(first, line);
    const again: Activity[] = [];
    for (const line of lines) upsert(again, line);
    expect(again).toEqual(first);
    expect(again).toHaveLength(2);
  });

  it('takes away a row that is gone, and adds rows with no id as they come (old conversations)', () => {
    const rows: Activity[] = [];
    upsert(rows, step('t1', 'running', 'Thinking', 'thinking'));
    upsert(rows, { type: 'activity', id: 't1', gone: true });
    upsert(rows, { type: 'activity', icon: 'book', text: 'Opened NeuralCore: 1 entry' });
    upsert(rows, { type: 'activity', icon: 'book', text: 'Opened NeuralCore: 1 entry' });
    expect(rows).toHaveLength(2);
    expect(rows[0].id).toBeUndefined();
  });

  it('leaves no row running once the turn ended', () => {
    const rows = stopRunning([step('s1', 'running', 'a'), step('s2', 'done', 'b')]);
    expect(rows.map((r) => r.state)).toEqual(['stopped', 'done']);
  });

  it('keeps at most MAX_ROWS rows and says how many earlier ones are not shown', () => {
    const rows = Array.from({ length: MAX_ROWS + 3 }, (_, n) => step(`s${n}`, 'done', `row ${n}`));
    const shown = capped(rows);
    expect(shown).toHaveLength(MAX_ROWS);
    expect(shown[0].text).toBe('4 earlier steps are not shown');
    expect(shown[shown.length - 1].text).toBe(`row ${MAX_ROWS + 2}`);
  });

  it('names the step running now, never the model thinking', () => {
    expect(
      busyStep([step('s1', 'running', 'Rendering the motion film'), step('t1', 'running', 'Thinking', 'thinking')])
        ?.text,
    ).toBe('Rendering the motion film');
    expect(busyStep([step('t1', 'running', 'Thinking', 'thinking')])).toBeNull();
  });

  it('puts the "earlier steps" row first, once, and takes a short Thinking spell away when the turn ends', () => {
    const rows: Activity[] = [step('s1', 'done', 'a')];
    upsert(rows, { type: 'activity', id: 'left', state: 'done', text: '3 earlier steps are not shown' });
    upsert(rows, { type: 'activity', id: 'left', state: 'done', text: '4 earlier steps are not shown' });
    expect(rows.map((r) => r.id)).toEqual(['left', 's1']);
    expect(
      capped([step('s1', 'done', 'a'), { type: 'activity', id: 'left', text: '1 earlier step is not shown' }])[0].id,
    ).toBe('left');
    expect(
      stopRunning([step('t1', 'running', 'Thinking', 'thinking'), step('s1', 'running', 'a')]).map((r) => r.id),
    ).toEqual(['s1']);
  });
});
