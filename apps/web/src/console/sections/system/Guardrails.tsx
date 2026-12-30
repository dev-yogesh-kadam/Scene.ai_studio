// The guardrails card of the System section: the studio-wide stop (new agent turns and new renders refused at once)
// with what users are told, and the limits on spending and on the agent, each in its range. GET and PUT
// /api/admin/guardrails (backend/scene/guardrails.py, docs/guardrails.md).

import { Fragment, useState } from 'react';
import { api } from '../../../common/api';
import { ask } from '../../../common/components/Dialog';
import { Field } from '../../../common/components/AuthForm';
import { useConsole, useNotice } from '../shared/context';
import { Facts, Notice, number, stamp } from '../shared/ui';
import { shownCredits } from '../../../common/format';
import { creditsInput, unitsFromTyped } from '../../../common/creditTyping';
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/components/Shared2.module.css';
import css1 from '../../../common/components/Shared3.module.css';
import css2 from '../shared/Console.module.css';
import css3 from '../../../studio/pages/create/CreatePage.module.css';
const css = classesOf(css0, css1, css2, css3);

export type Guardrails = {
  stop: { since: number; by?: string; text: string } | null;
  limits: Record<string, number>;
  ranges: Record<string, [number, number]>;
  defaults?: Record<string, number>;
  choices?: Record<string, string>; // the settings that are one of a few words (content_check_mode)
  options?: Record<string, string[]>;
};

/** What each choice is, and each of its words, in words; one the console does not know is shown by its name. `hint`:
 *  one line under it. */
export const CHOICES: Record<string, { label: string; words: Record<string, string>; hint?: string }> = {
  content_check_mode: {
    label: 'Content check of each plan (the fast model, before Approve)',
    words: {
      off: 'Off: no check',
      warn: 'Warn: a note on the plan card',
      block: 'Block: refuse what it blocks, note the rest',
    },
  },
  creative_auto_review: {
    label: 'Automatic review of big plans (a stronger model; the studio pays, not the user)',
    words: { on: 'On', off: 'Off: save the Claude usage' },
  },
  // Task 50: the background check of a finished shot against its references (backend/scene/aftercare.py)
  shot_reference_check: {
    label: 'Check shots against their references',
    words: { on: 'On', off: 'Off: no check' },
    hint:
      'Checks the pictures and clips the agent planned with NeuralCore characters, outfits, products or locations, ' +
      'or that continue another shot. The studio pays for it, not the user.',
  },
  // Task 58A: Claude Code's tool search in the agent's live sessions (claude.TOOL_SEARCH)
  agent_tool_search: {
    label: "Agent tool search (Claude Code's: tool definitions loaded when searched for)",
    words: {
      default: 'As Claude Code ships it (on)',
      off: 'Off: every tool definition in every round',
      auto: 'Auto: on once the tools pass 10 % of the context',
    },
  },
};

/** What each limit is, in words; a limit the console does not know yet is shown by its name. */
const LIMITS: Record<string, { label: string; unit?: string }> = {
  guard_plan_max: { label: 'Credits one plan may reserve', unit: 'credits' },
  guard_run_max: { label: 'Credits one long run may spend', unit: 'credits' },
  guard_job_seconds: { label: 'Longest result one job may be priced for', unit: 'seconds' },
  guard_sessions_per_user: { label: 'Live agent sessions one user may hold' },
  guard_tool_calls: { label: 'Tool calls while the agent answers one message' },
  guard_turn_seconds: { label: 'Longest one message to the agent may take', unit: 'seconds' },
  guard_pictures_call: { label: 'Pictures the agent sees in one tool result', unit: 'pictures' },
  guard_pictures_message: { label: 'Pictures the agent sees while answering one message', unit: 'pictures' },
  creative_big_job_credits: {
    label: 'A plan priced above this is a big job (brief, concept, stills first)',
    unit: 'credits',
  },
};

const isCredits = (k: string) => LIMITS[k]?.unit === 'credits';

/** A limit's number as typed: credits (one decimal) as stored units (Task 8), else the number itself. */
export function limitValue(value: string, credits = false, was?: number) {
  return credits ? (unitsFromTyped(value, { was }).units ?? NaN) : Number(value);
}

/** A range in the words of its limit: credits shown as credits, the rest as they are. */
const rangeWords = ([low, high]: [number, number], credits = false) =>
  credits ? `${shownCredits(low)} to ${shownCredits(high)}` : `${number(low)} to ${number(high)}`;

/** A limit as typed, or the reason it can't be saved: a whole number in its range (0 is "no limit" where it may be).
 *  A limit in credits is typed in credits, with one decimal at most; its range is in stored units. */
export function limitProblem(
  value: string,
  [low, high]: [number, number],
  credits = false,
  was?: number,
): string | null {
  if (credits && unitsFromTyped(value).error && !(was != null && value.trim() === creditsInput(was)))
    return value.trim() === '' || !/\d/.test(value) ? 'a number' : 'a number with at most one decimal';
  const n = limitValue(value, credits, was);
  if (value.trim() === '' || !Number.isFinite(n)) return 'a number';
  if (!Number.isInteger(n)) return credits ? 'a number with at most one decimal' : 'a whole number';
  if (n === 0 && low === 0) return null;
  if (n < low || n > high) return rangeWords([low, high], credits);
  return null;
}

export function GuardrailsCard({ g }: { g: Guardrails }) {
  const { refresh } = useConsole();
  const [text, setText] = useState(g.stop?.text ?? '');
  const [limits, setLimits] = useState(() =>
    Object.fromEntries(Object.entries(g.limits).map(([k, v]) => [k, isCredits(k) ? creditsInput(v) : String(v)])),
  );
  const { notice, run } = useNotice();
  const names = Object.keys(g.ranges);
  const problems = names
    .map((k) => [k, limitProblem(limits[k] ?? '', g.ranges[k], isCredits(k), g.limits[k])] as const)
    .filter(([, p]) => p !== null);
  const typed = (k: string) => limitValue(limits[k] ?? '', isCredits(k), g.limits[k]);
  const changed = names.filter((k) => typed(k) !== g.limits[k]);

  const put = (json: unknown, said: string) =>
    run(async () => {
      await api('/api/admin/guardrails', { method: 'PUT', json });
      await refresh();
      return said;
    });

  const stop = async () => {
    const yes = await ask({
      title: 'Stop the whole studio?',
      message:
        'Nobody can start a new message to the agent or a new render until you start it again. Renders already waiting do not start, and a running plan stops at its next step. Users are told your message.',
      confirm: 'Stop the studio',
      danger: true,
    });
    if (yes) await put({ stop: true, text }, 'Stopped. New work is refused.');
  };

  return (
    <div className={css('card')}>
      <div className={css('card-head')}>
        <h2>Guardrails</h2>
        <span className={css('pill ' + (g.stop ? 'failed' : 'done'))}>{g.stop ? 'Stopped' : 'Running'}</span>
      </div>
      <p className="muted small">
        The stop is the studio&apos;s emergency switch: it refuses new agent messages and new renders at once, for
        everyone. Maintenance (above) is for a planned restart. The limits apply to everyone but admins; changes take
        effect at once.
      </p>
      {g.stop && (
        <Facts
          pairs={[
            ['Stopped since', stamp(g.stop.since)],
            ['By', g.stop.by || '—'],
            ['Users are told', g.stop.text],
          ]}
        />
      )}
      <Field label="What users are told while it is stopped">
        <textarea
          rows={2}
          maxLength={300}
          placeholder="The studio has stopped new work for now. Try again later."
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
      </Field>
      <div className="row" style={{ marginTop: 8 }}>
        {g.stop ? (
          <>
            <button className="btn" onClick={() => void put({ stop: true, text }, 'Message saved.')}>
              Update message
            </button>
            <button className="btn primary" onClick={() => void put({ stop: false }, 'Started again.')}>
              Start the studio again
            </button>
          </>
        ) : (
          <button className="btn danger" onClick={() => void stop()}>
            Stop the studio
          </button>
        )}
      </div>
      <h3>Limits</h3>
      {names.map((k) => {
        const [low, high] = g.ranges[k];
        const about = LIMITS[k];
        const problem = limitProblem(limits[k] ?? '', g.ranges[k], isCredits(k), g.limits[k]);
        return (
          <Field key={k} label={about ? about.label + (about.unit ? ` (${about.unit})` : '') : k}>
            <input
              {...(isCredits(k)
                ? { type: 'text', inputMode: 'decimal' as const }
                : { type: 'number', min: low, max: high, step: 1 })}
              value={limits[k] ?? ''}
              aria-invalid={problem ? true : undefined}
              aria-description={`${rangeWords([low, high], isCredits(k))}${low === 0 ? ', 0: no limit' : ''}`}
              onChange={(e) => setLimits({ ...limits, [k]: e.target.value })}
            />
          </Field>
        );
      })}
      <p className="muted small" style={{ marginTop: 6 }}>
        {names
          .map((k) => {
            const [low, high] = g.ranges[k];
            const words = rangeWords([low, high], isCredits(k)).replace(' to ', '–');
            return `${LIMITS[k]?.label ?? k}: ${words}${low === 0 ? ' (0: no limit)' : ''}`;
          })
          .join(' · ')}
      </p>
      {problems.length > 0 && (
        <p className="notice error">{problems.map(([k, p]) => `${LIMITS[k]?.label ?? k} must be ${p}.`).join(' ')}</p>
      )}
      {Object.keys(g.options ?? {}).length > 0 && <h3>Checks</h3>}
      {Object.entries(g.options ?? {}).map(([k, words]) => (
        <Fragment key={k}>
          <Field label={CHOICES[k]?.label ?? k}>
            <select
              value={g.choices?.[k] ?? ''}
              onChange={(e) => void put({ choices: { [k]: e.target.value } }, 'Saved.')}
            >
              {words.map((w) => (
                <option key={w} value={w}>
                  {CHOICES[k]?.words[w] ?? w}
                </option>
              ))}
            </select>
          </Field>
          {CHOICES[k]?.hint && <p className="muted small">{CHOICES[k].hint}</p>}
        </Fragment>
      ))}
      <Notice notice={notice} />
      <button
        className="btn primary"
        style={{ marginTop: 12 }}
        disabled={problems.length > 0 || changed.length === 0}
        onClick={() => void put({ limits: Object.fromEntries(changed.map((k) => [k, typed(k)])) }, 'Limits saved.')}
      >
        Save limits
      </button>
    </div>
  );
}
