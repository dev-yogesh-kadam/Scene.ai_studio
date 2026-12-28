// The rows of the agent's work as they arrive (backend/scene/steps.py): a row with an id is sent again whenever it
// changes, and updated in place here, so it is shown once and keeps its place. A row with no id (a thought, or a
// row of an old conversation) is added as it comes.

import type { Activity } from './types';

export const MAX_ROWS = 500; // rows a turn shows; the studio keeps no more either

/** One line of a turn's work, put into `rows` (changed in place): its row updated, added, or taken away. */
export function upsert(rows: Activity[], event: Activity) {
  if (!event.id) {
    rows.push(event);
    return;
  }
  const at = rows.findIndex((r) => r.id === event.id);
  if (event.gone) {
    if (at >= 0) rows.splice(at, 1);
    return;
  }
  if (at >= 0) rows[at] = { ...rows[at], ...event };
  else if (event.id === 'left')
    rows.unshift(event); // "N earlier steps are not shown" always heads the list
  else rows.push(event);
}

/** The turn ended (Stop, an error, a restart): no row may spin for ever. A short Thinking spell is taken away, as the
 *  studio would have. */
export function stopRunning(rows: Activity[]) {
  return rows
    .filter((r) => !(r.state === 'running' && r.tool === 'thinking'))
    .map((r): Activity => (r.state === 'running' ? { ...r, state: 'stopped' } : r));
}

/** At most MAX_ROWS rows: the first then says how many earlier ones are not shown. */
export function capped(rows: Activity[]): Activity[] {
  const head = rows.find((r) => r.id === 'left') || null;
  const others = head ? rows.filter((r) => r.id !== 'left') : rows; // one "left" row at most, and first
  if (others.length + (head ? 1 : 0) <= MAX_ROWS) return head ? [head, ...others] : rows;
  const before = Number(head?.text?.match(/^\d+/)?.[0] || 0);
  const kept = others.slice(others.length - (MAX_ROWS - 1));
  const left = before + others.length - kept.length;
  const words = `${left} earlier step${left === 1 ? ' is' : 's are'} not shown`;
  return [{ type: 'activity', id: 'left', tool: 'left_out', state: 'done', icon: 'skip', text: words }, ...kept];
}

/** The step running now that is not the model thinking: its words are what the agent is doing. */
export function busyStep(rows: Activity[]) {
  for (let i = rows.length - 1; i >= 0; i--) {
    const r = rows[i];
    if (r.type === 'activity' && r.state === 'running' && r.tool !== 'thinking') return r;
  }
  return null;
}
