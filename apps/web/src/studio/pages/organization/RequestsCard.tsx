// Organization settings: requests for a higher limit (Task 6), at the top of the members list. The Owner sees everyone's,
// an Admin the Members'; each is allowed for today (or this month), changed for good, or declined, and the amount can be
// changed first. Before approving, the card says what would still stop the person (the monthly limit, the balance). A
// Member sees their own latest request here. Studio sends no email: requests show only inside Studio. The live
// connection ("org_changed") keeps it current.

import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { api } from '../../../common/api';
import { shownCredits } from '../../../common/format';
import { creditsInput, unitsFromTyped } from '../../../common/creditTyping';
import { AskForMore } from '../../features/credits/credits';
import type { MyRequest } from '../../features/credits/askMore';
import { ROLE_LABEL, ORGS, type OrgRole } from '../../orgs';
import { Group, g } from '../../../common/components/Grouped';
import s from './OrganizationPage.module.css';

type Standing = {
  balance: number;
  day_limit: number | null;
  month_limit: number | null;
  used_today: number;
  used_month: number;
  left_today: number | null;
  left_month: number | null;
  day_raise: number;
  month_raise: number;
};
type Waiting = MyRequest & {
  user_id: number;
  name: string;
  email: string;
  role: OrgRole;
  asks: number;
  updated: number;
  standing: Standing;
};
type Requests = { waiting: Waiting[]; mine: MyRequest | null; mine_places?: MyRequest[] };
type Period = 'day' | 'month';
const isPlace = (period: MyRequest['period']) => period === 'module' || period === 'project';

const when = (period: MyRequest['period']) => (period === 'day' ? 'today' : 'this month');

export const requestsKey = (ref: string) => ['org', ref, 'requests'];

/** What would still stop the person after `amount` more (the server's limit_requests.still_stops, as they type). */
export function stillStops(st: Standing, period: 'day' | 'month', amount: number, org: string) {
  const after = ((period === 'day' ? st.left_today : st.left_month) ?? 0) + amount;
  const found: string[] = [];
  if (period === 'day' && st.left_month != null && st.left_month < after)
    found.push(`Their monthly limit would still stop them: ${shownCredits(st.left_month)} credits left this month.`);
  if (period === 'month' && st.left_today != null && st.left_today < after)
    found.push(`Their daily limit still holds: ${shownCredits(st.left_today)} credits left today.`);
  if (st.balance < after)
    found.push(`${org} has only ${shownCredits(st.balance)} credits left: a higher limit won't add credits.`);
  return found;
}

export function RequestsCard({ orgRef, orgName, role }: { orgRef: string; orgName: string; role: OrgRole }) {
  const found = useQuery<Requests>({
    queryKey: requestsKey(orgRef),
    queryFn: () => api<Requests>(`/api/orgs/${orgRef}/requests`),
  });
  if (found.isPending || found.isError) return null; // the rest of the page still works; it loads again when told
  const { waiting, mine } = found.data;
  const places = found.data.mine_places ?? []; // my requests about a module's limit, apart from my own limit's
  const deciding = role === 'owner' || role === 'admin';
  if (!waiting.length && !mine && !places.length && !deciding) return null;
  return (
    <Group
      title="Requests for more"
      aside={waiting.length > 0 && <span className={s.count}>{waiting.length}</span>}
      data-testid="limit-requests"
      note={
        deciding && (
          <>
            {role === 'owner'
              ? 'Members and Admins ask here when a limit stops them.'
              : 'Members ask here when a limit stops them; Admins ask the Owner.'}{' '}
            Approving raises only a limit: no credits move. Studio sends no email: requests show only inside Studio.
          </>
        )
      }
    >
      {deciding && waiting.length === 0 && (
        <div className={g.list}>
          <p className={g.row + ' ' + g.empty}>No requests waiting.</p>
        </div>
      )}
      {waiting.length > 0 && (
        <ul className={g.list} aria-label="Requests waiting">
          {waiting.map((r) =>
            isPlace(r.period) ? (
              <PlaceRequest key={r.id + ':' + r.asks} orgRef={orgRef} request={r} />
            ) : (
              <Request key={r.id + ':' + r.asks} orgRef={orgRef} orgName={orgName} request={r} />
            ),
          )}
        </ul>
      )}
      {mine && <Mine mine={mine} orgRef={orgRef} role={role} />}
      {places.map((p) => (
        <Mine key={p.id} mine={p} orgRef={orgRef} role={role} />
      ))}
    </Group>
  );
}

function Mine({ mine, orgRef, role }: { mine: MyRequest; orgRef: string; role: OrgRole }) {
  if (isPlace(mine.period)) {
    // a module's or the project's credit limit (Task 14): the Owner and Admins choose a new limit, or decline
    const place = mine.period === 'project' ? 'the project' : (mine.scope?.name ?? 'a module');
    const placeWords =
      mine.state === 'waiting'
        ? `You asked for ${shownCredits(mine.amount)} more credits for ${place}. The Owner and Admins see it in Studio.`
        : mine.state === 'allowed'
          ? `${mine.decided_by_name || 'Someone'} set the credit limit of ${place} to ${shownCredits(mine.granted)}.`
          : mine.state === 'declined'
            ? `${mine.decided_by_name || 'Someone'} declined your request for more credits for ${place}.`
            : '';
    return placeWords ? (
      <p className={s.ask} role="status" data-testid="my-request">
        {placeWords}
      </p>
    ) : null;
  }
  const period = mine.period as Period;
  const asked = `${shownCredits(mine.amount)} more ${when(period)}`;
  const words =
    mine.state === 'waiting'
      ? `You asked for ${asked}. ${role === 'admin' ? 'The Owner' : 'The Owner and Admins'} see it in Studio.`
      : mine.state === 'allowed'
        ? mine.decision === 'for_good'
          ? `${mine.decided_by_name || 'Someone'} raised your ${mine.period === 'day' ? 'daily' : 'monthly'} limit by ${shownCredits(mine.granted)} for good.`
          : `${mine.decided_by_name || 'Someone'} allowed ${shownCredits(mine.granted)} more ${mine.period === 'day' ? 'until midnight' : 'until the 1st'}.`
        : mine.state === 'declined'
          ? `${mine.decided_by_name || 'Someone'} declined your request for ${asked}.`
          : '';
  if (!words) return null;
  return (
    <p className={s.ask} role="status" data-testid="my-request">
      {words}{' '}
      {mine.state !== 'waiting' && role !== 'owner' && (
        <AskForMore stop={{ org: orgRef, period, need: 0, left: 0 }} quiet />
      )}
    </p>
  );
}

function Request({ orgRef, orgName, request }: { orgRef: string; orgName: string; request: Waiting }) {
  const client = useQueryClient();
  const [amount, setAmount] = useState(creditsInput(request.amount));
  const [choice, setChoice] = useState<'allow' | 'for_good' | 'decline'>('allow');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const st = request.standing;
  const period = request.period as Period;
  // typed in credits (one decimal), sent in stored units (Task 8); unchanged, the amount asked for
  const found = unitsFromTyped(amount, { was: request.amount });
  const typed = found.units ?? NaN;
  const valid = typed >= 1;
  const problem = found.error ?? '';
  const base = period === 'day' ? (st.day_limit ?? 0) - st.day_raise : (st.month_limit ?? 0) - st.month_raise;
  const warnings = choice === 'decline' || !valid ? [] : stillStops(st, period, typed, orgName);
  const label = {
    allow: period === 'day' ? 'Allow for today' : 'Allow for this month',
    for_good: 'Change the limit for good',
    decline: 'Decline',
  };
  const decide = () => {
    setBusy(true);
    setError('');
    api(`/api/orgs/${orgRef}/requests/${request.id}`, {
      method: 'POST',
      json: choice === 'decline' ? { choice } : { choice, amount: typed },
    }).then(
      () => {
        void client.invalidateQueries({ queryKey: ['org', orgRef] });
        void client.invalidateQueries({ queryKey: ORGS });
      },
      (err: Error) => {
        setError(err.message);
        setBusy(false);
        void client.invalidateQueries({ queryKey: requestsKey(orgRef) });
      },
    );
  };
  return (
    <li className={s.person} data-testid="limit-request">
      <span className={s.asks}>
        <b>{request.name}</b>
        <span className="muted"> · {ROLE_LABEL[request.role]}</span>
        <span>{` asks for ${shownCredits(request.amount)} more ${when(period)}`}</span>
      </span>
      {request.note && <q className={s.note}>{request.note}</q>}
      <span className="muted small">
        {`Today ${st.day_limit == null ? `${shownCredits(st.used_today)} · no limit` : `${shownCredits(st.used_today)} of ${shownCredits(st.day_limit)}`} · Month ${
          st.month_limit == null
            ? `${shownCredits(st.used_month)} · no limit`
            : `${shownCredits(st.used_month)} of ${shownCredits(st.month_limit)}`
        }`}
      </span>
      <form
        className={s.ruleForm}
        onSubmit={(e) => {
          e.preventDefault();
          decide();
        }}
      >
        <label className={s.limit}>
          <span className="label">Answer</span>
          <select
            aria-label={`Answer to ${request.name}`}
            value={choice}
            onChange={(e) => setChoice(e.target.value as typeof choice)}
          >
            <option value="allow">{label.allow}</option>
            <option value="for_good">{label.for_good}</option>
            <option value="decline">{label.decline}</option>
          </select>
        </label>
        {choice !== 'decline' && (
          <label className={s.limit}>
            <span className="label">Credits more</span>
            <input
              type="text"
              inputMode="decimal"
              aria-label={`Credits more for ${request.name}`}
              value={amount}
              onChange={(e) => setAmount(e.target.value)}
            />
          </label>
        )}
        <button
          type="submit"
          className={'btn small' + (choice === 'decline' ? '' : ' primary')}
          disabled={busy || (choice !== 'decline' && !valid)}
        >
          {label[choice]}
        </button>
      </form>
      {choice === 'for_good' && valid && (
        <span className="muted small">{`New ${period === 'day' ? 'daily' : 'monthly'} limit: ${shownCredits(base + typed)} credits. It becomes ${request.name}'s own: it no longer follows the ${ROLE_LABEL[request.role]}s' limit.`}</span>
      )}
      {choice === 'allow' && valid && (
        <span className="muted small">
          {period === 'day' ? 'Ends by itself at midnight.' : 'Ends by itself on the 1st.'}
        </span>
      )}
      {warnings.map((w) => (
        <span key={w} className={s.warning} role="note">
          {w}
        </span>
      ))}
      {(problem || error) && (
        <span className="error" role="alert">
          {problem || error}
        </span>
      )}
    </li>
  );
}

/** A request about a module's (or the project's) credit limit (Task 14): the Owner or an Admin chooses a new limit for
 *  it, or declines. "For today" isn't offered: this limit has no day. Before approving, what would still stop the
 *  person (their own limits, the balance). */
function PlaceRequest({ orgRef, request }: { orgRef: string; request: Waiting & { still_stops?: string[] } }) {
  const client = useQueryClient();
  const scope = request.scope;
  const [limit, setLimit] = useState(creditsInput((scope?.limit ?? 0) + request.amount));
  const [choice, setChoice] = useState<'for_good' | 'decline'>('for_good');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  // typed in credits (one decimal), sent in stored units (Task 8)
  const found = unitsFromTyped(limit, { was: (scope?.limit ?? 0) + request.amount });
  const typed = found.units ?? NaN;
  const valid = limit.trim() !== '' && typed >= 0;
  const problem = found.error ?? '';
  const place = request.period === 'project' ? 'the project' : (scope?.name ?? 'a module');
  const decide = () => {
    setBusy(true);
    setError('');
    api(`/api/orgs/${orgRef}/requests/${request.id}`, {
      method: 'POST',
      json: choice === 'decline' ? { choice } : { choice, limit: typed },
    }).then(
      () => {
        void client.invalidateQueries({ queryKey: ['org', orgRef] });
        void client.invalidateQueries({ queryKey: ORGS });
      },
      (err: Error) => {
        setError(err.message);
        setBusy(false);
        void client.invalidateQueries({ queryKey: requestsKey(orgRef) });
      },
    );
  };
  return (
    <li className={s.person} data-testid="limit-request">
      <span className={s.asks}>
        <b>{request.name}</b>
        <span className="muted"> · {ROLE_LABEL[request.role]}</span>
        <span>{` asks for ${shownCredits(request.amount)} more credits for ${place}`}</span>
      </span>
      {request.note && <q className={s.note}>{request.note}</q>}
      {scope && (
        <span className="muted small">
          {scope.limit == null
            ? `${shownCredits(scope.used)} used · no limit`
            : `${shownCredits(scope.used)} of ${shownCredits(scope.limit)} used, all time`}
        </span>
      )}
      <form
        className={s.ruleForm}
        onSubmit={(e) => {
          e.preventDefault();
          decide();
        }}
      >
        <label className={s.limit}>
          <span className="label">Answer</span>
          <select
            aria-label={`Answer to ${request.name}`}
            value={choice}
            onChange={(e) => setChoice(e.target.value as typeof choice)}
          >
            <option value="for_good">Set a new limit</option>
            <option value="decline">Decline</option>
          </select>
        </label>
        {choice !== 'decline' && (
          <label className={s.limit}>
            <span className="label">New limit</span>
            <input
              type="text"
              inputMode="decimal"
              aria-label={`New credit limit of ${place}`}
              value={limit}
              onChange={(e) => setLimit(e.target.value)}
            />
          </label>
        )}
        <button
          type="submit"
          className={'btn small' + (choice === 'decline' ? '' : ' primary')}
          disabled={busy || (choice !== 'decline' && !valid)}
        >
          {choice === 'decline' ? 'Decline' : 'Set limit'}
        </button>
      </form>
      {choice !== 'decline' &&
        (request.still_stops ?? []).map((w) => (
          <span key={w} className={s.warning} role="note">
            {w}
          </span>
        ))}
      {(problem || error) && (
        <span className="error" role="alert">
          {problem || error}
        </span>
      )}
    </li>
  );
}
