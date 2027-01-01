// What a conversation with the agent is made of, as it is kept on its board (agent-<tab>): turns ("runs"), each with
// the message, what the agent did, its reply and its plan's steps. The shape is the one the classic studio saved, so
// old conversations still open, here and on the phone site; fields a newer page does not know stay on the objects.

import type { SavedStop } from './stop';
import type { CanvasJob } from '../../pages/canvas/arrange';
import type { LimitStop } from '../credits/credits';
import type { Review } from '../../../common/media/reviewWords';

/** The verdict kept with a result (Task 50: made on the server, shown as it is; common/media/reviewWords.ts). */
export type { Review };

/** One go at a shot: the step itself is the first take, retakes have this shape too. */
export type Take = {
  job?: string | null;
  made?: number | null;
  madeAt?: number; // when the page found it made: its background verdict is looked for a while after (freshVerdicts)
  madeInfo?: { duration?: number | null; width?: number | null; height?: number | null };
  madeAll?: { id: number; kind: string; name: string }[];
  queuedAt?: number | null;
  prompt?: string;
  credits?: number;
  rating?: number;
  review?: Review;
  misses?: number;
  error?: string | null;
};

export type Retake = {
  prompt: string;
  credits: number;
  why?: string;
  settings: { refs?: Record<string, unknown> } & Record<string, unknown>;
  start?: { id: number; slot: string };
  /** Task 57B: the shot is approved: the card asks this first ("Shot 4 is approved. Make another take?") */
  ask?: string;
  /** ...the approved take it would make again, and the person's yes to it (sent with the job as approved_ok) */
  approved?: number;
  yes?: boolean;
};

export type Use = { id?: number; asset?: number; name: string; kind?: string; label: string; cast?: boolean };

/** A model the card can switch a step to: priced for the step as it is now, or greyed with why it can't make it. */
export type MenuModel = {
  id: string;
  title: string;
  kind: string;
  credits?: number | null;
  why?: string;
  /** Task 34: a paid model the organization can't use now: shown last, gray with a lock, never chosen */
  locked?: 'purchase';
};
/** How a video model makes sound: a switch (its choices), or always / never (said, not offered). */
export type SoundMenu =
  { mode: 'switch'; choices: { id: string; label: string }[] } | { mode: 'always' | 'never'; label: string };

export type StepMenu = {
  workflows: MenuModel[];
  shapes?: boolean;
  ratios?: string[]; // the model's own ratios ("16:9", "4:3"); an older saved step has none: shapes then means 3
  resolutions: number[];
  durations: number[];
  sound?: SoundMenu | null;
};

/** The settings the user chose on a card by hand: they win over a new plan, unless the user's words change them. */
export type Hand = {
  workflow?: string;
  workflowTitle?: string;
  ratio?: string;
  sound?: string;
  resolution?: number;
  duration?: number;
};
/** A step's hand-set settings, carried from a plan to the one the agent makes after "say what to change". */
export type KeptHand = { name: string; index: number; kind?: string; shot_id?: string; hand: Hand };

export type Step = Take & {
  name: string;
  kind?: string;
  prompt?: string;
  facts?: string;
  workflow_title?: string;
  /** The plain name of the model it uses ("Seedance 2.5"; in a workflow of several, the chosen one), since Task 16. */
  model_name?: string;
  settings?: { workflow?: string; clips?: number; options?: Record<string, string> } & Record<string, unknown>;
  current?: {
    orientation?: string;
    resolution?: number | string;
    duration?: number;
    ratio?: string | null;
    sound?: string | null;
    resolution_text?: string;
  };
  menu?: StepMenu;
  adjusted?: string[]; // what a change could not make as asked, and what it is instead (the server says it)
  adjusted_by?: Record<string, string>; // the same notes by setting (the server keeps those that still apply)
  silent_words?: boolean; // words to be spoken in a shot that makes no sound
  /** Task 54: its model cannot run now: what to say, and the nearest usable model (made with it only on a click). */
  down?: {
    said: string;
    reason?: string;
    nearest?: { id: string; title: string; credits: number; time?: string; paid?: boolean } | null;
  };
  hand?: Hand;
  cardError?: string | null; // why a change on the card was not made (never the step's own error: Approve stays Approve)
  cardNote?: string | null; // a setting chosen by hand that the new plan could not take, and why
  uses?: Use[];
  start?: { id: number; name: string };
  after?: { step: number } | null;
  follows?: number | null;
  camera?: { shot_size?: string; angle?: string; move?: string };
  shape?: [number, number];
  shot_number?: number;
  variation?: { n: number; of: number };
  board?: string;
  keep?: { tag: string; name: string };
  phonetic?: { word: string; say: string }[];
  why?: string;
  stage?: string;
  shot_id?: string;
  proposal?: unknown;
  assemble?: unknown;
  motion?: unknown;
  sound?: unknown;
  skipped?: boolean;
  /** Task 57B: the step would make an approved shot again: the card asks first; made only with the yes (remake_yes) */
  approved_shot?: { item: number; ask: string };
  remake_yes?: number;
  open?: boolean;
  editing?: boolean;
  updating?: boolean;
  waiting?: boolean;
  rendering?: boolean;
  out?: boolean;
  kept?: boolean;
  chosen?: number | null;
  take2?: Take | null;
  earlier?: Take[];
  retake?: Retake | null;
  rolling?: Retake | null;
  rollBusy?: boolean;
  rollError?: string | null;
  info?: FoldState;
};

export type FoldState = { open?: boolean };
export type Part = { text?: string; id?: number; name?: string; kind?: string };
/** `mine`: false for an item a colleague made (maker-only actions, Export for Premiere, are not offered on it). */
export type Chip = { name: string; kind: string; link?: string; mine?: boolean; project?: number; count?: number };
export type Chips = Record<string, Chip>;
/** A row of the agent's work. A step (backend/scene/steps.py) has an id and a state, and is sent again with the same
 *  id whenever it changes; a row of an old conversation has neither, and looks as it always did. */
export type Activity = {
  type: string;
  icon?: string;
  text?: string;
  seconds?: number;
  at?: number;
  id?: string;
  tool?: string;
  state?: 'running' | 'done' | 'failed' | 'stopped';
  why?: string;
  gone?: boolean;
  safe?: string;
  /** Task 58A: on the "Read … tokens" line, the turn's rounds (names and numbers only). */
  details?: RoundDetails;
};

/** Task 58A: a turn's rounds, as agent.round_details sends them. */
export type RoundDetails = {
  rounds: number;
  tool_calls: number;
  sent_back: string[];
  cache_read: number;
  other_input: number;
  written: number;
  output: number;
  seconds: number;
  rows: {
    n: number;
    for: string;
    tools?: string[];
    input?: number;
    cache_read?: number;
    cache_write?: number;
    output?: number;
    seconds?: number;
  }[];
};
export type Question = {
  text: string;
  options: string[];
  details?: string[];
  default?: string;
  table?: { columns: string[]; rows: string[][] }; // what a batch will make (the studio's own card, batch.py)
  answer?: string;
  skipped?: boolean;
};
export type Typed = {
  text: string;
  shown: string;
  ids: number[];
  parts: Part[];
  auto?: boolean;
  from?: Run;
  keep?: KeptHand[]; // a change asked for under a plan: the settings chosen by hand, put back on the new plan
};
/** Task 52A: a plan that changes one thing on a finished shot (backend scene/change.py finish). */
export type Change = {
  item: number;
  name: string;
  way: number;
  stays: string;
  changes: string;
  how: string;
  warn: string;
  alt: string;
  later: { id: number; name: string }[];
};

export type RunUi = {
  folded?: boolean;
  note?: string;
  more?: boolean;
  saidMore?: boolean;
  work?: FoldState;
  workItems?: Record<number, FoldState>;
  after?: FoldState;
  cancelled?: FoldState;
  ask?: { at: number; picks: (string | null)[]; other: string[] };
  retakes?: { off: number[]; note: string };
  redoClosed?: boolean; // the card offering the steps not made again was put away (Not now)
  later?: number[]; // Task 52A: the later shots ticked on a change's card, to make again after (never by itself)
};

export type RunContext = {
  percent?: number;
  offer?: boolean;
  compacted?: boolean;
  compacting?: boolean;
  error?: string;
};

/** A message stopped because its Claude account can't answer (claude_takeover.py): the account, when it is back (epoch
 * seconds), and the API key offered to go on (Ask me first), if any. */
export type AccountOut = {
  account: { id: number; kind: string; label: string } | null;
  resets_at: number | null;
  offer: { id: number; kind: string; label: string } | null;
};

/** A skill the agent made for the user (backend skill_draft): its command without the slash, its row, its name. */
export type SkillMade = { id: string; row: number; title: string };

export type Run = {
  instruction: string;
  parts?: Part[];
  auto?: boolean;
  turn?: string; // the studio's turn this answers (backend/scene/turns.py): never added twice
  reply: string;
  thought?: string;
  activity?: Activity[];
  seconds?: number;
  chips?: Chips;
  memoryUsed?: string[];
  contentNote?: string; // the content check's one line on this plan (a warning, never a block)
  making?: string; // Task 51B: draft, standard or final, shown on the plan card
  briefBudget?: number | null; // Task 51: the brief's budget in credits; the card says so above Generate when the plan passes it
  changes?: Change[]; // Task 52A: the finished shots this plan changes: each one's Stays, Changes and How lines
  skillsMade?: SkillMade[]; // the user's own skills the agent made in this turn ("make this a skill", Task 37C)
  unapproved?: boolean; // a skill the user uploaded, not approved by an admin, is in this conversation: never run without Approve
  steps: Step[];
  total: number;
  state: string; // proposed, approved, answered, dismissed
  forked?: boolean; // copied from the tab this one was forked from: its credits were spent there
  at: number;
  approvedAt?: number;
  ui: RunUi;
  llm?: { credits?: number } | null;
  error?: boolean;
  limit?: LimitStop | null; // a daily or monthly limit stopped this message or its plan's approval: Ask for more (Task 6)
  out?: AccountOut | null; // the chat's Claude account ran out and nothing took over: which, when it is back, a key offered
  question?: Question | null;
  questions?: Question[];
  picks?: string[];
  questionsSent?: boolean;
  questionsSkipped?: boolean;
  queuedAnswer?: Typed;
  continues?: boolean;
  continued?: boolean;
  context?: RunContext | null;
  work?: { icon: string; text: string; at: number; credit_words?: number }[];
  credit_words?: number; // 2: saved since Task 8, its Studio sentences say credits (oldCredits.ts); none: they say units
  revised?: string | null;
  rest?: Step[];
  animated?: boolean;
  plan?: number;
  planState?: string;
  title?: string;
  seenPlan?: unknown;
  stop?: SavedStop; // what the agent's Stop did to this turn's shots (Task 42, stop.ts): kept, and corrected as they end
};

export type Pending = {
  instruction: string;
  parts: Part[];
  auto: boolean;
  turn: string; // the studio's turn being answered (turns.ts)
  stop: () => void; // asks the studio to stop it
  stopping: boolean; // Stop was pressed: waiting for the studio to say so
  signal: AbortSignal; // aborted once it is stopped: the page stops watching
  confirmed?: boolean; // the studio has the message
  events: Activity[];
  draft?: string; // the reply as it is being written: only shown, the plan line has the one that is kept
  status: string;
  started: number;
};

/** A plan the studio carries out, as the live connection and the plan routes say (backend/scene/plans.py). */
export type ServerPlan = {
  id: number;
  state: string;
  steps: { job?: string | null; waiting?: boolean; error?: string | null }[];
};

export type Spent = { video: number; image: number; audio: number; llm: number; total: number };
export type Job = CanvasJob;

export type Models = {
  list: string[];
  current: string | null;
  prices: Record<string, number>;
  byTokens: string[];
  efforts: Record<string, { levels: string[]; default: string | null }>;
  /** a ChatGPT model's card: its own words and context window (Claude's come from claudeModels) */
  details?: Record<string, { about?: string; context?: string }>;
  shown: (name: string) => string;
};
