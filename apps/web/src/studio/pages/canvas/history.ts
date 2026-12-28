// Undo and redo on the canvas (Ctrl+Z, Ctrl+Shift+Z, Ctrl+Y): this window's own changes to the marks (marks.ts), never
// someone else's and never a library item. A step is what one change did to each text, stroke or free place it touched
// (its value before and after). Undone, each goes back to what it was, but only if it is still as this window left it:
// a text someone else has changed since is left as theirs. Pure, so it is tested on its own (history.test.ts).

import { canonical, type Marks } from './marks';

type Part = 'free' | 'items';
export type Change = { part: Part; key: string; before: unknown; after: unknown };
export type Step = Change[];
export type History = { past: Step[]; future: Step[] };

export const LIMIT = 100; // steps kept (at least 50)

const same = (a: unknown, b: unknown) => canonical(a) === canonical(b);

/** What changed from `a` to `b`, object by object. */
export function diff(a: Marks, b: Marks): Step {
  const step: Step = [];
  for (const part of ['free', 'items'] as Part[]) {
    const was = a[part] as Record<string, unknown>;
    const now = b[part] as Record<string, unknown>;
    if (was === now) continue; // untouched: nothing to read
    for (const key of new Set([...Object.keys(was), ...Object.keys(now)]))
      if (was[key] !== now[key] && !same(was[key], now[key]))
        step.push({ part, key, before: was[key], after: now[key] });
  }
  return step;
}

export const emptyHistory = (): History => ({ past: [], future: [] });

/** A change made in this window: undoable, and nothing to redo any more. */
export function record(history: History, step: Step): History {
  if (!step.length) return history;
  return { past: [...history.past, step].slice(-LIMIT), future: [] };
}

function applyStep(marks: Marks, step: Step, back: boolean) {
  const next: Marks = { free: { ...marks.free }, items: { ...marks.items } };
  let done = false;
  for (const c of step) {
    const part = next[c.part] as Record<string, unknown>;
    const from = back ? c.after : c.before;
    const to = back ? c.before : c.after;
    if (!same(part[c.key], from)) continue; // changed since by someone else: theirs stays
    if (to === undefined) delete part[c.key];
    else part[c.key] = to;
    done = true;
  }
  return done ? next : null;
}

/** The marks with the last step undone (or redone), and the history after it; null when there is nothing to do. Steps
 *  that change nothing any more (all of it changed by someone else since) are skipped. */
export function undo(history: History, marks: Marks) {
  const past = [...history.past];
  while (past.length) {
    const step = past.pop()!;
    const next = applyStep(marks, step, true);
    if (next) return { marks: next, history: { past, future: [...history.future, step] } };
  }
  return null;
}

export function redo(history: History, marks: Marks) {
  const future = [...history.future];
  while (future.length) {
    const step = future.pop()!;
    const next = applyStep(marks, step, false);
    if (next) return { marks: next, history: { past: [...history.past, step], future } };
  }
  return null;
}
