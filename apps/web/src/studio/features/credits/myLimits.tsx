// My own daily and monthly limits in an organization (Task 29, Fix 9), as the balance panel and Plan and credits show
// them: for each period its name, "120 of 500 used", a thin bar filled by what was used, "380 left" and when it starts
// again. The bar is the accent colour, the warning colour from 80% and the bad colour at the limit, and the words say
// the same ("Almost used", "Limit reached"), so colour is never the only sign. No limit: "No limit" and what was used,
// no bar. A limit of 0: "You can't spend here", the bar full.

import { shownCredits } from '../../../common/format';
import { resets, type Standing } from './credits';
import s from './limits.module.css';

type Period = 'day' | 'month';

/** What stops this person spending in the organization now, the first that is true, or null. */
export function spendStop(d: Standing): 'off' | 'empty' | Period | null {
  if (d.switched_off) return 'off';
  if (d.balance <= 0) return 'empty';
  if (d.day_limit != null && (d.left_today ?? 0) <= 0) return 'day';
  if (d.month_limit != null && (d.left_month ?? 0) <= 0) return 'month';
  return null;
}

/** The same stop in a few words, for the balance's name ("daily limit reached"). */
export const STOP_WORDS = {
  off: 'switched off',
  empty: 'no credits left',
  day: 'daily limit reached',
  month: 'monthly limit reached',
} as const;

/** "at midnight" or "on 1 January": when a period starts again, in the studio's time zone's words. */
export function resetWords(d: Standing, period: Period) {
  return period === 'day'
    ? (d.day_resets_words ?? resets(d.day_resets, true))
    : (d.month_resets_words ?? resets(d.month_resets));
}

function OnePeriod({ d, period }: { d: Standing; period: Period }) {
  const name = period === 'day' ? 'Today' : 'This month';
  const limit = period === 'day' ? d.day_limit : d.month_limit;
  const used = period === 'day' ? d.used_today : d.used_month;
  const left = period === 'day' ? d.left_today : d.left_month;
  const raise = period === 'day' ? d.day_raise : d.month_raise;
  if (limit == null)
    return (
      <div className={s.period} data-testid={`my-limit-${period}`}>
        <div className={s.periodHead}>
          <b>{name}</b>
          <span>No limit</span>
        </div>
        <div className={s.periodFoot}>{`${shownCredits(used)} used`}</div>
      </div>
    );
  const share = limit > 0 ? Math.min(1, used / limit) : 1;
  const state = limit <= 0 || share >= 1 ? 'reached' : share >= 0.8 ? 'almost' : 'ok';
  const usedText = limit <= 0 ? "You can't spend here" : `${shownCredits(used)} of ${shownCredits(limit)} used`;
  const stateWords = limit <= 0 ? '' : state === 'reached' ? 'Limit reached' : state === 'almost' ? 'Almost used' : '';
  return (
    <div className={s.bar + ' ' + s.period} data-state={state} data-testid={`my-limit-${period}`}>
      <div className={s.periodHead}>
        <b>{name}</b>
        <span>{usedText}</span>
      </div>
      <span
        className={s.track}
        role="meter"
        aria-label={`${name}, your limit`}
        aria-valuemin={0}
        aria-valuemax={Math.max(limit, 1)}
        aria-valuenow={limit > 0 ? Math.min(used, limit) : 1}
        aria-valuetext={`${usedText}${stateWords ? ', ' + stateWords : ''}`}
      >
        <span className={s.fill} style={{ width: `${Math.round(share * 100)}%` }} />
      </span>
      <div className={s.periodFoot}>
        <span>
          {limit > 0 ? `${shownCredits(left ?? 0)} left` : ''}
          {stateWords ? <span className={s.state}>{`${limit > 0 ? ' · ' : ''}${stateWords}`}</span> : null}
        </span>
        <span>{`Starts again ${resetWords(d, period)}`}</span>
      </div>
      {raise ? (
        <div
          className={s.periodFoot}
        >{`Includes ${shownCredits(raise)} allowed for ${period === 'day' ? 'today' : 'this month'}`}</div>
      ) : null}
    </div>
  );
}

/** Today and This month, one under the other. */
export function MyLimits({ d }: { d: Standing }) {
  return (
    <div className={s.periods}>
      <OnePeriod d={d} period="day" />
      <OnePeriod d={d} period="month" />
    </div>
  );
}
