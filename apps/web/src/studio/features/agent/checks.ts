// What the agent made, and what happens next. Finished jobs become their library items, with the verdict the server's
// background check kept with each (Task 50: only shots that can be compared are checked, on the server; the browser
// checks nothing, waits on nothing and makes nothing again by itself); and a long skill's run goes on by itself.

import { asReference } from '@scene/shared/api/library';
import { madeBy, oneItem } from '@scene/shared/api/items';
import { api } from '../../../common/api';
import { newSubmission, submitGeneration, withPromise, type Submission } from '../jobs/submitGeneration';
import type { Item } from '../../../common/media/item';
import { creditsText } from '../../../common/format';
import { noteShown, parseReview } from '../../../common/media/reviewWords';
import type { AgentChat } from './chat';
import { redoOpen } from './RedoCard';
import { SAVED_ONLY, takesOf, usedTake } from './shots';
import type { Retake, Review, Run, Step, Take } from './types';

/** What the check of a take said, for the agent, on the take's line (Task 50): a clear problem not answered yet (so it
 *  does not present the shot as right), or the user's answer to one (so it is not raised again). '' for nothing. */
export function checkWords(take: Take) {
  const review = take.review;
  if (!review) return '';
  const answer = review.answer?.word;
  if (answer === 'keep')
    return ' — its check found a clear problem; the user saw it and kept it as it is (do not raise it again)';
  if (answer === 'reference') return ' — the user made it the new reference picture: it is right as it is';
  if (answer === 'retake') return ` — its check: ${review.problem} (the user asked for it to be made again)`;
  return noteShown(review) ? ` — its check: ${review.problem} (not answered by the user yet)` : '';
}

/** A long skill's run goes on by itself: once every step of its newest plan has come to an end, the agent is told what
 *  each made, by library id, and carries on. Once per plan; it waits while anything is being made or the agent is busy. */
export function carryOn(chat: AgentChat) {
  const run = chat.runs[chat.runs.length - 1];
  // Answers given while shots were being made: sent alone once the box is free, when the run does not go on by itself...
  if (run && run.queuedAnswer && !chat.busy && !chat.generating() && (!run.continues || run.continued)) {
    const typed = run.queuedAnswer;
    delete run.queuedAnswer;
    void chat.save();
    void chat.send(typed);
    return;
  }
  if (!run || !run.continues || run.continued || chat.busy || chat.generating() || chat.halted) return;
  // ...or with the run's next message, when it goes on.
  const answers = () => {
    const typed = run.queuedAnswer;
    delete run.queuedAnswer;
    return typed ? `\n\nThe user answered your questions meanwhile:\n${typed.text}` : '';
  };
  // A turn that saved its work and planned nothing goes on at once, at most SAVED_ONLY times in a row.
  if (!run.steps.length) {
    const tail = chat.runs.slice().reverse();
    const inRow = tail.findIndex((r) => !(r.continues && !r.steps.length));
    if ((inRow === -1 ? tail.length : inRow) > SAVED_ONLY) return;
    run.continued = true;
    void chat.save();
    void chat.send({
      text:
        "Continue the run: you saved your work and planned nothing to make. Go on from the run's status." + answers(),
      shown: 'Continue the run',
      ids: [],
      parts: [{ text: 'Continue the run' }],
      auto: true,
    });
    return;
  }
  if (run.state !== 'approved') return; // never waits on a check: the verdict of a shot is only shown (Task 50)
  // Shots that failed are offered again first (the dock's Make again): the run goes on once they are made, or once
  // the user puts that card away (Not now), and then says what was not made.
  if (redoOpen(chat, run)) return;
  const lines: string[] = [];
  for (const step of run.steps) {
    if (step.skipped) {
      lines.push(`- “${step.name}”: skipped`);
      continue;
    }
    const all = takesOf(step);
    const newest = all[all.length - 1];
    const take = newest.made ? usedTake(step) : newest;
    const job = chat.jobOf(take.job);
    if (take.made && take.madeAll) {
      lines.push(`- “${step.name}”: ${take.madeAll.map((i) => `item ${i.id} (${i.kind}, “${i.name}”)`).join('; ')}`);
    } else if (take.made) {
      const info = take.madeInfo || {};
      const size = info.width ? `, ${info.width}×${info.height}` : '';
      const checked = checkWords(take);
      lines.push(
        `- “${step.name}”: item ${take.made} (${step.kind}${size}${info.duration ? `, ${info.duration} s` : ''})${checked}`,
      );
    } else if (take.error || (job && (job.status === 'failed' || job.status === 'cancelled'))) {
      lines.push(`- “${step.name}”: not made — ${take.error || job?.error || job?.status}`);
    } else return; // still on its way
  }
  run.continued = true;
  void chat.save();
  const shown = `Continue the run (${run.steps.length} ${run.steps.length === 1 ? 'step' : 'steps'} done)`;
  void chat.send({
    text:
      `Continue the run. The steps you planned have come to an end:\n${lines.join('\n')}\n` +
      "Write what they made to the run's state (when the run keeps one), then go on from its status: plan what is " +
      'left of the work now, through to the final video, without waiting to be told.' +
      answers(),
    shown,
    ids: [],
    parts: [{ text: shown }],
    auto: true,
  });
}

/** Finished jobs become their library items: the result shows, with its frames and its place on the canvas. */
export async function collectResults(chat: AgentChat) {
  // A job that finished while another collect was on its way is not dropped: it is collected once that one ends.
  if (chat.collecting) {
    chat.collectAgain = true;
    return;
  }
  const open: [Run, Step, Take][] = [];
  for (const run of chat.runs)
    for (const step of run.steps)
      for (const take of takesOf(step)) {
        if (!take || !take.job || take.made || (take.misses || 0) >= COLLECT_TRIES) continue;
        const job = chat.jobOf(take.job);
        if (!job || job.status === 'done') open.push([run, step, take]);
      }
  if (!open.length) return;
  chat.collecting = true;
  chat.collectAgain = false;
  let missed = false;
  try {
    // What each of those jobs made: only those items are asked for, not the whole canvas.
    const jobs = [...new Set(open.map(([, , take]) => take.job as string))];
    const made = new Map(
      await Promise.all(jobs.map(async (job) => [job, await madeBy<Item>(job, chat.env.project())] as const)),
    );
    // A job may save several files (a voice stem and the music; a transcript as JSON and SRT): all of them are kept.
    const allOf = (jobId: string) => [...(made.get(jobId) ?? [])].sort((a, b) => a.id - b.id);
    let found = false;
    for (const [run, step, take] of open) {
      const item = allOf(take.job as string)[0];
      if (!item) {
        // the job is done but its item is not saved yet: looked for again in a moment
        take.misses = (take.misses || 0) + 1;
        if (take.misses < COLLECT_TRIES) missed = true;
        continue;
      }
      const c = item.context || {};
      take.made = item.id;
      take.madeAt = Date.now();
      take.madeInfo = {
        duration: c.duration ? c.duration * (c.clips || 1) : null,
        width: c.width || null,
        height: c.height || null,
      };
      const every = allOf(take.job as string);
      if (every.length > 1) take.madeAll = every.map((i) => ({ id: i.id, kind: i.kind, name: i.name }));
      if (item.rating) take.rating = item.rating;
      chat.work(run, 'ready', take === step ? `“${step.name}” is ready` : `The retake of “${step.name}” is ready`);
      // the verdict kept with the item: a sound's at once; a picture's or a clip's when the server's background check
      // has one (Task 50), else it comes later (freshVerdicts). Not readable: none shown.
      const verdict = parseReview(item.review);
      if (verdict) take.review = verdict;
      if (verdict && item.kind === 'audio')
        chat.work(
          run,
          'check',
          verdict.passed
            ? `Checked the sound of “${step.name}”`
            : `Checked the sound of “${step.name}”: ${verdict.problem}`,
        );
      found = true;
    }
    if (found) {
      void chat.save();
      chat.changed();
    }
  } catch {
    missed = true; // the server did not answer: tried again in a moment, not only on the next job update
  }
  chat.collecting = false;
  carryOn(chat);
  if (chat.collectAgain) {
    chat.collectAgain = false;
    void collectResults(chat);
  } else if (missed && !chat.collectRetry) {
    chat.collectRetry = setTimeout(() => {
      chat.collectRetry = null;
      void collectResults(chat);
    }, COLLECT_RETRY_MS);
  }
}

/** How long after it was made a picture or clip may still get its verdict from the server's background check. */
export const VERDICT_WAIT = 10 * 60 * 1000;
/** How many times one result is asked about before it is given up on (most results are never checked). */
export const VERDICT_TRIES = 5;
const looking = new WeakSet<AgentChat>();
/** Per result (item id): how often it was asked about, and the verdict found. Kept by id, not on the take: someone
 *  else's conversation is read again from its owner's board, which puts new objects in place of these. */
const asked = new Map<number, number>();
const known = new Map<number, Review>();

/** Whether the server's background check may check a step's results: it was planned with NeuralCore entries, or it
 *  continues another shot (the module's always-on entries are not known here). */
export const comparable = (step: Step) =>
  (step.kind === 'image' || step.kind === 'video') && (!!step.uses?.some((u) => u.asset) || step.after != null);

/** The verdicts the server's background check kept after a result was ready (it comes seconds to a minute later; the
 *  live connection says the library changed): each result of a step that can be compared, made within `within`, with
 *  none yet, asks for its item, at most VERDICT_TRIES times. Nothing waits on it, nothing spins; one that never comes
 *  shows nothing. Someone else's conversation is filled the same way but never saved (it is its owner's). */
export async function freshVerdicts(chat: AgentChat, within = VERDICT_WAIT) {
  if (looking.has(chat)) return;
  const now = Date.now();
  let found = false;
  const open: Take[] = [];
  for (const take of chat.runs.flatMap((run) => run.steps.filter(comparable)).flatMap((step) => takesOf(step))) {
    if (!take.made || take.review || !take.madeAt || now - take.madeAt >= within) continue;
    const seen = known.get(take.made);
    if (seen) {
      take.review = seen;
      found = true;
    } else if ((asked.get(take.made) ?? 0) < VERDICT_TRIES) open.push(take);
  }
  if (open.length) {
    looking.add(chat);
    try {
      await Promise.all(
        open.map(async (take) => {
          const id = take.made as number;
          asked.set(id, (asked.get(id) ?? 0) + 1);
          try {
            const verdict = parseReview((await oneItem<Item>(id)).review);
            if (verdict && !take.review) {
              known.set(id, verdict);
              take.review = verdict;
              found = true;
            }
          } catch {
            // not answered: asked again on the next change of the library, while tries are left
          }
        }),
      );
    } finally {
      looking.delete(chat);
    }
  }
  if (found) {
    if (!chat.readOnly) void chat.save();
    chat.changed();
  }
}

/** The price rule of the automatic retake the browser made after its own check, before Task 50. Nothing calls it any
 *  more (no retake is made by itself); kept with its test (automaticPrice.test.ts) for the lead to decide on. Its
 *  reserved price: a higher one is taken when the rise fits what is neither spent nor reserved, and the rise is
 *  reserved too; else it is not made, and `said.words` says why. `said.extra`: what was reserved on top. */
export function automaticPrice(chat: { credits: number; reservedCredits: number }, reserved: number) {
  const base = Number.isFinite(reserved) ? reserved : 0;
  const said = { words: '', extra: 0 };
  const confirm = async (now: number) => {
    const rise = now - (base + said.extra);
    const free = chat.credits - chat.reservedCredits;
    if (rise <= free) {
      if (rise > 0) {
        chat.reservedCredits += rise;
        said.extra += rise;
      }
      return true;
    }
    said.words = `Not made: the price rose to ${creditsText(now)}.`;
    return false;
  };
  return { confirm, said };
}

/** The press of each step's retake (submitGeneration): kept while the page is open. */
const retakePresses = new WeakMap<Step, Submission>();

/** How often, and how far apart, a finished job's item is looked for before its take is given up on. */
const COLLECT_TRIES = 10;
const COLLECT_RETRY_MS = 3000;

/** The retake of a shot: the same workflow and settings with the prompt the review fixed (or a new seed: Roll
 *  again). Only ever on the person's click. A retake made before it is kept with the earlier takes; the newest is
 *  step.take2. */
export async function retake(chat: AgentChat, run: Run, step: Step) {
  const plan = step.retake as Retake;
  // one press, one retake (Task 41): a second press while one is on its way does nothing; a lost answer is sent again
  // with the same id, and pressing again with the same retake keeps it, so it is never made or charged twice
  const press = retakePresses.get(step) ?? newSubmission();
  retakePresses.set(step, press);
  if (press.busy) return;
  if (step.take2) (step.earlier = step.earlier || []).push(step.take2);
  const take: Take = { prompt: plan.prompt, queuedAt: Date.now(), credits: plan.credits };
  step.take2 = take;
  chat.changed();
  try {
    const settings: Record<string, unknown> & { refs: Record<string, unknown> } = {
      ...plan.settings,
      refs: { ...(plan.settings.refs || {}) },
    };
    // Task 57B: an approved shot is made again only with the person's yes on the card (the server checks it)
    if (plan.ask && plan.yes && plan.approved) settings.approved_ok = plan.approved;
    // never charged more than the retake's price shown (plan.credits): a higher one is asked about first
    const made = await submitGeneration({
      slot: press,
      key: JSON.stringify({ settings, start: plan.start ?? null }),
      price: Number.isFinite(plan.credits) ? plan.credits : null,
      send: async (fields) => {
        if (plan.start) {
          // the review found that the cut jumps: the retake starts on the last frame of the shot before
          const ref = await asReference(plan.start.id);
          settings.refs[plan.start.slot] = { comfy_name: ref.comfy_name, name: ref.name };
        }
        return api<{ id: string; credits?: number }>('/api/jobs', {
          method: 'POST',
          body: withPromise(settings, fields),
        });
      },
    });
    if (!made) {
      take.error = 'Not made: the price changed.';
      void chat.save();
      chat.changed();
      return;
    }
    take.job = made.id;
    // The server has now charged for it. The local balance drops by the same amount, so another retake pressed at
    // once sees what is really left; the next live update says the server's figure.
    const paid = typeof made.credits === 'number' ? made.credits : plan.credits;
    if (Number.isFinite(paid)) chat.credits = Math.max(0, chat.credits - paid);
    chat.work(run, 'retry', `Queued a retake of “${step.name}”`);
    chat.env.onJobs(chat.startedJobs());
    chat.env.queued();
  } catch (e) {
    take.error = (e as Error).message;
  }
  void chat.save();
  chat.changed();
}
