// The settings of a step changed on its approval card. The server builds the step again and prices it
// (POST /api/agent/step, backend/scene/api/step_card.py); the page only asks, one change of a step at a time.
//
// Changes of one step are queued: each is built from the answer to the one before, so two quick changes both count,
// and an answer for a plan that was approved or turned down meanwhile is dropped. While any is on its way the price is
// not known, so Generate waits (ApproveBar), and approving waits for them (settled).
//
// What the user chose by hand is remembered on the step (step.hand). After "say what to change" it is told to the
// agent and put back on the new plan, unless the user's words change it (keptOf, keptWords, reapply).

import { changeStep as sendStep } from '@scene/shared/api/agent';
import type { AgentChat } from './chat';
import { modelName, recount } from './shots';
import type { Hand, KeptHand, Run, Step } from './types';

export type CardKey = 'workflow' | 'ratio' | 'sound' | 'resolution' | 'duration';
export const SHAPE_RATIOS = ['16:9', '9:16', '1:1'];
const ORIENTATIONS: Record<string, string> = { '16:9': 'landscape', '9:16': 'portrait', '1:1': 'square' };
const RATIO_OF: Record<string, string> = { landscape: '16:9', portrait: '9:16', square: '1:1' };

/** The ratio a step is made at, as the card shows it: the server's, or (an older saved step) its orientation's. */
export const ratioOf = (step: Step) =>
  step.current?.ratio || (step.current?.orientation ? RATIO_OF[step.current.orientation] : '') || '';
/** The ratios a step's model has: the server's list, or the three an older saved step knew. */
export const ratiosOf = (step: Step) => step.menu?.ratios ?? (step.menu?.shapes ? SHAPE_RATIOS : []);
/** landscape, portrait or square for a ratio: what an older server reads ("orientation"). */
export const orientationOf = (ratio: string) => {
  if (ORIENTATIONS[ratio]) return ORIENTATIONS[ratio];
  const [w, h] = ratio.split(':').map(Number);
  return !w || !h ? undefined : w / h > 1.15 ? 'landscape' : w / h < 0.87 ? 'portrait' : 'square';
};
/** A change of one setting as it is sent: the exact ratio with its orientation too. */
export const changeOf = (key: CardKey, value: string | number): Record<string, unknown> =>
  key === 'ratio' ? { ratio: value, orientation: orientationOf(String(value)) } : { [key]: value };

type Queue = { tail: Promise<unknown>; waiting: number };
const queues = new WeakMap<Run, Map<number, Queue>>();

function queueOf(run: Run, index: number) {
  let steps = queues.get(run);
  if (!steps) queues.set(run, (steps = new Map()));
  let queue = steps.get(index);
  if (!queue) steps.set(index, (queue = { tail: Promise.resolve(), waiting: 0 }));
  return queue;
}

/** Every change of the plan's steps answered (approving waits for this: never an old price). */
export async function settled(run: Run) {
  // a change answered can queue another (a shot that starts where this one ends follows its shape): until none is left
  for (let round = 0; round < 50; round++) {
    const steps = queues.get(run);
    const open = steps ? [...steps.values()].filter((q) => q.waiting > 0) : [];
    if (!open.length && !run.steps.some((step) => step.updating)) return;
    await Promise.all(open.map((q) => q.tail));
    if (!open.length) await new Promise((r) => setTimeout(r, 20));
  }
}

/** What a change sets that the user chose: kept on the step, put back on a new plan after "say what to change". */
function handOf(change: Record<string, unknown>, made: Step): Hand {
  const hand: Hand = {};
  if (typeof change.workflow === 'string')
    Object.assign(hand, { workflow: change.workflow, workflowTitle: made.model_name || made.workflow_title });
  if (typeof change.ratio === 'string') hand.ratio = change.ratio;
  if (typeof change.sound === 'string') hand.sound = change.sound;
  if (typeof change.resolution === 'number') hand.resolution = change.resolution;
  if (typeof change.duration === 'number') hand.duration = change.duration;
  return hand;
}

/** Change one step on its card. Resolves true once the server made it, false when it was refused (the reason is on
 *  the step, its old values still there) or dropped. `hand`: the user chose it (remembered for a new plan). */
export function changeStep(
  chat: AgentChat,
  run: Run,
  index: number,
  change: Record<string, unknown>,
  { hand = false }: { hand?: boolean } = {},
): Promise<boolean> {
  const queue = queueOf(run, index);
  queue.waiting += 1;
  const step = run.steps[index];
  if (step) Object.assign(step, { updating: true, cardError: null });
  chat.changed();
  const done = queue.tail.then(() => sendOne(chat, run, index, change, hand));
  queue.tail = done.catch(() => false);
  return done.finally(() => {
    queue.waiting -= 1;
    const now = run.steps[index];
    if (now) now.updating = queue.waiting > 0;
    recount(run);
    void chat.save();
    chat.changed();
  });
}

async function sendOne(chat: AgentChat, run: Run, index: number, change: Record<string, unknown>, hand: boolean) {
  const step = run.steps[index];
  if (!step || run.state !== 'proposed') return false; // approved or turned down while it waited
  try {
    const made = await sendStep<Step>(step, change);
    if (run.state !== 'proposed' || run.steps[index] !== step) return false; // a late answer: dropped
    run.steps[index] = {
      ...made,
      name: step.name,
      open: step.open,
      skipped: step.skipped,
      updating: true,
      cardError: null,
      cardNote: step.cardNote,
      hand: hand ? { ...step.hand, ...handOf(change, made) } : step.hand,
    };
    run.plan = undefined; // a plan the studio was given before holds the old step: a new one is made on Approve
    // A shot that starts where this one ends takes its shape: a different shape would be stretched.
    if (change.ratio || change.orientation) {
      const ratio = made.current?.ratio || (typeof change.ratio === 'string' ? change.ratio : '');
      for (const [later, other] of run.steps.entries())
        if (other.after && other.after.step === index && other.menu?.shapes && ratio)
          void changeStep(chat, run, later, { ...changeOf('ratio', ratio), chained: true });
    }
    return true;
  } catch (e) {
    if (run.steps[index] === step) step.cardError = (e as Error).message;
    return false;
  }
}

const KIND_WORDS: Record<string, string> = { video: 'videos', image: 'pictures', audio: 'sounds' };
/** "Use for all videos in this plan": the words of a step's menu, or '' when the plan has no other step of its kind. */
export function forAllWords(run: Run, step: Step) {
  const others = run.steps.filter((x) => x !== step && x.settings && x.menu && x.kind === step.kind);
  return others.length ? `Use for all ${KIND_WORDS[step.kind || 'video'] || 'steps'} in this plan` : '';
}

/** The value a step has now of one setting. */
export function valueOf(step: Step, key: CardKey): string | number | undefined {
  if (key === 'workflow') return step.settings?.workflow;
  if (key === 'ratio') return ratioOf(step) || undefined;
  if (key === 'sound') return step.current?.sound ?? undefined;
  if (key === 'resolution') return typeof step.current?.resolution === 'number' ? step.current.resolution : undefined;
  return step.current?.duration ?? undefined;
}

/** Why a step can't take this value of a setting (said on it), or '' when it can. */
function cannot(step: Step, key: CardKey, value: string | number) {
  const menu = step.menu;
  const title = modelName(step) || 'This model';
  if (!menu) return 'This step has no such setting.';
  if (key === 'workflow') {
    const model = menu.workflows.find((w) => w.id === value);
    return !model ? 'That model is not offered for this step.' : model.why || '';
  }
  if (key === 'ratio') {
    if (step.start || step.after) return "It starts on a picture, so it keeps that picture's shape.";
    return ratiosOf(step).includes(String(value)) ? '' : `${title} has no ${value}.`;
  }
  if (key === 'sound') {
    const sound = menu.sound;
    if (!sound) return `${title} has no sound setting.`;
    if (sound.mode !== 'switch')
      return `${title} ${sound.mode === 'always' ? 'always makes sound' : 'makes no sound'}.`;
    return sound.choices.some((c) => c.id === value) ? '' : `${title} can't do that here.`;
  }
  if (key === 'resolution') return menu.resolutions.includes(Number(value)) ? '' : `${title} has no ${value}p.`;
  return menu.durations.includes(Number(value)) ? '' : `${title} can't make ${value} s.`;
}

/** The value of one setting of a step, for every other step of its kind in the plan. Those that can't take it stay as
 *  they are and say why. */
export function applyToAll(chat: AgentChat, run: Run, index: number, key: CardKey) {
  const step = run.steps[index];
  const value = step && valueOf(step, key);
  if (value === undefined) return;
  for (const [other, target] of run.steps.entries()) {
    if (other === index || !target.settings || !target.menu || target.kind !== step.kind) continue;
    if (valueOf(target, key) === value) continue;
    const why = cannot(target, key, value);
    if (why) {
      target.cardError = why;
      continue;
    }
    void changeStep(chat, run, other, changeOf(key, value), { hand: true });
  }
  chat.changed();
}

// ---------------------------------------------------------------- what I chose wins over a new plan

const KEYS: CardKey[] = ['workflow', 'ratio', 'sound', 'resolution', 'duration'];
/** Words in a note that change a setting: that setting is the agent's to choose again. */
const MENTIONS: Record<CardKey, RegExp> = {
  workflow: /\bmodel\b/i,
  ratio: /\d+\s*:\s*\d+|portrait|landscape|square|vertical|horizontal|\bratio\b|\bshape\b|\bwide\b|\btall\b/i,
  sound: /\bsound|silent|silence|\baudio\b|\bmute|\bquiet\b|\bvoice/i,
  resolution: /\d{3,4}\s*p\b|resolution|\b[1248]\s*k\b|\bhd\b/i,
  duration: /\d+(\.\d+)?\s*(s|sec|secs|seconds?|mins?|minutes?)\b|\blong(er)?\b|\bshort(er)?\b|length|duration/i,
};

const mentions = (note: string, key: CardKey, hand: Hand) =>
  MENTIONS[key].test(note) ||
  (key === 'workflow' &&
    !!hand.workflowTitle &&
    new RegExp(`\\b${hand.workflowTitle.split(/\s+/)[0].replace(/[^\w]/g, '')}\\b`, 'i').test(note));

/** The settings chosen by hand on a plan's steps that a note leaves alone. */
export function keptOf(run: Run, note: string): KeptHand[] {
  const kept: KeptHand[] = [];
  run.steps.forEach((step, index) => {
    if (!step.hand || step.skipped) return;
    const hand: Hand = {};
    for (const key of KEYS) {
      if (step.hand[key] === undefined || mentions(note, key, step.hand)) continue;
      Object.assign(
        hand,
        { [key]: step.hand[key] },
        key === 'workflow' ? { workflowTitle: step.hand.workflowTitle } : {},
      );
    }
    if (KEYS.some((k) => hand[k] !== undefined))
      kept.push({ name: step.name, index, kind: step.kind, ...(step.shot_id ? { shot_id: step.shot_id } : {}), hand });
  });
  return kept;
}

const SOUND_SAID: Record<string, string> = { on: 'with sound', off: 'silent', own_voice: 'keep my voice track' };
/** The settings kept, as the agent is told them. */
export function keptWords(kept: KeptHand[]) {
  if (!kept.length) return '';
  const lines = kept.map(({ name, index, hand }) => {
    const said = [
      hand.workflow && `model ${hand.workflowTitle || hand.workflow} (${hand.workflow})`,
      hand.ratio && `ratio ${hand.ratio}`,
      hand.sound && (SOUND_SAID[hand.sound] || hand.sound),
      hand.resolution && `${hand.resolution}p`,
      hand.duration && `${hand.duration} s`,
    ].filter(Boolean);
    return `- step ${index + 1} “${name}”: ${said.join(', ')}`;
  });
  return `Keep these settings I chose on the card, unless my words above change them:\n${lines.join('\n')}`;
}

const WORDS: Record<CardKey, string> = {
  workflow: 'model',
  ratio: 'ratio',
  sound: 'sound',
  resolution: 'resolution',
  duration: 'length',
};

/** Put the kept settings back on the new plan's steps (the same shot, else the same name, else the same place and
 *  kind), through the card's own change, so each is checked and priced by the server like any other. What a step
 *  can't take is said on it; a setting counts as chosen by hand only once the server made it. */
export function reapply(chat: AgentChat, run: Run, kept: KeptHand[]) {
  const usable = (s: Step | undefined) => !!s && !!s.settings && !!s.menu;
  for (const { name, index, kind, shot_id, hand } of kept) {
    let at = shot_id ? run.steps.findIndex((s) => s.shot_id === shot_id && usable(s)) : -1;
    if (at < 0) at = run.steps.findIndex((s) => s.name === name && usable(s));
    if (at < 0 && usable(run.steps[index]) && run.steps[index].kind === kind) at = index;
    const step = run.steps[at];
    if (!step) continue;
    const change: Record<string, unknown> = {};
    const already: Hand = {};
    const skipped: string[] = [];
    for (const key of KEYS) {
      const value = hand[key];
      if (value === undefined) continue;
      if (valueOf(step, key) === value) {
        Object.assign(already, { [key]: value }, key === 'workflow' ? { workflowTitle: hand.workflowTitle } : {});
        continue;
      }
      const why = cannot(step, key, value);
      if (why) {
        skipped.push(`your ${WORDS[key]} (${key === 'workflow' ? hand.workflowTitle || value : value}): ${why}`);
        continue;
      }
      Object.assign(change, changeOf(key, value));
    }
    step.hand = { ...step.hand, ...already };
    step.cardNote = skipped.length ? `Not kept from the plan before: ${skipped.join('; ')}` : null;
    if (Object.keys(change).length) void changeStep(chat, run, at, change, { hand: true });
  }
  void chat.save();
  chat.changed();
}
