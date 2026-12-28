// Continue on Home (Task 25, I4): up to three places to pick up, from what the studio already tells the page: the
// projects (and their modules), the agent's saved plans (GET /api/agent/plans) and the jobs (GET /api/jobs, kept live).
// First what waits for the person's approval, then what is rendering, then the canvas they worked in last.

import type { Job, ProjectRow } from '@scene/shared/types/api';
import { placePath } from '../../place';

/** A plan as GET /api/agent/plans lists it (plans.py, shown): only what Continue reads. */
export type PlanRow = {
  id: number;
  state: string;
  tab: string;
  name: string;
  created: number;
  project_id: number | null;
  steps: { made?: number | null; skipped?: boolean; job?: string | null }[];
};

export type Card = {
  key: string;
  place: ProjectRow;
  where: string;
  state: string;
  kind: 'review' | 'rendering' | 'last';
  /** 0..1 for a progress line */
  progress?: number;
  action: 'Review' | 'Open';
  to: string;
};

/** A plan still waiting after this long is left behind, not shown as waiting. */
export const WAITING_DAYS = 7;
export const MOST = 3;
const ACTIVE = ['queued', 'running'];

/** "The Birthday › Module 1": a project's own canvas, or a module of one. */
export function whereOf(row: ProjectRow) {
  return row.parent_id
    ? `${row.parent_name || 'Project'} › ${row.name}`
    : `${row.name} › ${row.canvas_name || 'Module 1'}`;
}

const plural = (n: number, one: string, many = one + 's') => `${n} ${n === 1 ? one : many}`;

function minutes(seconds: number) {
  return seconds < 90 ? 'under 2 min' : `about ${Math.round(seconds / 60)} min`;
}

/** The cards, at most MOST, from the rows of the organization shown, the plans, the jobs and the place opened last. */
export function continueCards(
  rows: ProjectRow[],
  plans: PlanRow[],
  jobs: Job[],
  lastPlace: number,
  now = Date.now() / 1000,
): { cards: Card[]; moving: number } {
  const byId = new Map(rows.map((r) => [r.id, r]));
  const cards: Card[] = [];
  const taken = new Set<number>();
  const canvas = (row: ProjectRow, tab = '') => placePath('/canvas', row) + (tab ? '?agent=AGT' + tab : '');

  // waiting for approval: the newest plan of each place
  for (const plan of plans) {
    const row = plan.project_id ? byId.get(plan.project_id) : undefined;
    if (!row || taken.has(row.id) || plan.state !== 'waiting' || now - plan.created > WAITING_DAYS * 86400) continue;
    const shots = plan.steps.filter((s) => !s.skipped).length;
    taken.add(row.id);
    cards.push({
      key: 'plan-' + plan.id,
      place: row,
      where: whereOf(row),
      state: `${plural(shots, 'shot')} waiting for your approval`,
      kind: 'review',
      action: 'Review',
      to: canvas(row, plan.tab),
    });
  }
  // rendering: a running plan (its steps made so far), else the jobs queued or running there
  const rendering = new Map<number, { done: number; total: number; eta: number }>();
  for (const plan of plans) {
    const row = plan.project_id ? byId.get(plan.project_id) : undefined;
    if (!row || !['running', 'approved'].includes(plan.state) || rendering.has(row.id)) continue;
    const steps = plan.steps.filter((s) => !s.skipped);
    rendering.set(row.id, { done: steps.filter((s) => s.made).length, total: steps.length, eta: 0 });
  }
  for (const job of jobs) {
    const row = job.project_id ? byId.get(job.project_id) : undefined;
    if (!row || !ACTIVE.includes(job.status)) continue;
    const seen = rendering.get(row.id) ?? { done: 0, total: 0, eta: 0 };
    if (!plans.some((p) => p.project_id === row.id && ['running', 'approved'].includes(p.state))) seen.total += 1;
    seen.eta = Math.max(seen.eta, job.eta_seconds || 0);
    rendering.set(row.id, seen);
  }
  for (const [id, r] of rendering) {
    const row = byId.get(id)!;
    if (taken.has(id)) continue;
    taken.add(id);
    // a plan: the step under way of its steps ("Rendering 2 of 4"); loose jobs: how many are on their way
    const said = r.done
      ? `Rendering ${Math.min(r.done + 1, r.total)} of ${r.total}`
      : `Rendering ${plural(r.total, 'take')}`;
    cards.push({
      key: 'render-' + id,
      place: row,
      where: whereOf(row),
      state: said + (r.eta ? ' · ' + minutes(r.eta) : ''),
      kind: 'rendering',
      progress: r.total ? r.done / r.total : 0,
      action: 'Open',
      to: canvas(row),
    });
  }
  const moving = cards.length;

  // the canvas worked in last (this browser's choice, else the one with the newest work)
  const last =
    byId.get(lastPlace) ?? [...rows].filter((r) => r.updated).sort((a, b) => (b.updated || 0) - (a.updated || 0))[0];
  if (last && !taken.has(last.id))
    cards.push({
      key: 'last-' + last.id,
      place: last,
      where: whereOf(last),
      state: last.items ? `Last canvas · ${plural(last.items, 'item')}` : 'Last canvas · nothing made yet',
      kind: 'last',
      action: 'Open',
      to: canvas(last),
    });
  return { cards: cards.slice(0, MOST), moving };
}

/** One project of "Your projects" (the Screening Room Home): where it stands, from the same plans and jobs. */
export type ProjectState = {
  kind: 'review' | 'rendering' | 'last' | 'idle';
  state: string;
  /** 0..1 for its progress line; none when there is nothing to show */
  progress?: number;
  /** where a click goes: the agent tab of a plan waiting for approval, else the project */
  to: string;
};

/** The projects worked on lately (at most `most`, newest first) of the rows shown, each with its state: a plan waiting
 *  for approval anywhere in it, else renders on their way, else the place opened last, else what it holds. The line is
 *  how far its plans are made (steps made over all of them), or how far the render under way is. */
export function projectStates(
  rows: ProjectRow[],
  plans: PlanRow[],
  jobs: Job[],
  lastPlace: number,
  most = 4,
  now = Date.now() / 1000,
): { project: ProjectRow; state: ProjectState }[] {
  const projects = rows
    .filter((r) => !r.parent_id)
    .sort((a, b) => (b.updated || b.created) - (a.updated || a.created))
    .slice(0, most);
  return projects.map((project) => {
    const places = rows.filter((r) => r.id === project.id || r.parent_id === project.id);
    const ids = new Set(places.map((r) => r.id));
    const own = plans.filter((p) => p.project_id != null && ids.has(p.project_id));
    const steps = own.flatMap((p) => p.steps.filter((s) => !s.skipped));
    const along = steps.length ? steps.filter((s) => s.made).length / steps.length : undefined;
    const open = project.modules > 0 ? placePath('/project', project) : placePath('/canvas', project);
    const waiting = own.find((p) => p.state === 'waiting' && now - p.created <= WAITING_DAYS * 86400);
    if (waiting) {
      const place = places.find((r) => r.id === waiting.project_id)!;
      const shots = waiting.steps.filter((s) => !s.skipped).length;
      return {
        project,
        state: {
          kind: 'review',
          state: `${plural(shots, 'shot')} to approve`,
          progress: along,
          to: placePath('/canvas', place) + (waiting.tab ? '?agent=AGT' + waiting.tab : ''),
        },
      };
    }
    const running = own.find((p) => ['running', 'approved'].includes(p.state));
    const active = jobs.filter((j) => j.project_id != null && ids.has(j.project_id) && ACTIVE.includes(j.status));
    if (running || active.length) {
      const made = running ? running.steps.filter((s) => !s.skipped && s.made).length : 0;
      const total = running ? running.steps.filter((s) => !s.skipped).length : 0;
      const eta = Math.max(0, ...active.map((j) => j.eta_seconds || 0));
      const share = total
        ? made / total
        : active.reduce((sum, j) => sum + (j.steps ? j.step / j.steps : 0), 0) / active.length;
      return {
        project,
        state: {
          kind: 'rendering',
          state: eta
            ? `Rendering · ${minutes(eta)}`
            : total
              ? `Rendering ${Math.min(made + 1, total)} of ${total}`
              : 'Rendering',
          progress: share,
          to: open,
        },
      };
    }
    const said = ids.has(lastPlace)
      ? 'Last opened'
      : project.items
        ? plural(project.items, 'item')
        : 'Nothing made yet';
    return { project, state: { kind: ids.has(lastPlace) ? 'last' : 'idle', state: said, progress: along, to: open } };
  });
}
