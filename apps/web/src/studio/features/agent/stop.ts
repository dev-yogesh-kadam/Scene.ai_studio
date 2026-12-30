// The agent's Stop (Task 42): one request to the studio stops the plans and the retakes, and its answer says what
// happened to every shot (backend/scene/agent_stop.py). The summary is kept with the turn it stopped, so it is there
// after a refresh, and it is read again (corrected) as the last jobs end. A Stop that does not reach the studio never
// looks done: it says so, with Try again.

import { ApiError, api } from '../../../common/api';
import { creditsText } from '../../../common/format';
import type { AgentChat } from './chat';
import { takesOf } from './shots';
import type { Run } from './types';

export type StopOutcome = 'not_started' | 'cancelled' | 'stopping' | 'sent' | 'ready' | 'failed' | 'not_stopped';
export type StopEntry = {
  plan: number | null;
  step: number | null;
  name: string;
  job: string | null;
  outcome: StopOutcome;
  credits: number; // stored units: a refund written, or the job's own price
  reason?: string;
  returned?: number; // stored units of its refund written since the Stop (what this Stop gave back)
};
export type StopPlan = { id: number; state: string; returned: number; pending: boolean };
export type StopAnswer = { at: number; entries: StopEntry[]; plans: StopPlan[] };
/** What a turn keeps of a Stop (saved with the conversation). */
export type SavedStop = { at: number; plans: number[]; jobs: string[]; entries: StopEntry[]; planStates: StopPlan[] };

export const NOT_REACHED = "Stop didn't reach Studio. Your shots are still being made.";
const STILL_OPEN: StopOutcome[] = ['stopping', 'sent', 'not_stopped'];

/** `since`: an earlier Stop of the same turns, whose time the credits returned are counted from. */
export const stopAll = (plans: number[], jobs: string[], since?: number) =>
  api<StopAnswer>('/api/agent/stop', {
    method: 'POST',
    json: { plans, jobs, ...(since !== undefined ? { since } : {}) },
  });
export const stopReport = (saved: SavedStop) =>
  api<StopAnswer>('/api/agent/stop/report', {
    method: 'POST',
    json: { plans: saved.plans, jobs: saved.jobs, at: saved.at },
  });

/** One shot's line, in the words of the task's table. */
export function outcomeWords(entry: StopEntry): string {
  const c = creditsText(entry.credits);
  switch (entry.outcome) {
    case 'not_started':
      return 'Not started, nothing charged';
    case 'cancelled':
      return entry.credits > 0 ? `Cancelled, ${c} returned` : 'Cancelled, nothing charged';
    case 'stopping':
      return `Stopping, ${c} come back when it has stopped`;
    case 'sent':
      return `Already being made. It will be charged (${c}) and go into the Library`;
    case 'ready':
      return 'Ready in the Library';
    case 'failed':
      return entry.credits > 0 ? `Not made, ${c} returned` : 'Not made, nothing charged';
    case 'not_stopped':
      return `Not stopped: ${(entry.reason || 'the studio could not stop it').replace(/\.$/, '')}`;
  }
}

/** Whether something of this Stop is still to end: a shot being stopped or made, or a plan's reservation to come back. */
export const stopOpen = (saved: SavedStop) =>
  saved.entries.some((e) => STILL_OPEN.includes(e.outcome)) || saved.planStates.some((p) => p.pending);

/** The credits this Stop returned: the refunds written for its shots, and what the plans gave back when they ended. */
/** Only refunds written since the Stop count (an answer from before `returned` was sent: its refunds). */
export const stopReturned = (saved: SavedStop) =>
  saved.entries.reduce(
    (n, e) => n + (e.returned ?? (e.outcome === 'cancelled' || e.outcome === 'failed' ? e.credits : 0)),
    0,
  ) + saved.planStates.reduce((n, p) => n + p.returned, 0);

/** "Stopped. 3 shots not started, 1 cancelled, 2 are still being made and will be charged 80 credits. 120 credits
 *  returned." */
export function stopSummary(saved: SavedStop): string {
  const count = (outcome: StopOutcome) => saved.entries.filter((e) => e.outcome === outcome);
  const sent = count('sent');
  const ready = count('ready');
  const readyCharged = ready.reduce((n, e) => n + e.credits, 0);
  const readyWords = readyCharged > 0 ? `ready, charged ${creditsText(readyCharged)}` : 'ready';
  const parts: [number, string, string][] = [
    [count('not_started').length, 'not started', 'not started'],
    [count('cancelled').length, 'cancelled', 'cancelled'],
    [count('failed').length, 'not made', 'not made'],
    [count('stopping').length, 'stopping', 'stopping'],
    [
      sent.length,
      `is still being made and will be charged ${creditsText(sent.reduce((n, e) => n + e.credits, 0))}`,
      `are still being made and will be charged ${creditsText(sent.reduce((n, e) => n + e.credits, 0))}`,
    ],
    [ready.length, readyWords, readyWords],
    [count('not_stopped').length, 'not stopped', 'not stopped'],
  ];
  const said = parts
    .filter(([n]) => n > 0)
    .map(([n, one, many], i) => `${n}${i === 0 ? (n === 1 ? ' shot' : ' shots') : ''} ${n === 1 ? one : many}`);
  const returned = stopReturned(saved);
  return (
    `Stopped.${said.length ? ' ' + said.join(', ') + '.' : ''}` +
    (returned > 0 ? ` ${capital(creditsText(returned))} returned.` : '') +
    (saved.planStates.some((p) => p.pending) ? " The plan's unused credits come back when it has ended." : '')
  );
}

const capital = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

/** The answer for one turn: its plan's shots and the retakes named for it. */
function slice(answer: StopAnswer, plans: number[], jobs: string[]): SavedStop {
  return {
    at: answer.at,
    plans,
    jobs,
    entries: answer.entries.filter((e) =>
      e.plan != null ? plans.includes(e.plan) : e.job != null && jobs.includes(e.job),
    ),
    planStates: answer.plans.filter((p) => plans.includes(p.id)),
  };
}

/** The turn a job is a take of (a retake of one of its shots), if any. */
const runOfJob = (chat: AgentChat, job: string) =>
  chat.runs.find((r) => r.steps.some((s) => takesOf(s).some((t) => t.job === job)));

/** Each turn stopped keeps its part of the answer: its plan's shots, and its retakes. */
export function keepStop(chat: AgentChat, plans: number[], jobs: string[], answer: StopAnswer) {
  const parts = new Map<Run, { plans: number[]; jobs: string[] }>();
  const part = (run: Run) => parts.get(run) ?? parts.set(run, { plans: [], jobs: [] }).get(run)!;
  for (const run of chat.runs) if (run.plan && plans.includes(run.plan)) part(run).plans.push(run.plan);
  const fallback = [...parts.keys()].pop() ?? chat.runs[chat.runs.length - 1];
  for (const job of jobs) {
    if (answer.entries.some((e) => e.job === job && e.plan != null && plans.includes(e.plan))) continue; // a plan's shot
    const run = runOfJob(chat, job) ?? fallback;
    if (run) part(run).jobs.push(job);
  }
  for (const [run, p] of parts) {
    const saved = slice(answer, p.plans, p.jobs);
    // a later Stop of the same plan keeps the first one's time: a refund between the two still counts
    if (run.stop && run.stop.plans.some((id) => p.plans.includes(id))) saved.at = Math.min(run.stop.at, saved.at);
    run.stop = saved.entries.length || saved.planStates.length ? saved : run.stop;
  }
}

/** The plans and jobs a Stop of this chat names: the plans still being carried out, and every take still waiting or
 *  being made (the retakes; a plan's own shots the studio finds by itself). */
export function stopTargets(chat: AgentChat) {
  const plans = chat.runs
    .filter((r) => r.plan && (chat.working || ['running', 'stopping'].includes(r.planState ?? '')))
    .filter(
      (r) => !['done', 'failed', 'stopped'].includes(chat.plans.get(r.plan as number)?.state ?? r.planState ?? ''),
    )
    .map((r) => r.plan as number);
  return { plans: [...new Set(plans)], jobs: [...new Set(chat.activeJobs())] };
}

/** Stop pressed: the studio stops everything, and each turn says what happened to its shots. While it is on its way
 *  the button says "Stopping…" and does nothing more; when it does not arrive, nothing looks stopped. */
/** The time of the earliest Stop already kept by a turn this Stop names. */
function earlierStop(chat: AgentChat, targets: { plans: number[]; jobs: string[] }) {
  const times = chat.runs
    .filter(
      (r) =>
        r.stop &&
        (r.stop.plans.some((id) => targets.plans.includes(id)) || r.stop.jobs.some((j) => targets.jobs.includes(j))),
    )
    .map((r) => (r.stop as SavedStop).at);
  return times.length ? Math.min(...times) : undefined;
}

export async function stopEverything(chat: AgentChat, targets = stopTargets(chat)) {
  if (chat.stopping) return;
  const halted = chat.halted;
  chat.halted = true; // the plan being carried out goes no further here (retakes, carrying on)
  chat.stopping = true;
  chat.stopFailed = null;
  chat.changed();
  try {
    const answer = await stopAll(targets.plans, targets.jobs, earlierStop(chat, targets));
    keepStop(chat, targets.plans, targets.jobs, answer);
    void chat.save();
  } catch (e) {
    chat.halted = halted; // nothing was stopped: the run carries on here as it does on the studio
    const reached = e instanceof ApiError && e.status > 0 && e.status < 500;
    chat.stopFailed = {
      run:
        chat.runs.filter((r) => r.plan && targets.plans.includes(r.plan)).pop() ??
        chat.runs.filter((r) => r.state === 'approved').pop() ??
        null, // none: said above the message box (StopFailedLine)
      text: reached ? `Not stopped: ${(e as Error).message.replace(/\.$/, '')}.` : NOT_REACHED,
      targets,
    };
  } finally {
    chat.stopping = false;
    chat.env.queued();
    chat.changed();
  }
}

// What each open Stop was last read against (its shots' and plans' states): read again only when one has changed.
const lastSeen = new WeakMap<SavedStop, string>();
const reading = new WeakSet<SavedStop>();

/** Each turn's Stop that still has something to end is read again when one of its shots or plans has moved on (the
 *  live connection's jobs and plans), and once after a refresh. */
export function followStops(chat: AgentChat) {
  if (chat.readOnly) return;
  for (const run of chat.runs) {
    const saved = run.stop;
    if (!saved || !stopOpen(saved) || reading.has(saved)) continue;
    const key = [
      ...saved.entries
        .filter((e) => STILL_OPEN.includes(e.outcome))
        .map((e) => `${e.job}:${chat.jobOf(e.job)?.status ?? '?'}`),
      ...saved.planStates.filter((p) => p.pending).map((p) => `${p.id}:${chat.plans.get(p.id)?.state ?? '?'}`),
    ].join(',');
    if (lastSeen.get(saved) === key) continue;
    lastSeen.set(saved, key);
    reading.add(saved);
    stopReport(saved)
      .then((answer) => {
        if (run.stop !== saved) return;
        const fresh = slice(answer, saved.plans, saved.jobs);
        lastSeen.set(fresh, key);
        run.stop = fresh;
        void chat.save();
        chat.changed();
      })
      .catch(() => lastSeen.delete(saved)) // read again at the next change
      .finally(() => reading.delete(saved));
  }
}
