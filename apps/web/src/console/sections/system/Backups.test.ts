import { describe, expect, it } from 'vitest';
import { sizeFacts, type Sizes } from './Backups';
import { rowsOf } from './Checks';

const GB = 1e9;
const sizes: Sizes = {
  when: 1,
  database_bytes: 2 * GB,
  database_copies: 14,
  files_bytes: 120 * GB,
  files_count: 4212,
  added_30_days: 10 * GB,
  free: 300 * GB,
  total: 1000 * GB,
  months_left: 30,
  space_low: false,
  gone_bytes: 5 * GB,
  gone_count: 40,
  unknown_bytes: 1 * GB,
  unknown_count: 3,
  old_bytes: 2 * GB,
  old_count: 10,
  due_bytes: 2 * GB,
  due_count: 10,
  freed_bytes: 0,
  freed_count: 0,
  prune_error: '',
  gone_since: 1_798_000_000,
};

describe('the backups card', () => {
  it('shows the size, the growth, how long the disk lasts and what the 30-day rule frees', () => {
    const facts = Object.fromEntries(sizeFacts(sizes));
    expect(facts['Files copied']).toBe('120.0 GB · 4,212 files');
    expect(facts['Added in the last 30 days']).toBe('10.0 GB');
    expect(facts['Lasts at this rate']).toBe('About 30.0 months');
    expect(facts['Deleted over 30 days ago']).toContain('2.0 GB · 10 copies: deleting them frees this');
    expect(facts['Files deleted in Studio']).toContain('kept for good');
    expect(Object.fromEntries(sizeFacts({ ...sizes, months_left: null }))['Lasts at this rate']).toBe(
      'Nothing was added in 30 days',
    );
    expect(Object.fromEntries(sizeFacts({ ...sizes, prune_error: 'no copy' }))['Deleted over 30 days ago']).toBe(
      '2.0 GB, kept: no copy',
    );
  });

  it('a restore test that is off is a problem on the checks card', () => {
    const off = rowsOf({ backup: { restore_on: false, restore_test: null } }).find((r) => r.name === 'Restore test');
    expect(off).toMatchObject({ state: 'problem', words: 'Off: no copy has been proven to restore' });
    const on = rowsOf({ backup: { restore_on: true, restore_test: null } }).find((r) => r.name === 'Restore test');
    expect(on).toMatchObject({ state: 'off', words: 'Not run yet' });
  });
});
