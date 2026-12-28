// A row that folds open ("Thought for 6s", "Worked 12s · Checked the result"), and the rows of the agent's work.
// `state` keeps whether it is open, on the turn, so it stays open when the conversation is drawn again.

import { useState, type ReactNode } from 'react';
import { Icon, type IconName } from '../../../common/components/Icon/Icon';
import { cx } from '../../../common/cx';
import { Spinner } from '../../../common/components/States';
import type { AgentChat } from './chat';
import { span } from './shots';
import { useSkills } from './SkillMenu';
import type { Activity, FoldState } from './types';
import s from './Fold.module.css';

export function Fold({
  chat,
  glyph,
  glyphs,
  title,
  sub = '',
  state,
  body = null,
  className,
  stretch = false,
}: {
  chat: AgentChat;
  glyph?: IconName;
  glyphs?: IconName[];
  title: string;
  sub?: string;
  state: FoldState;
  body?: ReactNode;
  className?: 'work' | 'info' | 'cancelled' | 'nested';
  stretch?: boolean; // as wide as what holds it
}) {
  const has = Boolean(body);
  const inside = (
    <>
      {glyphs?.length ? (
        <span className={s['fold-glyphs']} aria-hidden="true">
          {glyphs.map((g) => (
            <span key={g}>
              <Icon name={g} />
            </span>
          ))}
        </span>
      ) : glyph ? (
        <Icon name={glyph} />
      ) : null}
      <span className={s['fold-title']}>{title}</span>
      {sub && <span className={s['fold-sub']}>{sub}</span>}
      {has && (
        <span className={s['fold-caret']} aria-hidden="true">
          <Icon name={state.open ? 'down' : 'right'} />
        </span>
      )}
    </>
  );
  return (
    <div className={cx(s.fold, className && s[className], state.open && s.open, stretch && s.stretch)}>
      {has ? (
        <button
          type="button"
          className={s['fold-head']}
          aria-expanded={Boolean(state.open)}
          onClick={() => chat.patch(state, { open: !state.open })}
        >
          {inside}
        </button>
      ) : (
        <div className={s['fold-head']}>{inside}</div>
      )}
      {has && state.open && <div className={s['fold-body']}>{body}</div>}
    </div>
  );
}

const WORK_ICONS: Record<string, IconName> = {
  attach: 'attachment',
  bulb: 'bulb',
  book: 'book',
  look: 'eye',
  skill: 'skill',
  retry: 'retry',
  skip: 'skip',
  plan: 'check',
  queue: 'queue',
  wait: 'clock',
  clock: 'clock',
  ready: 'film',
  check: 'check',
  warn: 'skip',
  status: 'wrench',
  search: 'search',
  code: 'pencil',
  switch: 'branch',
};

const SHOWN_FROM = 5; // seconds: a finished step shows how long it took from this long on

/** The marks of some work, one of each kind it did and at most three: what a closed fold shows before its title. */
export function glyphsOf(entries: Activity[]) {
  const names: IconName[] = [];
  for (const entry of entries) {
    const name = entry.type === 'thought' ? 'bulb' : WORK_ICONS[entry.icon ?? ''] || 'wrench';
    if (!names.includes(name)) names.push(name);
  }
  return names.slice(0, 3);
}

/** A running step's own clock: its start is the turn's start (`clock.started`, ms) and its `at` (seconds). */
export type RowClock = { now: number; started: number };

/** The rows of the agent's work. A thought among them is a fold of its own. `newFrom`: rows from here on fade in.
 *  A step (with an id) keeps its row as it changes: the running one turns a small ring in place of its icon and shows
 *  its time; a finished one shows its time from SHOWN_FROM seconds; a failed one has the skip mark in the warning
 *  colour. A row with no state (an old conversation) looks as it always did. */
// Which skill a message used, and why (Task 29 Fix 14): "Script to Video · you picked it" (api/workspace.skill_step),
// "No skill used"; the skills it loaded on its way follow it ("Loaded the skill “Craft Director”"), shown under it.
const SKILL_STEP = /^(.+?) · (you picked it|chosen by Studio.*|carried on from before in this conversation)$/;
const LOADED = /^Loaded the skill “(.+)”$/;

/** A skill's name in a step, then the rest of the step's words: a click on the name shows the skill's short
 *  description below them (a private skill of someone else's has none). */
function SkillName({ name, rest }: { name: string; rest: string }) {
  const [open, setOpen] = useState(false);
  const title = name.replace(/^“(.*)”$/, '$1');
  const { data: skills } = useSkills();
  const found = (skills || []).find((x) => x.title.split(' — ')[0] === title);
  if (!found?.desc)
    return (
      <>
        <b className={s['skill-name']}>{title}</b>
        {rest}
      </>
    );
  return (
    <>
      <button
        type="button"
        className={s['skill-name']}
        data-skill-name={found.id}
        aria-expanded={open}
        title={open ? 'Hide what it does' : 'What it does'}
        onClick={() => setOpen(!open)}
      >
        {title}
      </button>
      {rest}
      {open && <span className={s['skill-desc']}>{found.desc}</span>}
    </>
  );
}

/** The words of a row: a skill step with its name first, a skill loaded under it, or its text as it is. */
function rowWords(entry: Activity, under: string | null) {
  const text = entry.text ?? '';
  if (entry.icon !== 'skill') return text;
  const step = SKILL_STEP.exec(text);
  if (step) return <SkillName name={step[1]} rest={` · ${step[2]}`} />;
  const loaded = under ? LOADED.exec(text) : null;
  if (loaded) return <SkillName name={loaded[1]} rest={` · loaded by ${under!.replace(/^“(.*)”$/, '$1')}`} />;
  return text;
}

export function WorkRows({
  chat,
  entries,
  states,
  newFrom = Infinity,
  clock,
}: {
  chat: AgentChat;
  entries: Activity[];
  states: Record<number, FoldState>;
  newFrom?: number;
  clock?: RowClock;
}) {
  let under: string | null = null; // the skill whose step came last: a skill loaded after it shows under it
  return entries.map((entry, i) => {
    const step = entry.icon === 'skill' ? SKILL_STEP.exec(entry.text ?? '') : null;
    const sub = !step && !!under && entry.icon === 'skill' && LOADED.test(entry.text ?? '');
    const words = rowWords(entry, under);
    if (step) under = step[1];
    return entry.type === 'thought' ? (
      <Fold
        key={entry.id ?? i}
        chat={chat}
        glyph="bulb"
        title={`Thought for ${span(entry.seconds)}`}
        state={(states[i] ??= {})}
        body={entry.text ? <p className={s['fold-text']}>{entry.text}</p> : null}
        className="nested"
      />
    ) : (
      <div
        key={entry.id ?? i}
        className={cx(
          s['work-row'],
          i >= newFrom && s['row-in'],
          entry.state === 'failed' && s.failed,
          sub && s['skill-sub'],
        )}
        data-state={entry.state}
      >
        {entry.state === 'running' ? (
          <Spinner size={13} className={s['row-spinner']} />
        ) : (
          <Icon name={entry.state === 'failed' ? 'skip' : WORK_ICONS[entry.icon ?? ''] || 'wrench'} />
        )}
        <span>{words}</span>
        {entry.tool === 'thinking' && entry.state !== 'running' ? null : entry.state === 'running' && clock ? (
          <span className={s['row-time']} aria-hidden="true">
            {span((clock.now - clock.started) / 1000 - (entry.at || 0))}
          </span>
        ) : entry.state && (entry.seconds || 0) >= SHOWN_FROM ? (
          <span className={s['row-time']}>{span(entry.seconds)}</span>
        ) : null}
      </div>
    );
  });
}
