// A message to the agent is a turn the studio runs by itself (backend/scene/turns.py): the page only watches it. A
// refresh, a closed page or a dropped connection stops the watching, not the agent. This is what a send and a page
// coming back (load, in useConversation) share: following a turn's lines to its end, turning that end into a run (the
// one place that does), keeping it in the conversation, and the message waiting in sessionStorage until the studio has
// it.

import { asLimitStop, type LimitStop } from '../credits/credits';
import { CREDIT_WORDS } from './oldCredits';
import { getTurn, keepTurn, openTurn, stopTurn, watchTurn, type AgentTurn } from '@scene/shared/api/agent';
import { ApiError } from '@scene/shared/api/client';
import type { Line } from '@scene/shared/api/stream';
import { approve } from './actions';
import type { AgentChat } from './chat';
import { carryOn } from './checks';
import type { Piece } from './messageParts';
import type { AccountOut, Activity, Chips, Part, Pending, Question, Run, RunContext, SkillMade, Step } from './types';
import { capped, stopRunning, upsert } from './workRows';

export const INTERRUPTED = 'Studio restarted before the agent finished. Send it again to go on.';
const UNFINISHED = 'The agent stopped before it finished. Try again.';
const LOST = 'Your message didn’t reach the studio. It is back in the box: send it again.';
const WAITS = [1000, 2000, 4000, 8000, 15000]; // ms between tries to watch again after the connection dropped
const UNSENT = 'scene.unsent.'; // sessionStorage: a message the studio has not confirmed yet, by tab

export type Answer = {
  reply: string;
  thought?: string;
  activity?: Activity[];
  seconds?: number;
  chips?: Chips;
  memory_used?: string[];
  content_note?: string;
  brief_budget?: number | null;
  making?: string;
  changes?: Run['changes'];
  unapproved_skill?: boolean;
  skills_made?: SkillMade[];
  steps: Step[];
  total: number;
  llm?: Run['llm'];
  question?: Question | null;
  questions?: Question[];
  continues?: boolean;
  context?: RunContext | null;
  direction?: string;
  balance?: number;
  account?: AgentChat['account'];
};

/** How a turn ended. `lost`: the studio never got the message (it is put back in the box). */
export type Ending =
  | { kind: 'plan'; answer: Answer }
  | { kind: 'error'; message: string; out: AccountOut | null; limit?: LimitStop | null }
  | { kind: 'stopped' }
  | { kind: 'interrupted' }
  | { kind: 'lost' };

/** What sent a message, for what Stop gives back: the box as it was, or the plan it was to change. */
export type Origin = { boxed: unknown; from?: Run };

/** A new turn's id: 22 letters, digits, - and _ (the studio takes 8 to 64). */
export function newTurnId() {
  const abc = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_';
  const bytes = new Uint8Array(22);
  crypto.getRandomValues(bytes);
  return Array.from(bytes, (b) => abc[b & 63]).join('');
}

/** The box's pieces (text and chips) from a message's parts, to give it back. */
export function piecesOf(parts: Part[]): Piece[] {
  return parts.map((p) =>
    p.id != null ? { id: p.id, name: p.name || '', kind: p.kind || '' } : String(p.text ?? ''),
  ) as Piece[];
}

/** An answer as a turn of the conversation: the one place a plan line becomes a run, for a send and for a page that
 *  came back to a turn. The chat takes the account it ran on, its notes (direction) and the balance after it. */
export function runOf(chat: AgentChat, answer: Answer, pending: Pending): Run {
  if (answer.account !== undefined) {
    chat.account = answer.account; // the account the studio ran it on: the chat's from now on
    chat.accountPick = null;
  }
  if (answer.direction) chat.direction = answer.direction; // the agent kept its notes up to date
  if (answer.balance != null) {
    chat.credits = answer.balance; // the message itself may have cost credits
    chat.env.setBalance(answer.balance);
  }
  return {
    instruction: pending.instruction,
    parts: pending.parts,
    auto: pending.auto,
    turn: pending.turn,
    reply: answer.reply,
    thought: answer.thought,
    activity: answer.activity || [],
    seconds: answer.seconds,
    chips: answer.chips || {},
    memoryUsed: answer.memory_used || [],
    contentNote: answer.content_note || '',
    ...(answer.brief_budget ? { briefBudget: answer.brief_budget } : {}),
    ...(answer.making ? { making: answer.making } : {}),
    ...(answer.changes?.length ? { changes: answer.changes } : {}),
    unapproved: !!answer.unapproved_skill,
    ...(answer.skills_made?.length ? { skillsMade: answer.skills_made } : {}),
    steps: answer.steps || [],
    total: answer.total || 0,
    state: answer.steps?.length ? 'proposed' : 'answered',
    at: Date.now(),
    ui: {},
    llm: answer.llm || null,
    question: answer.question || null,
    questions: answer.questions || [],
    continues: !!answer.continues,
    context: answer.context || null,
    credit_words: CREDIT_WORDS,
  };
}

/** A turn that failed (or that a restart interrupted), as a turn of the conversation: kept like any other. */
function failedRun(pending: Pending, reply: string, out: AccountOut | null, limit: LimitStop | null = null): Run {
  return {
    ...(limit ? { limit } : {}),
    instruction: pending.instruction,
    parts: pending.parts,
    auto: pending.auto,
    turn: pending.turn,
    reply,
    error: true,
    out,
    activity: capped(stopRunning(pending.events)), // its steps still running when it ended: stopped
    steps: [],
    total: 0,
    state: 'answered',
    at: Date.now(),
    ui: {},
    credit_words: CREDIT_WORDS,
  };
}

/** The message being answered, shown under the conversation until its turn ends. `stop` asks the studio to stop it. */
export function pendingOf(
  chat: AgentChat,
  turn: string,
  message: { instruction: string; parts: Part[]; auto: boolean },
  started = Date.now(),
): Pending {
  const controller = new AbortController();
  const pending: Pending = {
    ...message,
    turn,
    events: [],
    status: 'Thinking',
    started,
    signal: controller.signal,
    stopping: false,
    stop: () => void stopPending(chat, pending, controller),
  };
  return pending;
}

/** Stop: the studio stops the turn. One that had already ended goes on to show its answer. One the studio never got
 *  (the message is still on its way) is let go here, and asked once more a little later. */
async function stopPending(chat: AgentChat, pending: Pending, controller: AbortController) {
  if (pending.stopping || controller.signal.aborted) return;
  pending.stopping = true;
  chat.changed();
  try {
    const { state } = await stopTurn(pending.turn);
    if (state === 'stopped' || state === 'interrupted') controller.abort();
    else pending.stopping = false; // it had finished: its answer arrives
  } catch (e) {
    if (e instanceof ApiError && e.status === 404) {
      controller.abort();
      setTimeout(() => void stopTurn(pending.turn).catch(() => {}), 1500);
    } else {
      pending.stopping = false;
      chat.say(`Not stopped: ${(e as Error).message}`);
    }
  }
  chat.changed();
}

const sleep = (ms: number, signal: AbortSignal) =>
  new Promise<void>((done) => {
    const timer = setTimeout(done, ms);
    signal.addEventListener('abort', () => (clearTimeout(timer), done()), { once: true });
  });

/** The studio said no (any answer with its words, a JSON "detail"; or a status that is not the way there failing).
 *  Only no answer at all, or a proxy's 502/504 with no words of the studio's, is a dropped connection to watch again. */
function refused(e: unknown) {
  if (!(e instanceof ApiError) || e.status === 0) return false;
  const detail = (e.body as { detail?: unknown } | null)?.detail;
  if (typeof detail === 'string' && detail) return true;
  return e.status !== 502 && e.status !== 504;
}

/** Follow a turn to its end: the lines of `first` (the message's own request), then, whenever the connection drops,
 *  the turn watched again from its start, quietly, with growing waits. A turn another process of the studio runs is
 *  asked about again every few seconds. Throws only what the studio refused (the message was never a turn). */
export async function follow(
  chat: AgentChat,
  pending: Pending,
  first?: (onLine: (line: Line) => void) => Promise<void>,
): Promise<Ending> {
  let end: Ending | null = null;
  const held = { again: 0 }; // seconds: another process of the studio runs the turn, ask again then
  const onLine = (event: Line) => {
    if (event.type === 'plan') end = { kind: 'plan', answer: event as unknown as Answer };
    else if (event.type === 'error')
      end = {
        kind: 'error',
        message: String(event.message),
        out: (event.out as AccountOut | undefined) ?? null,
        limit: asLimitStop(event.limit),
      };
    else if (event.type === 'stopped' || event.type === 'interrupted') end = { kind: event.type };
    else if (event.type === 'held_elsewhere') held.again = Number(event.again) || 3;
    else if (event.type === 'status') pending.status = String(event.text);
    else if (event.type === 'draft') pending.draft = String(event.text || '');
    else upsert(pending.events, event as unknown as Activity); // a step sent again is its row updated in place
    chat.changed();
  };
  let call = first;
  let drops = 0;
  for (;;) {
    if (pending.signal.aborted) return { kind: 'stopped' };
    held.again = 0;
    try {
      if (call) await call(onLine);
      else {
        pending.events = []; // the turn's lines come again from its start
        await watchTurn(pending.turn, pending.signal, onLine);
      }
      if (end) return end;
    } catch (e) {
      if (pending.signal.aborted) return { kind: 'stopped' };
      if (!call && e instanceof ApiError && e.status === 404)
        return pending.confirmed ? { kind: 'error', message: UNFINISHED, out: null } : { kind: 'lost' };
      if (refused(e)) {
        if (call) throw e; // refused before it was a turn (the studio stopped, a limit): said as an error
        return { kind: 'error', message: (e as Error).message, out: null };
      }
    }
    call = undefined;
    // The connection dropped (or another process runs it): watch it again after a wait.
    await sleep(held.again ? held.again * 1000 : WAITS[Math.min(drops, WAITS.length - 1)], pending.signal);
    if (!held.again) drops += 1;
  }
}

/** How a turn ended, in the conversation: its run added (once: a run with its turn id is never added twice) and saved,
 *  then the turn marked kept. Stop gives the message back. Returns the run made of a plan, and whether this window is
 *  the one to carry it on (the first to keep it, after its save worked). The chat's `pending` is gone by then. */
export async function settle(chat: AgentChat, pending: Pending, end: Ending, origin: Origin | null) {
  let run: Run | null = null;
  if (end.kind === 'plan') run = runOf(chat, end.answer, pending);
  else if (end.kind === 'error') {
    if (end.out && origin?.boxed) chat.box?.restore(origin.boxed); // its account ran out: the message, to send again
    run = failedRun(pending, end.message, end.out, end.limit ?? null);
  } else if (end.kind === 'interrupted') run = failedRun(pending, INTERRUPTED, null);
  else if (origin?.from) {
    // stopped: "change this plan" gives the plan back, with the change in its note
    origin.from.state = 'proposed';
    origin.from.revised = null;
    origin.from.ui.note = pending.instruction;
  } else if (origin?.boxed && !pending.auto) chat.box?.restore(origin.boxed); // the message comes back to be changed
  forget(chat, pending.turn);
  const known = run && chat.runs.find((r) => r.turn && r.turn === pending.turn);
  if (run && !known) chat.runs.push(run);
  chat.busy = false;
  chat.pending = null;
  chat.changed(true);
  chat.box?.focus();
  if (end.kind === 'lost') {
    chat.say(LOST);
    return { run: null, first: false };
  }
  const saved = run || origin?.from ? await chat.save() : true;
  if (!saved) return { run: end.kind === 'plan' ? run : null, first: false }; // kept on the studio: added again on reload
  const first = await keep(pending.turn);
  return { run: end.kind === 'plan' ? (known ?? run) : null, first };
}

async function keep(turn: string) {
  try {
    return (await keepTurn(turn)).first;
  } catch {
    return false; // not carried on by itself from here: Approve stays
  }
}

/** A plan that came back: run at once under the permission chosen under the box, in the one window that kept it first;
 *  a turn that only saved its work goes on. Never while a skill the user uploaded is in the conversation: the studio
 *  refuses it then (api/plans.py), and the card says why. */
export function carryOnFrom(chat: AgentChat, made: Run | null, first: boolean) {
  if (!made || !first) return;
  if (
    made.steps.length &&
    !made.unapproved &&
    !chat.working &&
    made.state === 'proposed' &&
    made.total <= chat.credits
  ) {
    const mode = chat.permission().id;
    if (mode === 'all' || (mode === 'videos' && !made.steps.some((s) => s.kind === 'video')))
      void approve(chat, made, true);
  }
  if (!made.steps.length && made.continues) setTimeout(() => carryOn(chat), 1500); // it saved its work: the run goes on
}

// ---------------------------------------------------------------- the message on its way

type Unsent = { turn: string; pieces: unknown };
const unsentKey = (chat: AgentChat) => `${UNSENT}${chat.env.project() || 0}.${chat.env.session || 'main'}`;

/** Until the studio has the message, it waits in sessionStorage: a refresh in that moment puts it back in the box. */
export function remember(chat: AgentChat, turn: string, pieces: unknown) {
  try {
    sessionStorage.setItem(unsentKey(chat), JSON.stringify({ turn, pieces } satisfies Unsent));
  } catch {
    // private window or storage off: the message is only on its way
  }
}
export function forget(chat: AgentChat, turn: string) {
  try {
    const kept = JSON.parse(sessionStorage.getItem(unsentKey(chat)) || 'null') as Unsent | null;
    if (kept && kept.turn === turn) sessionStorage.removeItem(unsentKey(chat));
  } catch {
    // nothing kept
  }
}
function unsent(chat: AgentChat): Unsent | null {
  try {
    return JSON.parse(sessionStorage.getItem(unsentKey(chat)) || 'null') as Unsent | null;
  } catch {
    return null;
  }
}

// ---------------------------------------------------------------- coming back

/** The tab's open turn, asked again with growing waits while the studio does not answer (or until a message is sent
 *  here). `undefined`: no answer. */
async function openOf(chat: AgentChat): Promise<AgentTurn | null | undefined> {
  for (let tries = 0; ; tries++) {
    try {
      return (await openTurn(chat.env.project(), chat.env.session)).turn;
    } catch {
      if (chat.busy) return undefined;
      await new Promise((r) => setTimeout(r, WAITS[Math.min(tries, WAITS.length - 1)]));
      if (chat.busy) return undefined;
    }
  }
}

/** What Stop, a failure or a restart gives back for a turn a page came back to: the plan a "change this plan" message
 *  was to change (it is proposed again), or the message itself, to the box. An automatic message: nothing. */
function originOf(chat: AgentChat, turn: AgentTurn): Origin | null {
  if (turn.changes != null) {
    const from = chat.runs.find((r) => r.at === turn.changes);
    if (from) return { boxed: null, from };
  }
  return turn.auto ? null : { boxed: piecesOf(turn.parts || []) };
}

/** After the saved conversation has loaded: the tab's turn the page has not kept yet. Running: shown as the message
 *  being answered, with its work so far, and watched. Ended: its run added and kept (only kept, when a window has added
 *  it already). Stopped: kept, nothing shown. And a message that never reached the studio goes back in the box.
 *  Returns whether this window may carry the run on now (false: a turn just ended here that another window keeps). */
export async function rejoin(chat: AgentChat): Promise<boolean> {
  const turn = await openOf(chat);
  const waiting = unsent(chat);
  if (waiting && turn !== undefined) {
    if (waiting.turn === turn?.id || chat.runs.some((r) => r.turn === waiting.turn)) forget(chat, waiting.turn);
    else {
      try {
        await getTurn(waiting.turn);
        forget(chat, waiting.turn); // the studio has it
      } catch (e) {
        if (e instanceof ApiError && e.status === 404) {
          // the studio never got it: back in the box (unless something was typed there since)
          if (chat.box && !chat.box.read().text) chat.box.restore(waiting.pieces);
          forget(chat, waiting.turn);
        } // no answer: kept for the next load
      }
    }
  }
  if (!turn || chat.busy) return true;
  const message = { instruction: turn.instruction, parts: turn.parts || [], auto: turn.auto };
  const there = chat.runs.find((r) => r.turn === turn.id);
  const origin = originOf(chat, turn);
  if (there || turn.state === 'stopped') {
    // added by another window already, or stopped: only kept (a stopped change gives its plan back)
    if (!there && origin?.from && origin.from.state === 'dismissed') {
      Object.assign(origin.from, { state: 'proposed', revised: null });
      origin.from.ui.note = turn.instruction;
      if (!(await chat.save())) return false;
    }
    const first = await keep(turn.id);
    carryOnFrom(chat, there ?? null, first);
    return first;
  }
  const pending = pendingOf(chat, turn.id, message, turn.started * 1000);
  pending.confirmed = true;
  if (turn.state === 'running') {
    chat.busy = true;
    chat.pending = pending;
    chat.changed(true);
    void (async () => {
      const end = await follow(chat, pending).catch((e) => ({
        kind: 'error' as const,
        message: (e as Error).message,
        out: null,
      }));
      const { run, first } = await settle(chat, pending, end, origin);
      carryOnFrom(chat, run, first);
    })();
    return true; // busy: nothing is carried on until it ends
  }
  const end: Ending =
    turn.state === 'done' && turn.answer
      ? { kind: 'plan', answer: turn.answer as unknown as Answer }
      : turn.state === 'error'
        ? { kind: 'error', message: turn.error || UNFINISHED, out: (turn.out as AccountOut | null) ?? null }
        : turn.state === 'interrupted'
          ? { kind: 'interrupted' }
          : { kind: 'error', message: UNFINISHED, out: null };
  chat.busy = true; // nothing else is sent while it is added
  const { run, first } = await settle(chat, pending, end, origin?.from ? origin : null);
  carryOnFrom(chat, run, first);
  return first;
}
