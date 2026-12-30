import { describe, expect, it } from 'vitest';
import type { Job } from '@scene/shared/types/api';
import { applyJobMessages } from './liveJobs';

const job = (id: string, created: number, more: Partial<Job> = {}): Job =>
  ({
    id,
    name: id,
    status: 'running',
    created,
    step: 0,
    steps: 0,
    node: '',
    clip: 0,
    clips: 0,
    position: null,
    eta_seconds: null,
    ...more,
  }) as Job;

describe('jobs told by the live connection (Task 47)', () => {
  const list = [job('c', 3), job('b', 2, { status: 'queued', position: 2 }), job('a', 1, { status: 'done' })];

  it('a progress step changes that one job; the others keep their objects', () => {
    const next = applyJobMessages(list, [
      { seq: 1, job_progress: [{ id: 'c', step: 42, steps: 100, node: 'Making', clip: 0, clips: 0, eta_seconds: 30 }] },
    ])!;
    expect(next).not.toBe(list);
    expect(next[0]).toMatchObject({ step: 42, steps: 100, node: 'Making', eta_seconds: 30 });
    expect(next[1]).toBe(list[1]);
    expect(next[2]).toBe(list[2]);
  });

  it('the same values change nothing: the very same list', () => {
    const same = applyJobMessages(list, [
      { seq: 1, job_progress: [{ id: 'c', step: 0, steps: 0, node: '', clip: 0, clips: 0, eta_seconds: null }] },
      { seq: 2, queue: { b: 2 } },
    ]);
    expect(same).toBe(list);
  });

  it('one job read again, a new one in its place, one gone; the places of the waiting', () => {
    const next = applyJobMessages(list, [
      { seq: 1, job: [job('c', 3, { status: 'done' }), job('d', 4, { status: 'queued' }), { id: 'a', gone: true }] },
      { seq: 2, queue: { b: 1 } },
    ])!;
    expect(next.map((j) => j.id)).toEqual(['d', 'c', 'b']);
    expect(next[1].status).toBe('done');
    expect(next[2].position).toBe(1);
  });

  it('a whole list replaces, keeping the objects that are the same', () => {
    const next = applyJobMessages(list, [{ seq: 5, jobs: [job('c', 3), job('a', 1, { status: 'done' })] }])!;
    expect(next.map((j) => j.id)).toEqual(['c', 'a']);
    expect(next[0]).toBe(list[0]);
  });

  it('nothing is changed before the whole list is known', () => {
    expect(applyJobMessages(undefined, [{ seq: 1, job_progress: [{ id: 'c', step: 1 }] }])).toBeUndefined();
  });

  it('a place is only for a waiting job', () => {
    expect(applyJobMessages(list, [{ seq: 1, queue: { c: 4 } }])).toBe(list); // c runs
  });
});
