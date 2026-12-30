// The balance panel of the top bar (Task 5), fetched on the first click of the balance (credits.tsx's CreditBadge), and
// the pieces the organization pages share with it: what is left of a limit in words, and the low balance note. My
// limits as bars are myLimits.tsx's (Task 29), shared with Plan and credits.

import { useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '../../../common/api';
import { creditWord, shownCredits } from '../../../common/format';
import type { MyRequest } from './askMore';
import { AskForMore, lowKey, lowSeen, standingKey, useStanding, type LowBalance, type Standing } from './credits';
import { MyLimits, resetWords, spendStop } from './myLimits';
import { Loading } from '../../../common/components/States';
import s from './credits.module.css';

export function leftWords(left: number | null, limit: number | null) {
  return limit == null ? 'No limit' : `${shownCredits(left ?? 0)} of ${shownCredits(limit)}`;
}

export function Panel({ ref_, close }: { ref_: string; close: () => void }) {
  const found = useStanding(ref_);
  const d = found.data;
  if (found.isError) return <p className={s.line}>{(found.error as Error).message}</p>;
  if (!d) return <Loading className={s.line} />;
  // Task 29 (Fix 9): the organization and its balance; my own limits as bars; one notice, the first that is true; the
  // link to Plan and credits. My numbers only; the live connection keeps them current while it is open. The panel is
  // the one live region: nothing in it is a live region of its own, so a change is read once.
  // Task 35 (fix 1): the button shows what I may spend now; the organization's balance is here, under my limits. A
  // Viewer spends nothing: no limits, only the balance.
  return (
    <div className={s.panel} aria-live="polite">
      <div className={s.name}>{d.name}</div>
      {d.role === 'viewer' ? (
        <p className={s.line}>You only view projects here: you spend no credits.</p>
      ) : (
        <>
          <h3 className={s.limitsHead}>Your limits</h3>
          <MyLimits d={d} />
        </>
      )}
      <div className={s.balance} data-testid="panel-balance">
        <span className="muted small">Organization balance </span>
        <b>{shownCredits(d.balance)}</b> {creditWord(d.balance)}
      </div>
      <StopNotice ref_={ref_} d={d} close={close} />
      {/* a plain link: the panel is drawn outside the router (LinkClicks moves within the page) */}
      <a href="/settings/plan" className={s.plan} onClick={close}>
        Plan and credits
      </a>
    </div>
  );
}

/** The one notice, the first that is true: switched off; no credits; the daily limit reached; the monthly one; the
 *  balance running low (for the Owner, until Got it). For a limit, Ask for more (or "Request sent" while one
 *  waits: the live connection's org_changed loads my request again when it is decided); an Owner gets a link to the
 *  limits instead. */
function StopNotice({ ref_, d, close }: { ref_: string; d: Standing; close: () => void }) {
  const stop = spendStop(d);
  const limit = stop === 'day' || stop === 'month' ? stop : null;
  // my latest request for more, only once a limit stops me (the same answer the organization's page reads)
  const asked = useQuery({
    queryKey: ['org', ref_, 'requests'],
    queryFn: () => api<{ mine: MyRequest | null }>(`/api/orgs/${ref_}/requests`),
    enabled: !!limit && d.role !== 'owner',
  });
  if (!stop) return d.low && !lowSeen(ref_, d.low) ? <LowNote ref_={ref_} low={d.low} live={false} /> : null;
  if (stop === 'off') return <p className={s.warn}>Switched off for now. Ask the Studio admin.</p>;
  if (stop === 'empty')
    return (
      <p className={s.warn}>
        {d.role === 'owner'
          ? 'No credits left. Ask the Studio admin to add credits.'
          : 'The organization has no credits left. Ask its owner.'}
      </p>
    );
  const waiting = asked.data?.mine?.state === 'waiting' && asked.data.mine.period === limit;
  return (
    <div className={s.notice} data-testid="credit-notice-limit">
      <p>
        {`You've reached your ${limit === 'day' ? 'daily' : 'monthly'} limit. The organization still has credits. It starts again ${resetWords(d, limit!)}.`}
      </p>
      {d.role === 'owner' ? (
        <a href="/settings/team" className={s.plan} onClick={close}>
          Your limits, in Manage team
        </a>
      ) : waiting ? (
        <span className={s.sent}>Request sent</span>
      ) : (
        <AskForMore stop={{ org: ref_, period: limit!, need: 0, left: 0 }} quiet />
      )}
    </div>
  );
}

/** For the Owner: the balance is under 20% of what it was after the last top-up. "Got it" hides it until the
 *  next top-up. `live`: a live region of its own (not inside the balance panel, which is one already). */
export function LowNote({ ref_, low, live = true }: { ref_: string; low: LowBalance; live?: boolean }) {
  const client = useQueryClient();
  if (lowSeen(ref_, low)) return null;
  return (
    <p className={s.low} role={live ? 'status' : undefined}>
      {`Credits are running low: ${shownCredits(low.balance)} left of ${shownCredits(low.after)} after the last top-up. Ask the Studio admin to add credits.`}{' '}
      <button
        type="button"
        className="btn small quiet"
        onClick={() => {
          try {
            window.localStorage.setItem(lowKey(ref_, low), '1');
          } catch {
            // no storage here: it shows again next time
          }
          void client.invalidateQueries({ queryKey: standingKey(ref_) });
          void client.invalidateQueries({ queryKey: ['org', ref_] });
        }}
      >
        Got it
      </button>
    </p>
  );
}
