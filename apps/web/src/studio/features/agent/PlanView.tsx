// A plan: while it waits for approval, one card ("Approve 5 image generations", its numbered steps, and the bar to say
// what to change, stop, or generate them all), in the dock above the message box; once approved, what it made; turned
// down, a folded "Cancelled".

import { CreditMark, Icon } from '../../../common/components/Icon/Icon';
import { creditsText, shownCredits } from '../../../common/format';
import { cx } from '../../../common/cx';
import { approve, revise, storyboard } from './actions';
import type { AgentChat } from './chat';
import { ChangeLines, offerLater } from './ChangeCard';
import { Fold } from './Fold';
import { PlanStep } from './PlanStep';
import { makeAgain, redoOpen, unfinished } from './RedoCard';
import { AnimateBar, readyToAnimate } from './Storyboard';
import { eligible, planCount } from './shots';
import { Results } from './Takes';
import { StopSummary } from './StopSummary';
import type { Run } from './types';
import s from './Plan.module.css';
import stepCss from './PlanStep.module.css'; // Task 51B: kept out of Plan.module.css, which the first load has
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/components/Shared2.module.css';
import css1 from '../../../common/components/Shared3.module.css';
const css = classesOf(css0, css1);

/** Task 51B: how the plan is made, as the card says it beside its total. */
export const makingLabel = (making: string) => ({ draft: 'Draft', standard: 'Standard', final: 'Final' })[making] || '';

/** Task 51: the plan costs more than the brief's budget (not a limit: the card only says so, with both numbers). */
export const overBudget = (run: Run) => !!run.briefBudget && run.total > run.briefBudget;

/** The newest plan that waits for approval: its bar goes in the dock. */
export const docked = (chat: AgentChat) => [...chat.runs].reverse().find((r) => r.state === 'proposed') || null;

function ApproveBar({ chat, run }: { chat: AgentChat; run: Run }) {
  const short = run.total > chat.credits;
  const note = run.ui.note || '';
  const several = run.steps.filter((x) => !x.skipped).length > 1;
  // a change on the card is being built and priced: Generate waits for its price, never approving an old one
  const changing = run.steps.some((x) => x.updating);
  return (
    <div className={s['agent-approve']}>
      <input
        type="text"
        className={s['approve-note']}
        placeholder={
          short
            ? `Needs ${creditsText(run.total)}, you have ${shownCredits(chat.credits)}. Or say what to change…`
            : 'Or say what to change…'
        }
        aria-label="What to change in this plan"
        data-keep-typed=""
        value={note}
        onChange={(e) => chat.patch(run.ui, { note: e.target.value })}
        onKeyDown={(e) => {
          if (e.key === 'Enter' && !e.nativeEvent.isComposing) {
            e.preventDefault();
            void revise(chat, run);
          }
        }}
      />
      <span className="row">
        {eligible(run).length > 3 && (
          <button
            className="btn small quiet"
            disabled={chat.working || chat.busy || chat.boarding}
            title="Draw a cheap still for each shot first; animate the ones you keep"
            onClick={() => void storyboard(chat, run)}
          >
            Storyboard first
          </button>
        )}
        <button
          className="btn small quiet"
          title="Turn the plan down (Esc)"
          onClick={() => chat.patch(run, { state: 'dismissed' }, true)}
        >
          Stop
          <kbd className={s['esc-key']}>esc</kbd>
        </button>
        <button
          className={cx('btn small primary', !note && 'hidden')}
          disabled={chat.busy || chat.working}
          onClick={() => void revise(chat, run)}
        >
          Send change
        </button>
        <button
          className={cx('btn small', s['approval-go'], !!note && 'hidden')}
          disabled={chat.working || short || changing || run.steps.every((x) => x.skipped)}
          aria-busy={changing || undefined}
          title={changing ? 'Working out the new price…' : `The organization has ${creditsText(chat.credits)}`}
          onClick={() => void approve(chat, run).then(() => offerLater(chat, run))}
        >
          {several ? 'Generate all' : 'Generate'}
          <span className={s['approval-price']}>
            · {shownCredits(run.total)}
            <CreditMark label="credits" />
          </span>
        </button>
      </span>
    </div>
  );
}

export function ApprovalCard({ chat, run }: { chat: AgentChat; run: Run }) {
  const kind = planCount(run, true);
  const n = run.steps.filter((x) => !x.skipped).length;
  const what = kind ? `${kind} ${n === 1 ? 'generation' : 'generations'}` : n === 1 ? 'generation' : 'generations';
  const folded = !!run.ui.folded;
  return (
    <div className={cx(s.approval, folded && s.folded)}>
      <button
        type="button"
        className={s['approval-head']}
        aria-expanded={!folded}
        onClick={() => chat.patch(run.ui, { folded: !folded })}
      >
        <Icon name={kind === 'image' ? 'image' : kind === 'sound' ? 'audio' : 'film'} />
        <b>{`Approve ${n} ${what}`}</b>
        {run.making && <span className={stepCss['approval-making']}>{makingLabel(run.making)}</span>}
        <span className={cx(s['approval-chevron'], folded && s.flip)}>
          <Icon name="down" />
        </span>
      </button>
      {!folded && run.unapproved && (
        <p className="notice small" role="note">
          This uses a skill that isn't approved yet.
        </p>
      )}
      {!folded && overBudget(run) && (
        <p className="notice small" role="note" data-over-budget="">
          {`This plan is ${creditsText(run.total)}; the brief's budget is ${creditsText(run.briefBudget || 0)}.`}
        </p>
      )}
      {!folded && <ChangeLines chat={chat} run={run} />}
      {!folded && run.contentNote && (
        <p className="notice small" role="note">
          {run.contentNote}
        </p>
      )}
      {!folded && (
        <div className={s['agent-dock-steps']}>
          <ol className={s['approval-list']}>
            {run.steps.map((step, i) => (
              <PlanStep key={i} chat={chat} run={run} step={step} />
            ))}
          </ol>
        </div>
      )}
      <ApproveBar chat={chat} run={run} />
    </div>
  );
}

function Waiting({ words }: { words: string }) {
  return (
    <div className={s['turn-asking']}>
      <span className={s['turn-asking-dot']} aria-hidden="true" />
      <span>{words}</span>
    </div>
  );
}
export { Waiting };

export function PlanView({ chat, run }: { chat: AgentChat; run: Run }) {
  if (run.state === 'dismissed')
    return (
      <Fold
        chat={chat}
        glyph="film"
        title="Generation"
        sub={run.revised ? 'Changed' : 'Cancelled'}
        state={chat.stateOf(run, 'cancelled', () => ({}))}
        className="cancelled"
        body={
          <ol className={s['approval-list']}>
            {run.steps.map((step, i) => (
              <PlanStep key={i} chat={chat} run={run} step={step} />
            ))}
          </ol>
        }
      />
    );
  if (run.state === 'proposed') {
    // The newest plan waiting for approval is in the dock; the conversation only says it waits. An older one stays here.
    if (run === docked(chat)) return <Waiting words={'Waiting for your approval · ' + planCount(run)} />;
    return (
      <div className={cx(s['agent-plan'], s['approval-card'])}>
        <ApprovalCard chat={chat} run={run} />
      </div>
    );
  }
  return (
    <div className={s['agent-plan']}>
      <Results chat={chat} run={run} />
      <StopSummary chat={chat} run={run} />
      {readyToAnimate(chat, run) && !chat.working && <AnimateBar chat={chat} run={run} />}
      {/* an approved plan with steps still to carry out (it was interrupted, or a step failed): they are offered again
          for approval in the dock; once that card is put away (Not now), Resume here */}
      {redoOpen(chat, run) && <Waiting words="Waiting for your approval · the steps not made" />}
      {!redoOpen(chat, run) && unfinished(chat, run) && !chat.working && (
        <div className={s['agent-approve']}>
          <span className={css('slate-text')}>Not every step was carried out.</span>
          <button className="btn small primary" onClick={() => void makeAgain(chat, run)}>
            Resume
          </button>
        </div>
      )}
    </div>
  );
}
