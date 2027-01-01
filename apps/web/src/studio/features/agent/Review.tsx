// What the check of a shot says, and the questions of the newest turn. Task 50: the server checks a shot that can be
// compared (its NeuralCore references, the shot it continues) in the background; here only the verdict kept with each
// result is shown. A clear problem not answered yet is one line under the shot, with the reference and the frame side
// by side, and Keep it, Make again or Use as new reference (nothing starts before the click). Small issues show only
// when the shot is opened. Number keys pick on the question card, Enter goes, Esc skips.

import { useEffect, useRef, useState, type KeyboardEvent as ReactKeyboardEvent } from 'react';
import { answerReview, makeReference, reviewItem } from '@scene/shared/api/agent';
import { Icon } from '../../../common/components/Icon/Icon';
import { ask } from '../../../common/components/Dialog';
import { shownCredits } from '../../../common/format';
import { cx } from '../../../common/cx';
import { answer, skipQuestions } from './actions';
import type { AgentChat } from './chat';
import { retake } from './checks';
import { startChange } from './ChangeCard';
import { NOTE_KINDS, OTHER, noteShown, questionsOf, referenceOf, takesOf } from './shots';
import type { Retake, Review, Run, Step, Take } from './types';
import s from './Ask.module.css';
import r from './Results.module.css';
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/components/Shared.module.css';
import css1 from '../../../common/components/Shared3.module.css';
const css = classesOf(css0, css1);

/** The clear problems of a shot's results that nobody has answered yet: one note each (a verdict is about one take). */
export function ShotNote({ chat, run, step }: { chat: AgentChat; run: Run; step: Step }) {
  if (!NOTE_KINDS.includes(step.kind ?? '')) return null; // pictures only: clips are held for Tasks 51/52; a sound says its own line
  const all = takesOf(step);
  const open = all.filter((t) => t.made && noteShown(t.review));
  if (!open.length) return null;
  return (
    <>
      {open.map((t) => (
        <CheckNote
          key={t.made as number}
          chat={chat}
          run={run}
          step={step}
          take={t}
          n={all.length > 1 ? all.indexOf(t) + 1 : 0}
        />
      ))}
    </>
  );
}

type Priced = { retake: Retake | null; refused?: string };

/** One clear problem: what is wrong in plain words (both sides named), the reference beside the frame, and what the
 *  person may do about it. Someone else's conversation (or a viewer) sees it without buttons. */
function CheckNote({ chat, run, step, take, n }: { chat: AgentChat; run: Run; step: Step; take: Take; n: number }) {
  const review = take.review as Review;
  const item = take.made as number;
  const reference = referenceOf(review);
  const acts = !chat.readOnly;
  // the priced retake of a verdict the server kept (its background check's, or the agent's): no new check is made for
  // it, nothing is queued; an older verdict with neither is offered no retake here (Roll again still makes one)
  const reusable = review.by === 'auto' || !!review.basis;
  const [priced, setPriced] = useState<Priced | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {
    if (!acts || !reusable) return;
    let gone = false;
    reviewItem<{ retake?: Retake | null; retake_refused?: string }>({ item }).then(
      (found) => !gone && setPriced({ retake: found.retake ?? null, refused: found.retake_refused }),
      () => !gone && setPriced({ retake: null }),
    );
    return () => {
      gone = true;
    };
  }, [acts, reusable, item]);
  const answered = (verdict: Review) => chat.patch(take, { review: verdict }, true);
  const act = async (what: () => Promise<void>) => {
    setBusy(true);
    setError('');
    try {
      await what();
    } catch (e) {
      setError((e as Error).message);
    }
    setBusy(false);
  };
  const keep = () => act(async () => answered((await answerReview<Review>(item, 'keep')).verdict));
  const plan = priced?.retake;
  const makeAgain = () =>
    act(async () => {
      if (!plan || chat.working) return;
      // Task 57B: an approved shot is made again only with the person's yes, said by this click (as Roll again's)
      chat.patch(step, { retake: plan.ask ? { ...plan, yes: true } : plan });
      await retake(chat, run, step);
      if (step.take2?.job) answered((await answerReview<Review>(item, 'retake')).verdict);
    });
  const asReference = () =>
    act(async () => {
      if (!reference?.asset) return;
      const sure = await ask({
        title: `Use this picture as the new “${reference.name}”?`,
        message: `Later shots are compared with it. The old picture stays in NeuralCore as “${reference.name} (earlier)”.`,
        confirm: 'Use as new reference',
      });
      if (sure) answered((await makeReference<Review>(item, reference.asset)).verdict);
    });
  return (
    <div className={cx(r['agent-review'], r.failed, r['check-note'])} role="note" aria-label="A clear problem">
      <p className={r['check-line']}>
        {n > 0 && <b>{`Take ${n}: `}</b>}
        {review.problem || 'The check found a clear problem.'}
      </p>
      <div className={r['check-pair']}>
        {reference && (
          <figure>
            <img src={reference.url} alt={reference.name} loading="lazy" />
            <figcaption>{reference.name}</figcaption>
          </figure>
        )}
        <figure>
          <img src={`/api/library/${item}/poster`} alt={step.name} loading="lazy" />
          <figcaption>This result</figcaption>
        </figure>
      </div>
      {acts && (
        <div className={cx('row', r['check-acts'])}>
          {plan?.ask && <span className="small">{plan.ask}</span>}
          <button type="button" className="btn small" disabled={busy} onClick={() => void keep()}>
            Keep it
          </button>
          {plan && (
            <button
              type="button"
              className="btn small primary"
              disabled={busy || chat.working || plan.credits > chat.credits}
              title={plan.why || 'Make it again with the fixed prompt'}
              onClick={() => void makeAgain()}
            >
              {`${plan.ask ? 'Yes, make again' : 'Make again'} · ${shownCredits(plan.credits)} cr`}
            </button>
          )}
          {/* Task 52A: the change starts with the fault filled in, the result attached */}
          <button
            type="button"
            className="btn small quiet"
            disabled={busy || chat.working}
            onClick={() =>
              startChange(chat, { id: item, name: step.name, kind: step.kind || 'image' }, review.problem || '')
            }
          >
            Fix this
          </button>
          {step.kind === 'image' && reference?.asset && (
            <button type="button" className="btn small quiet" disabled={busy} onClick={() => void asReference()}>
              Use as new reference
            </button>
          )}
          {priced?.refused && <span className="small muted">{priced.refused}</span>}
          {error && <span className="small error">{error}</span>}
        </div>
      )}
    </div>
  );
}

/** What is happening to a shot's retake, in quiet words. */
export function ReviewNote({ step }: { step: Step }) {
  const all = takesOf(step);
  const newest = all[all.length - 1];
  if (newest !== step && !newest.made && !newest.error)
    return (
      <div className={cx(r['agent-review'], r.checking)}>
        <i className={css('cell-mark stepping')} />
        {`Making take ${all.length}…`}
      </div>
    );
  if (newest !== step && newest.error)
    return <div className={r['agent-review']}>{`Take ${all.length} could not be made: ${newest.error}`}</div>;
  return step.kept && step.review && !step.review.passed && all.length === 1 ? (
    <div className={r['agent-review']}>Kept as it is.</div>
  ) : null;
}

/** The card for the questions of the newest turn: one at a time, numbered options (what each does under it, the
 *  recommended one marked), and always one more, "Something else", to write an answer of one's own. */
export function AskCard({ chat, run }: { chat: AgentChat; run: Run }) {
  const list = questionsOf(run);
  const ui = chat.stateOf(run, 'ask', () => ({
    at: 0,
    picks: list.map((q) => q.default || null),
    other: list.map(() => ''),
  }));
  const q = list[ui.at];
  const last = ui.at === list.length - 1;
  const other = useRef<HTMLInputElement>(null);
  const answerOf = (i: number) => (ui.picks[i] === OTHER ? ui.other[i].trim() : ui.picks[i]);
  const ready = list.every((_, i) => answerOf(i));
  const setPick = (value: string | null) => ui.picks.map((p, i) => (i === ui.at ? value : p));
  const choose = (option: string) => {
    chat.patch(ui, { picks: setPick(option), at: option !== OTHER && !last ? ui.at + 1 : ui.at });
    if (option === OTHER) other.current?.focus();
  };
  const submit = () => {
    if (ready && !chat.busy)
      answer(
        chat,
        run,
        list.map((_, i) => answerOf(i) as string),
      );
  };
  const skip = () => {
    skipQuestions(chat, run);
    chat.box?.focus();
  };
  const keys = (e: ReactKeyboardEvent) => {
    if ((e.target as Element).matches('input')) return;
    const n = Number(e.key);
    if (n >= 1 && n <= q.options.length) {
      e.preventDefault();
      choose(q.options[n - 1]);
    } else if (n === q.options.length + 1) {
      e.preventDefault();
      choose(OTHER);
    } else if (e.key === 'Enter') {
      e.preventDefault();
      submit();
    } else if (e.key === 'Escape') {
      e.preventDefault();
      skip();
    }
  };
  return (
    <div className={s['ask-card']} role="group" aria-label="A question from the agent" tabIndex={-1} onKeyDown={keys}>
      <div className={s['ask-head']}>
        <Icon name="chat" />
        <b>{q.text}</b>
        {list.length > 1 && <span className={s['ask-count']}>{`${ui.at + 1} of ${list.length}`}</span>}
      </div>
      {q.table && q.table.rows.length > 0 && (
        <div className={s['ask-table']}>
          <table>
            <thead>
              <tr>
                {q.table.columns.map((c) => (
                  <th key={c}>{c}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {q.table.rows.map((row, i) => (
                <tr key={i}>
                  {row.map((cell, j) => (
                    <td key={j}>{cell}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <div className={s['ask-options']} role="radiogroup">
        {q.options.map((option, i) => (
          <button
            key={option}
            type="button"
            role="radio"
            aria-checked={ui.picks[ui.at] === option}
            className={cx(s['ask-option'], ui.picks[ui.at] === option && s.on)}
            onClick={() => choose(option)}
            onDoubleClick={() => {
              if (last) submit();
            }}
          >
            <span className={s['ask-num']}>{`${i + 1}.`}</span>
            <span className={s['ask-words']}>
              <b>
                {option}
                {q.default === option && (
                  <i className={s['ask-rec']} title="Recommended">
                    REC
                  </i>
                )}
              </b>
              {q.details?.[i] && <span className={s['ask-detail']}>{q.details[i]}</span>}
            </span>
          </button>
        ))}
        <label className={cx(s['ask-option'], s['ask-other'], ui.picks[ui.at] === OTHER && s.on)}>
          <span className={s['ask-num']}>{`${q.options.length + 1}.`}</span>
          <input
            ref={other}
            type="text"
            placeholder="Something else"
            aria-label="Your own answer"
            value={ui.other[ui.at]}
            onChange={(e) => {
              const text = e.target.value;
              chat.patch(ui, {
                other: ui.other.map((x, i) => (i === ui.at ? text : x)),
                picks: setPick(text.trim() ? OTHER : ui.picks[ui.at] === OTHER ? null : ui.picks[ui.at]),
              });
            }}
            onFocus={() => {
              if (ui.other[ui.at].trim()) chat.patch(ui, { picks: setPick(OTHER) });
            }}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.nativeEvent.isComposing) {
                e.preventDefault();
                if (ui.other[ui.at].trim() && !last) chat.patch(ui, { at: ui.at + 1 });
                else submit();
              }
              if (e.key === 'Escape') {
                e.preventDefault();
                skip();
              }
            }}
          />
        </label>
      </div>
      <div className={s['ask-foot']}>
        {list.length > 1 && (
          <button
            type="button"
            className="btn small quiet"
            disabled={ui.at === 0}
            onClick={() => chat.patch(ui, { at: ui.at - 1 })}
          >
            Back
          </button>
        )}
        {list.length > 1 && !last && (
          <button
            type="button"
            className="btn small quiet"
            disabled={!answerOf(ui.at)}
            onClick={() => chat.patch(ui, { at: ui.at + 1 })}
          >
            Next
          </button>
        )}
        <span style={{ flex: 1 }} />
        <button type="button" className="btn small quiet" onClick={skip}>
          Skip<kbd>esc</kbd>
        </button>
        {last && (
          <button type="button" className="btn small primary" disabled={!ready || chat.busy} onClick={submit}>
            {chat.generating() ? 'Send when ready' : 'Submit'}
            <kbd>↵</kbd>
          </button>
        )}
      </div>
    </div>
  );
}
