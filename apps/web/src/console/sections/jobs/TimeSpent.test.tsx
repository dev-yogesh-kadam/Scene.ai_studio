import { render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { TimeSpentView, took, type TimeSpent } from './TimeSpent';

// Task 56: the job panel's "Where the time went".
const NORMAL: TimeSpent = {
  running: false,
  total: 40,
  recorded: 38,
  rows: [
    { step: 'Waiting in the queue', start: 0, end: 5, seconds: 5 },
    { step: 'Preparing', start: 5, end: 6, seconds: 1 },
    { step: 'Not recorded', start: 6, end: 8, seconds: 2, gap: true },
    { step: 'Provider making', start: 8, end: 37, seconds: 29, longest: true },
    { step: 'Download', start: 37, end: 40, seconds: 3 },
  ],
  background: [{ step: 'Thumbnail', start: 40, end: 41, seconds: 1 }],
};
const view = (time: TimeSpent | null, usual: Record<string, number> = {}) =>
  render(
    <TimeSpentView
      time={time}
      usual={usual}
      started={time ? 5 : 1000}
      created={time ? 0 : 990}
      finished={time ? 40 : 1060}
      recordedFrom={1798500000}
    />,
  );

describe('Where the time went', () => {
  it('shows a row per step with its length, the gap as Not recorded, the longest marked and the total', () => {
    view(NORMAL, { 'Provider making': 25 });
    const rows = screen.getAllByTestId('time-row');
    expect(rows.map((r) => r.textContent)).toEqual([
      'Waiting in the queue5.0 s',
      'Preparing1.0 s',
      'Not recorded2.0 s',
      'Provider makinglongest29 susually 25 s',
      'Download3.0 s',
      'Thumbnail1.0 s',
    ]);
    expect(within(screen.getByTestId('time-spent')).getByText('Total')).toBeTruthy();
    expect(screen.getByText('40 s')).toBeTruthy();
  });

  it('says where a failed job stopped and why a try was made again', () => {
    view({
      ...NORMAL,
      rows: [
        { step: 'Provider', start: 0, end: 10, seconds: 10, outcome: 'failed', said: 'The render broke.' },
        { step: 'Preparing', start: 10, end: 11, seconds: 1, try: 2, why: 'Tried again after: The render broke.' },
      ],
      background: [],
    });
    const rows = screen.getAllByTestId('time-row');
    expect(rows[0].textContent).toContain('failed here');
    expect(rows[1].textContent).toContain('Preparing · try 2');
    expect(rows[1].textContent).toContain('Tried again after');
  });

  it('shows an older job its two times and since when steps are recorded, guessing nothing', () => {
    view(null);
    const older = screen.getByTestId('time-older');
    expect(older.textContent).toContain('Waited in queue: 10 s');
    expect(older.textContent).toContain('Time to make: 60 s');
    expect(older.textContent).toContain('Steps are recorded from');
    expect(screen.queryAllByTestId('time-row')).toHaveLength(0);
  });

  it('says lengths in tenths under ten seconds', () => {
    expect(took(0.25)).toBe('0.3 s');
    expect(took(42)).toBe('42 s');
    expect(took(null)).toBe('');
  });
});
