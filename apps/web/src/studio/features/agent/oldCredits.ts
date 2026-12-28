// Studio's own sentences saved with a credit number inside, before Task 8 (1 credit = ₹1): converted WHEN SHOWN, never
// in the saved text. A turn saved since then carries `credit_words: 2`, and its sentences already say credits, so
// nothing is converted twice. Only Studio's exact sentences match: what a person or the agent's model wrote itself
// stays as it is (no guessing at numbers in free text).
import { shownCredits } from '../../../common/format';

/** The mark a turn saved since Task 8 carries: its sentences say credits, not units. */
export const CREDIT_WORDS = 2;

const N = '(\\d[\\d,]*)';
const credits = (units: string) => shownCredits(Number(units.replace(/,/g, '')));

type Rule = [RegExp, (...found: string[]) => string];

/** The reply of a plan Studio wrote itself (actions.ts: storyboard, animate). */
const REPLIES: Rule[] = [
  [
    new RegExp(`^Here are ${N} stills, one for each shot, for ${N} credits\\. Approve to draw them,`),
    (_, n, c) => `Here are ${n} stills, one for each shot, for ${credits(c)} credits. Approve to draw them,`,
  ],
  [
    new RegExp(`^Each still starts its clip: ${N} (shots?) for ${N} credits\\. Approve to make them\\.`),
    (_, n, w, c) => `Each still starts its clip: ${n} ${w} for ${credits(c)} credits. Approve to make them.`,
  ],
];

/** A turn the studio refused (credits.py DAY/MONTH/EMPTY, module_limits.py, guardrails.py), kept as its reply. */
const REFUSALS: Rule[] = [
  [
    new RegExp(`You have ${N} credits left (today|this month) in (.+?)\\. This needs ${N}\\.`, 'g'),
    (_, l, when, org, n) => `You have ${credits(l)} credits left ${when} in ${org}. This needs ${credits(n)}.`,
  ],
  [
    new RegExp(`has ${N} credits left\\. This needs ${N}\\.`, 'g'),
    (_, l, n) => `has ${credits(l)} credits left. This needs ${credits(n)}.`,
  ],
  [
    new RegExp(`This step costs ${N} credits, more than the ${N} left of what was approved`, 'g'),
    (_, c, l) => `This step costs ${credits(c)} credits, more than the ${credits(l)} left of what was approved`,
  ],
  [
    new RegExp(`This plan costs ${N} credits; one plan may cost at most ${N}\\.`, 'g'),
    (_, c, m) => `This plan costs ${credits(c)} credits; one plan may cost at most ${credits(m)}.`,
  ],
  [
    new RegExp(`This needs ${N} credits, and this run has used ${N} of the ${N} one run may use\\.`, 'g'),
    (_, c, u, m) =>
      `This needs ${credits(c)} credits, and this run has used ${credits(u)} of the ${credits(m)} one run may use.`,
  ],
];

/** A line of the work after approval (checks.ts) or of the agent's steps (api/workspace.py's big job). */
const LINES: Rule[] = [
  [new RegExp(`^(Retook “.*” on its own) · ${N} cr$`), (_, head, c) => `${head} · ${credits(c)} cr`],
  [new RegExp(`^(Making “.*” again \\(take \\d+\\)) · ${N} cr$`), (_, head, c) => `${head} · ${credits(c)} cr`],
  [
    new RegExp(`^A big job \\(${N} shots, ${N} credits\\) with no brief yet`),
    (_, n, c) => `A big job (${n} shots, ${credits(c)} credits) with no brief yet`,
  ],
];

const apply = (text: string, rules: Rule[]) =>
  rules.reduce((t, [re, to]) => t.replace(re, (...m) => to(...(m.slice(0, -2) as string[]))), text);

type Marked = { credit_words?: number; error?: boolean };

/** Whether a conversation has turns from before 1 credit became ₹1 (no mark): its message then tells the model their
 *  amounts were 10 times larger (agent.with_credits_note). Every turn made since, here or by the Director, is marked. */
export const hasOldTurns = (runs: Marked[]) => runs.some((r) => r.credit_words !== CREDIT_WORDS);

/** A turn's reply as it is shown: Studio's own old sentences in credits. */
export function replyWords(run: Marked & { reply?: string }) {
  const text = String(run.reply || '');
  if (run.credit_words === CREDIT_WORDS || !text) return text;
  return apply(text, run.error ? REFUSALS : REPLIES);
}

/** A saved line of a turn's steps or work, as it is shown. */
export function lineWords(run: Marked, text: string | null | undefined) {
  const said = String(text ?? '');
  return run.credit_words === CREDIT_WORDS || !said ? said : apply(said, LINES);
}
