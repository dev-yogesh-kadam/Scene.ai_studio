// Task 47: the jobs as the live connection tells them, changed only where something is new. A whole message ("jobs")
// is the list; a small one changes one job ("job"), a running job's progress ("job_progress") or the waiting jobs'
// places ("queue"). Every other job keeps its very object, and the list stays the same list when nothing changed, so a
// page drawn from it is drawn again only for what it shows.

import type { LiveMessage } from '@scene/shared/live';
import { mergeList } from '@scene/shared/live/merge';
import type { Job } from '@scene/shared/types/api';

type Gone = { id: string; gone: true };
type Progress = Pick<Job, 'id' | 'step' | 'steps' | 'node' | 'clip' | 'clips' | 'eta_seconds'>;

const same = (a: unknown, b: unknown) => a === b || JSON.stringify(a) === JSON.stringify(b);

/** `job` with `patch` on it: the same object when nothing in the patch differs. */
function patched(job: Job, patch: Partial<Job>): Job {
  for (const [key, value] of Object.entries(patch)) {
    if (!same((job as Record<string, unknown>)[key], value)) return { ...job, ...patch };
  }
  return job;
}

/** Newest first, as the studio lists them (created, then id). */
const before = (a: Job, b: Job) => b.created - a.created || (b.id < a.id ? -1 : b.id > a.id ? 1 : 0);

/** The list after the messages of one batch, in order; `was` itself when none of them changed anything. */
export function applyJobMessages(was: Job[] | undefined, batch: LiveMessage[]): Job[] | undefined {
  let list = was;
  for (const message of batch) {
    if (Array.isArray(message.jobs)) {
      list = mergeList(list, message.jobs as Job[]);
      continue;
    }
    if (!list) continue; // nothing to change yet: the whole list comes first (the connection's first message, or fetched)
    const jobs = Array.isArray(message.job) ? (message.job as (Job | Gone)[]) : [];
    const progress = Array.isArray(message.job_progress) ? (message.job_progress as Progress[]) : [];
    const places =
      message.queue && typeof message.queue === 'object' ? (message.queue as Record<string, number | null>) : null;
    if (!jobs.length && !progress.length && !places) continue;
    let next = list;
    const change = (at: number, job: Job) => {
      if (job === next[at]) return;
      if (next === list) next = [...list];
      next[at] = job;
    };
    for (const one of jobs) {
      const at = next.findIndex((job) => job.id === one.id);
      if ('gone' in one) {
        if (at >= 0) next = next.filter((job) => job.id !== one.id);
        continue;
      }
      if (at >= 0) {
        change(at, same(next[at], one) ? next[at] : one);
        continue;
      }
      if (next === list) next = [...list];
      const place = next.findIndex((job) => before(one, job) < 0);
      next.splice(place < 0 ? next.length : place, 0, one);
    }
    for (const step of progress) {
      const at = next.findIndex((job) => job.id === step.id);
      if (at >= 0) change(at, patched(next[at], step));
    }
    for (const [id, position] of Object.entries(places ?? {})) {
      const at = next.findIndex((job) => job.id === id);
      if (at >= 0 && next[at].status === 'queued') change(at, patched(next[at], { position })); // only a waiting job has a place
    }
    list = next;
  }
  return list;
}
