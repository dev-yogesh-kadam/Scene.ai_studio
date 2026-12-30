// What the user does with a plan. Approve hands the plan to the studio, which carries it out on the server with the
// page open or not (backend/scene/plans.py); where each step stands comes back on the live connection (applyPlans).
// A step can be changed before that (cardChanges.ts: the server builds it again and prices it), and stages drawn:
// stills first, then the clips.

import { limitStopOf } from '../credits/credits';
import { creditsText } from '../../../common/format';
import { CREDIT_WORDS } from './oldCredits';
import {
  animate as animateShots,
  compactSession,
  getPlan,
  makePlan,
  rateItem,
  reroll as rerollStep,
  startPlan,
  storyboard as boardShots,
} from '@scene/shared/api/agent';
import { followStops, stopEverything } from './stop';
import { ApiError } from '@scene/shared/api/client';
import { changeStep, keptOf, keptWords, settled } from './cardChanges';
import type { AgentChat } from './chat';
import { eligible, questionsOf, recount, usedTake } from './shots';
import type { Retake, Run, RunContext, ServerPlan, Step, Take, Typed } from './types';

export function applyPlan(chat: AgentChat, run: Run, plan: ServerPlan) {
  if (plan.id !== run.plan) return;
  plan.steps.forEach((shown, i) => {
    const step = run.steps[i];
    if (!step) return;
    // a step queued again (a resume after its job failed) has a new job: the server's is the one to follow
    if (shown.job && shown.job !== step.job) {
      step.job = shown.job;
      step.queuedAt = step.queuedAt || Date.now();
      chat.work(run, 'queue', `Queued “${step.name}”`);
    }
    step.waiting = shown.waiting;
    if (shown.error && !step.error) {
      step.error = shown.error;
      chat.work(run, 'warn', `“${step.name}” was not made: ${shown.error}`);
    }
  });
  chat.working = plan.state === 'running' || plan.state === 'stopping';
  run.planState = plan.state;
  chat.env.onJobs(chat.startedJobs());
}

export function applyPlans(chat: AgentChat) {
  let changed = false;
  for (const run of chat.runs) {
    const plan = run.plan ? chat.plans.get(run.plan) : undefined;
    if (plan && plan !== run.seenPlan) {
      run.seenPlan = plan;
      applyPlan(chat, run, plan);
      changed = true;
    }
  }
  if (changed) {
    void chat.save();
    chat.changed();
    followStops(chat); // a stopped plan ended: its summary says what it gave back
  }
}

/** A plan the studio is still carrying out (or that ended while this page was closed): where it stands now. */
export function followPlans(chat: AgentChat) {
  for (const run of chat.runs.filter((r) => r.plan && !['done', 'failed', 'stopped'].includes(r.planState ?? ''))) {
    void getPlan<ServerPlan>(run.plan as number)
      .then((plan) => {
        chat.plans.set(plan.id, plan);
        applyPlans(chat);
      })
      .catch(() => {});
  }
}

/** Carry out an approved plan. One that stopped part way goes on from where it stopped: what is left is priced and
 *  reserved again. */
/** `auto`: the page approves it by itself, under the user's permission; refused by the server, it waits for Approve. */
export async function approve(chat: AgentChat, run: Run, auto = false) {
  if (run.steps.some((step) => step.updating)) {
    await settled(run); // a change still on its way: its price first, never an old one
    if (run.state !== 'proposed') return;
  }
  const was = run.state;
  chat.working = true;
  chat.halted = false;
  run.state = 'approved';
  run.approvedAt = run.approvedAt || Date.now();
  chat.changed();
  const fresh = !run.plan; // a plan the studio has not been given yet (or one changed on its card since)
  let again = false;
  try {
    if (!run.plan) {
      const made = await makePlan({
        steps: run.steps,
        name: run.title || '',
        tab: chat.talk,
        project_id: chat.env.project() || null,
      });
      run.plan = made.id;
      void chat.save();
    }
    // made again only what a plan that ran left: never because a change on the card was refused (step.cardError)
    again =
      !fresh &&
      (run.steps.some((step) => step.job || step.made) || ['failed', 'stopped'].includes(run.planState ?? ''));
    // the total the card showed: the studio prices the plan again and never charges more than that
    const plan = await startPlan<ServerPlan>(run.plan, again, auto, run.total);
    chat.plans.set(plan.id, plan);
    for (const step of run.steps) if (step.error && !step.made) step.error = null; // tried again
    run.seenPlan = plan;
    run.limit = null;
    applyPlan(chat, run, plan);
    chat.env.queued();
  } catch (e) {
    chat.working = false;
    if (e instanceof ApiError && e.status === 409 && !again) {
      // The price went up since the card was priced: the plan waits again, each step priced anew, so what is approved
      // is a price the user has seen.
      run.state = 'proposed';
      run.plan = undefined;
      run.approvedAt = undefined;
      chat.work(run, 'warn', `${(e as Error).message} The new price is on the card.`);
      run.steps.forEach((step, i) => {
        if (step.settings && step.menu && !step.skipped) void changeStep(chat, run, i, {});
      });
    } else {
      if (auto) run.state = was; // not started by itself: Approve is still there
      run.limit = limitStopOf(e); // a daily or monthly limit stopped it: Ask for more beside it (Task 6)
      chat.work(run, 'warn', `The plan was not started: ${(e as Error).message}`);
    }
  }
  void chat.save();
  chat.changed();
}

/** Stop generation: one request to the studio (Task 42, stop.ts), which stops the plans and cancels their shots and
 *  the retakes, and says what happened to each. Never a quiet failure: a Stop that does not arrive says so. */
export async function stopGeneration(chat: AgentChat) {
  await stopEverything(chat);
}

export function toggleSkip(chat: AgentChat, run: Run, step: Step) {
  step.skipped = !step.skipped;
  recount(run);
  void chat.save();
  chat.changed();
}

/** What the user typed under a plan instead of approving it: the plan is set aside and the agent plans again with the
 *  change. Never an approval, whatever the words ("ok" here is a change for the agent; Generate approves). A change on
 *  the card still being priced is waited for, so the settings chosen by hand go with the note. */
export async function revise(chat: AgentChat, run: Run) {
  const note = String(run.ui.note || '').trim();
  if (!note || chat.busy || chat.working || run.state !== 'proposed') return;
  run.ui.note = '';
  chat.changed();
  if (run.steps.some((step) => step.updating)) {
    await settled(run); // the plan still waits meanwhile: its answers are kept, not dropped
    if (run.state !== 'proposed' || chat.busy) return;
  }
  run.state = 'dismissed';
  run.revised = note;
  void chat.save();
  // The settings chosen by hand on the card stay, unless the note changes them: the agent is told, and the new plan
  // is given them again once it comes (useAgentStream, reapply).
  const keep = keptOf(run, note);
  const kept = keptWords(keep);
  void chat.send({
    text:
      `Change the plan you just proposed (it was not run): ${note}` +
      (kept
        ? `

${kept}`
        : ''),
    shown: note,
    ids: [],
    parts: [{ text: note }],
    from: run,
    keep,
  });
}

/** Send what was picked: one answer as it is, several as a list. While shots are being made the box waits, so the
 *  answers are kept and go with the run's next message or on their own once it is free. */
export function answer(chat: AgentChat, run: Run, picked: string[]) {
  const list = questionsOf(run);
  let typed: Typed;
  if (run.question) {
    run.question.answer = picked[0];
    typed = { text: picked[0], shown: picked[0], ids: [], parts: [{ text: picked[0] }] };
  } else {
    run.picks = picked;
    run.questionsSent = true;
    const text = 'My answers:\n' + list.map((q, i) => `${i + 1}. ${q.text} — ${picked[i]}`).join('\n');
    typed = { text, shown: picked.join(' · '), ids: [], parts: [{ text }] };
  }
  if (chat.busy || chat.generating()) run.queuedAnswer = typed;
  void chat.save();
  if (run.queuedAnswer) chat.changed();
  else void chat.send(typed);
}

/** What the agent is told when a question card is closed with Skip or Esc (agent.CARD_SKIPPED on the server). */
export const CARD_SKIPPED = '(I closed the questions with Skip.)';

/** The card closed with Skip or Esc (Task 38): the asking ends. The agent is told, and answers in one line without
 *  making anything; the chat shows the user's side as "Skipped". While the agent works or shots are made, the card is
 *  only closed: a queued stop would halt a run that carries on by itself. */
export function skipQuestions(chat: AgentChat, run: Run) {
  if (run.question) chat.patch(run.question, { skipped: true }, true);
  else chat.patch(run, { questionsSkipped: true }, true);
  void chat.save();
  if (chat.busy || chat.generating()) return;
  void chat.send({ text: CARD_SKIPPED, shown: 'Skipped', ids: [], parts: [{ text: 'Skipped' }] });
}

/** Thumbs on a result: saved with the item, and the agent reuses what was liked and never what was turned down. */
export async function rate(chat: AgentChat, take: Take, value: number) {
  const before = take.rating || 0;
  take.rating = before === value ? 0 : value;
  chat.changed();
  try {
    await rateItem(take.made as number, take.rating);
    void chat.save();
  } catch {
    take.rating = before;
    chat.changed();
  }
}

/** Another take of a finished shot: the same prompt with a new seed, priced first and made only when the user says so. */
export async function reroll(chat: AgentChat, step: Step) {
  step.rollBusy = true;
  step.rollError = null;
  chat.changed();
  try {
    step.rolling = (await rerollStep<Retake>(step.made as number)).retake;
  } catch (e) {
    step.rollError = (e as Error).message;
  }
  step.rollBusy = false;
  chat.changed();
}

type Staged = { steps: Step[]; total: number; dropped: [string, ...unknown[]][]; rest?: Step[] };

function propose(chat: AgentChat, run: Partial<Run> & Pick<Run, 'instruction' | 'reply' | 'steps'>) {
  const made: Run = {
    parts: [{ text: run.instruction }],
    thought: '',
    activity: [],
    seconds: 0,
    chips: {},
    total: 0,
    state: 'proposed',
    at: Date.now(),
    ui: {},
    llm: null,
    credit_words: CREDIT_WORDS,
    ...run,
  };
  chat.runs.push(made);
  recount(made);
  void chat.save();
}

const leftOut = (made: Staged) =>
  made.dropped.length ? ` Left out: ${made.dropped.map((d) => d[0]).join(', ')}.` : '';

export async function storyboard(chat: AgentChat, run: Run) {
  chat.boarding = true;
  chat.changed();
  try {
    const shots = eligible(run);
    const made = await boardShots<Staged>({
      project_id: chat.env.project() || null,
      shots: shots.map((s) => ({ shot_id: s.shot_id, proposal: s.proposal })),
    });
    // What is not a video shot (music, titles, an edit) waits for the clips, so it is carried to the next stage.
    const rest = run.steps.filter((s) => !shots.includes(s) && !s.skipped).map((s) => ({ ...s, after: null }));
    run.state = 'dismissed';
    run.revised = 'Storyboard first';
    propose(chat, {
      instruction: 'Storyboard first',
      reply:
        `Here are ${made.steps.length} stills, one for each shot, for ${creditsText(made.total)}. Approve to draw them, ` +
        `then choose the ones to animate.${leftOut(made)}`,
      steps: made.steps,
      rest,
    });
  } catch (e) {
    run.ui.note = '';
    chat.say((e as Error).message);
  }
  chat.boarding = false;
  chat.changed();
}

export async function animate(chat: AgentChat, run: Run) {
  chat.boarding = true;
  chat.changed();
  try {
    const stills = run.steps.filter((s) => s.stage === 'still' && s.made && !s.out);
    const made = await animateShots<Staged>({
      project_id: chat.env.project() || null,
      shots: stills.map((s) => ({ shot_id: s.shot_id, item: usedTake(s).made, proposal: s.proposal })),
    });
    if (!made.steps.length) throw new Error('None of the stills could be animated.');
    run.animated = true;
    propose(chat, {
      instruction: 'Animate the stills',
      reply:
        `Each still starts its clip: ${made.steps.length} ` +
        `${made.steps.length === 1 ? 'shot' : 'shots'} for ${creditsText(made.total)}. Approve to make them.${leftOut(made)}`,
      steps: [...made.steps, ...(run.rest || [])],
    });
  } catch (e) {
    chat.say((e as Error).message);
  }
  chat.boarding = false;
  chat.changed();
}

/** Compact this tab's Claude session now (it stays the same session; backend/scene/sessions.py). */
export async function compactContext(chat: AgentChat, run: Run) {
  const c = run.context as RunContext;
  c.compacting = true;
  chat.changed();
  try {
    const done = await compactSession<RunContext>({
      ...(chat.env.session ? { run: chat.env.session } : {}),
      project_id: chat.env.project() || null,
    });
    run.context = { ...done.context, compacted: true };
  } catch (e) {
    c.compacting = false;
    c.error = (e as Error).message;
  }
  void chat.save();
  chat.changed();
}
