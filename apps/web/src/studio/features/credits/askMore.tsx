// Ask for more (Task 6): a person stopped by their daily or monthly limit in an organization asks its Owner (and, for a
// Member, its Admins) for more. How much, for today or this month, and an optional note. One waiting request per
// person and organization: asking again updates it. Studio sends no email, so the request shows only inside Studio.
// Loaded only when "Ask for more" is pressed.

import { useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { api } from '../../../common/api';
import { Field } from '../../../common/components/AuthForm';
import { DialogHead, openDialog } from '../../../common/components/Dialog';
import { classesOf } from '../../../common/cx';
import { shownCredits } from '../../../common/format';
import { creditsInput, unitsFromTyped } from '../../../common/creditTyping';
import css0 from '../../../common/components/Shared2.module.css';
import css1 from '../../../common/components/Shared3.module.css';
import { useStanding, type LimitStop } from './credits';
import s from './credits.module.css';
const css = classesOf(css0, css1);

export type MyRequest = {
  id: number;
  period: 'day' | 'month' | 'module' | 'project';
  amount: number;
  note: string;
  state: 'waiting' | 'allowed' | 'declined' | 'withdrawn';
  decision: 'allow' | 'for_good' | 'decline' | null;
  granted: number | null;
  decided_by_name?: string | null;
  /** a module's or project's credit limit (Task 14): which, its limit and use now */
  scope?: { id: number; ref: string; name: string; limit: number | null; used: number; left: number | null } | null;
};

// typed in credits (one decimal), sent in stored units (Task 8): at least 0.1 credit (1 unit)
const typedAmount = (text: string) => unitsFromTyped(text);
const amountOf = (text: string) => typedAmount(text).units ?? NaN;
const amountProblem = (text: string) => typedAmount(text).error ?? '';

/** The request window for the limit that stopped something. Resolves when it closes. */
export function askForMore(stop: LimitStop) {
  return openDialog<boolean>(
    (close) =>
      stop.period === 'module' || stop.period === 'project' ? (
        <AskPlace stop={stop} close={close} />
      ) : (
        <AskForm stop={stop} close={close} />
      ),
    {
      label: 'Ask for more',
      size: 's',
    },
  );
}

/** Ask the Owner and Admins for more of a module's (or the project's) credit limit (Task 14). They choose a new limit
 *  or decline; this limit has no day, so "for today" isn't offered. */
function AskPlace({ stop, close }: { stop: LimitStop; close: (done?: boolean | null) => void }) {
  const client = useQueryClient();
  const standing = useStanding(stop.org).data;
  const [amount, setAmount] = useState(stop.need > stop.left ? creditsInput(stop.need - stop.left) : '');
  const [note, setNote] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState<MyRequest | null>(null);
  const place = stop.period === 'project' ? 'this project' : (stop.name ?? 'this module');
  if (sent)
    return (
      <div>
        <DialogHead title="Asked" onClose={() => close(true)} />
        <p role="status">
          {`You asked for ${shownCredits(sent.amount)} more credits for ${place}. The Owner and Admins of ${standing?.name ?? 'the organization'} see your request in Studio. You can generate as soon as they raise its limit.`}
        </p>
        <p className="muted small">Studio sends no email: requests show only inside Studio.</p>
        <div className={css('dialog-buttons')}>
          <button type="button" className="btn primary" autoFocus onClick={() => close(true)}>
            Done
          </button>
        </div>
      </div>
    );
  return (
    <form
      method="dialog"
      onSubmit={(e) => {
        e.preventDefault();
        setBusy(true);
        setError('');
        api<{ mine: MyRequest }>(`/api/orgs/${stop.org}/requests`, {
          method: 'POST',
          json: { period: stop.period, project_id: stop.project_id, amount: amountOf(amount), note: note.trim() },
        }).then(
          (answer) => {
            setSent(answer.mine);
            void client.invalidateQueries({ queryKey: ['org', stop.org] });
          },
          (err: Error) => {
            setError(err.message);
            setBusy(false);
          },
        );
      }}
    >
      <DialogHead title="Ask for more" onClose={() => close()} />
      <p className="muted">
        {`Ask the Owner or an Admin to raise the credit limit of ${place}. A higher limit adds no credits to the organization.`}
      </p>
      <Field label="How many credits more">
        <input
          type="text"
          inputMode="decimal"
          required
          autoFocus
          value={amount}
          onChange={(e) => setAmount(e.target.value)}
        />
      </Field>
      <Field label="Note (optional)">
        <textarea maxLength={200} rows={3} value={note} onChange={(e) => setNote(e.target.value)} />
      </Field>
      <p className="muted small">
        {`${200 - note.length} characters left. Studio sends no email: your request shows only inside Studio.`}
      </p>
      <p className="error notice" role={error || amountProblem(amount) ? 'alert' : undefined}>
        {amountProblem(amount) || error}
      </p>
      <div className={css('dialog-buttons')}>
        <button type="button" className="btn" onClick={() => close()}>
          Cancel
        </button>
        <button type="submit" className="btn primary" disabled={busy || !(amountOf(amount) >= 1)}>
          Ask
        </button>
      </div>
    </form>
  );
}

function AskForm({ stop, close }: { stop: LimitStop; close: (done?: boolean | null) => void }) {
  const client = useQueryClient();
  const standing = useStanding(stop.org).data;
  const has = {
    day: standing ? standing.day_limit != null : true,
    month: standing ? standing.month_limit != null : true,
  };
  const asked = stop.period === 'month' ? 'month' : 'day';
  const [period, setPeriod] = useState<'day' | 'month'>(has[asked] ? asked : asked === 'day' ? 'month' : 'day');
  const [amount, setAmount] = useState(stop.need > stop.left ? creditsInput(stop.need - stop.left) : '');
  const [note, setNote] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState<MyRequest | null>(null);
  const name = standing?.name ?? 'the organization';
  if (sent)
    return (
      <div>
        <DialogHead title="Asked" onClose={() => close(true)} />
        <p role="status">
          {`You asked for ${shownCredits(sent.amount)} more credits ${sent.period === 'day' ? 'today' : 'this month'} in ${name}. ${
            standing?.role === 'admin' ? 'Its Owner' : 'Its Owner and Admins'
          } see your request in Studio. You'll see your new limit here as soon as they allow it.`}
        </p>
        <p className="muted small">Studio sends no email: requests show only inside Studio.</p>
        <div className={css('dialog-buttons')}>
          <button type="button" className="btn primary" autoFocus onClick={() => close(true)}>
            Done
          </button>
        </div>
      </div>
    );
  return (
    <form
      method="dialog"
      onSubmit={(e) => {
        e.preventDefault();
        setBusy(true);
        setError('');
        api<{ mine: MyRequest }>(`/api/orgs/${stop.org}/requests`, {
          method: 'POST',
          json: { period, amount: amountOf(amount), note: note.trim() },
        }).then(
          (answer) => {
            setSent(answer.mine);
            void client.invalidateQueries({ queryKey: ['org', stop.org] });
          },
          (err: Error) => {
            setError(err.message);
            setBusy(false);
          },
        );
      }}
    >
      <DialogHead title="Ask for more" onClose={() => close()} />
      <p className="muted">
        {`Ask ${standing?.role === 'admin' ? 'the Owner' : 'the Owner or an Admin'} of ${name} to raise your limit. A higher limit adds no credits to the organization.`}
      </p>
      {has.day && has.month && (
        <fieldset className={'field ' + s.periods}>
          <legend className="label">For</legend>
          <label>
            <input type="radio" name="period" checked={period === 'day'} onChange={() => setPeriod('day')} /> Today
          </label>{' '}
          <label>
            <input type="radio" name="period" checked={period === 'month'} onChange={() => setPeriod('month')} /> This
            month
          </label>
        </fieldset>
      )}
      <Field label={`How many credits more ${period === 'day' ? 'today' : 'this month'}`}>
        <input
          type="text"
          inputMode="decimal"
          required
          autoFocus
          value={amount}
          onChange={(e) => setAmount(e.target.value)}
        />
      </Field>
      <Field label="Note (optional)">
        <textarea maxLength={200} rows={3} value={note} onChange={(e) => setNote(e.target.value)} />
      </Field>
      <p className="muted small">
        {`${200 - note.length} characters left. Studio sends no email: your request shows only inside Studio. Asking again changes the request you have waiting.`}
      </p>
      <p className="error notice" role={error || amountProblem(amount) ? 'alert' : undefined}>
        {amountProblem(amount) || error}
      </p>
      <div className={css('dialog-buttons')}>
        <button type="button" className="btn" onClick={() => close()}>
          Cancel
        </button>
        <button type="submit" className="btn primary" disabled={busy || !(amountOf(amount) >= 1)}>
          Ask
        </button>
      </div>
    </form>
  );
}
