// An organization's credits on the page (Task 5): credits belong to organizations, never to a person. The sidebar's foot
// (the bar across the top where there is no sidebar, Task 29) shows the balance of the organization shown, or on an open
// canvas the one that pays for that project (the project decides, never the page). Clicking it shows the balance, my
// own daily and monthly limits as bars (what was used, what is left, when each starts again) and one notice when I
// can't spend (Task 29). The live connection keeps it current ("orgs_credits": each organization I am in, my own use
// only).

import { useQuery } from '@tanstack/react-query';
import { useEffect, useRef, useState, useSyncExternalStore, type ReactNode } from 'react';
import { ApiError, api } from '../../../common/api';
import { CreditMark } from '../../../common/components/Icon/Icon';
import { popover } from '../../../common/components/Popover';
import { creditWord, creditsText, shortCredits, shownCredits } from '../../../common/format';
import { useCurrentOrg } from '../../orgs';
import { STOP_WORDS, spendStop } from './myLimits';
import s from './credits.module.css';

export type Standing = {
  ref?: string;
  name: string;
  role: 'owner' | 'manager' | 'member' | 'viewer' | 'admin';
  balance: number;
  day_limit: number | null;
  month_limit: number | null;
  used_today: number;
  used_month: number;
  left_today: number | null;
  left_month: number | null;
  day_resets: number;
  month_resets: number;
  day_resets_words?: string;
  month_resets_words?: string;
  switched_off?: boolean;
  day_raise?: number;
  month_raise?: number;
  /** for the Owner: the balance is under 20% of what it was after the last top-up (Task 6) */
  low?: LowBalance | null;
  /** the plan the organization has (Task 29 Fix 7, org_plan.py), or null */
  plan?: CurrentPlan | null;
};

/** The last plan a Studio admin gave the organization, as it was that day. `price_inr` and `given` come only to its
 *  Owner: the server never sends them to anyone else. `id` is null once that plan was deleted. */
export type CurrentPlan = {
  id: number | null;
  name: string;
  credits: number;
  bonus_credits: number;
  price_inr?: number;
  given?: number;
  /** the day it was given, in the studio's time zone ("27 December 2026"), with `given` */
  given_words?: string;
};

export type LowBalance = { topup: number; after: number; balance: number };

export const standingKey = (ref: string) => ['org-credits', ref];

/** What I may see of an organization's credits (GET /api/orgs/{ref}/credits; the live connection updates it). */
export function useStanding(ref: string | null) {
  return useQuery({
    queryKey: standingKey(ref ?? ''),
    queryFn: () => api<Standing>(`/api/orgs/${ref}/credits`),
    enabled: !!ref,
    staleTime: 60_000,
  });
}

// The project an open canvas is in decides who pays: its organization's ref ('' for an older project), set by the
// canvas while it is open; undefined elsewhere (the organization shown pays for work started outside a project).
let canvasPayer: string | undefined;
const listeners = new Set<() => void>();

export function useCanvasPayer(ref: string | undefined) {
  useEffect(() => {
    canvasPayer = ref;
    listeners.forEach((l) => l());
    return () => {
      canvasPayer = undefined;
      listeners.forEach((l) => l());
    };
  }, [ref]);
}

/** The organization that pays for what this page starts: the open canvas's project's, else the one shown. */
export function usePayerRef(): string | null {
  const onCanvas = useSyncExternalStore(
    (l) => {
      listeners.add(l);
      return () => listeners.delete(l);
    },
    () => canvasPayer,
  );
  const shown = useCurrentOrg();
  // a canvas of a project shared with me from an organization I am not in: I don't pay there, nor see its credits
  if (onCanvas !== undefined) return onCanvas && shown.orgs.some((o) => o.ref === onCanvas) ? onCanvas : null;
  return shown.isOlder ? null : (shown.current?.ref ?? null);
}

/** What this person may still spend now (Task 35, fix 1): the smallest of what is left today, this month and the
 *  organization's balance, and which of them it is. No limit: the balance. A Viewer spends nothing (null: no number). */
export function spendNow(d: Standing): { credits: number; by: 'day' | 'month' | 'balance' } | null {
  if (d.role === 'viewer') return null;
  let found: { credits: number; by: 'day' | 'month' | 'balance' } = { credits: Math.max(0, d.balance), by: 'balance' };
  if (d.day_limit != null && (d.left_today ?? 0) < found.credits)
    found = { credits: Math.max(0, d.left_today ?? 0), by: 'day' };
  if (d.month_limit != null && (d.left_month ?? 0) < found.credits)
    found = { credits: Math.max(0, d.left_month ?? 0), by: 'month' };
  return found;
}

/** "1,000 credits left today", "… left this month", or the balance alone ("1,000 credits"). */
export function spendWords(now: { credits: number; by: 'day' | 'month' | 'balance' }) {
  const base = `${shownCredits(now.credits)} ${creditWord(now.credits)}`;
  return now.by === 'day' ? `${base} left today` : now.by === 'month' ? `${base} left this month` : base;
}

/** "midnight" for tomorrow, else the day ("1 January"). */
export function resets(seconds: number, day = false) {
  const at = new Date(seconds * 1000);
  return day ? 'at midnight' : 'on ' + at.toLocaleDateString(undefined, { day: 'numeric', month: 'long' });
}

/** What I may spend now (Task 35, fix 1: spendNow, the smallest of what is left today, this month and the balance;
 *  the balance itself is in the panel): a button that opens the panel. Nothing in no organization (the page says what
 *  to do); for a Viewer no number, only "Credits". At the foot of the sidebar (`plain`: the number and the word, no
 *  coin), or in the bar across the top where there is none (Task 29: the coin and the number, always seen, just before
 *  the account's button; on a phone a large number is said short, "1.2M", with the whole number in its name and the
 *  panel). */
export function CreditBadge({
  className,
  wordClass,
  plain = false,
}: {
  className: string;
  wordClass: string;
  plain?: boolean;
}) {
  const ref = usePayerRef();
  const found = useStanding(ref);
  const [open, setOpen] = useState(false); // its panel is open (aria-expanded)
  if (!ref || !found.data) return null;
  const now = spendNow(found.data);
  const amount = now?.credits ?? 0;
  const low = !!found.data.low && !lowSeen(ref, found.data.low);
  // Task 29: the dot also says when I can't spend here now (a limit reached, no credits, switched off), and its name why
  const stop = spendStop(found.data);
  const why = [stop ? STOP_WORDS[stop] : '', low ? 'running low' : ''].filter(Boolean).join(', ');
  // its name starts with the words it shows ("1,000 credits left today"), so a voice can call it by them (label in name)
  const shown = now ? spendWords(now) : 'Credits';
  const short = now ? shortCredits(amount) : '';
  const tail = now?.by === 'day' ? ' left today' : now?.by === 'month' ? ' left this month' : '';
  return (
    <button
      type="button"
      className={className}
      title={`Credits of ${found.data.name}`}
      aria-label={`${shown}${short ? ` (${short})` : ''} of ${found.data.name}${why ? ', ' + why : ''}. Show your daily and monthly limits`}
      aria-haspopup="dialog"
      aria-expanded={open}
      data-testid="credit-badge"
      onClick={(e) => {
        const at = e.currentTarget; // the panel's code is fetched on the first click (panel.tsx)
        setOpen(true);
        void import('./panel').then(({ Panel }) =>
          popover(
            at,
            (close) => (
              <WhileShown gone={() => setOpen(false)}>
                <Panel ref_={ref} close={close} />
              </WhileShown>
            ),
            s.pop,
            { dialog: `Credits of ${found.data.name}` },
          ),
        );
      }}
    >
      {!plain && <CreditMark />}
      {!now ? null : short ? (
        <>
          <b className={s.full}>{shownCredits(amount)}</b>
          <b className={s.short}>{short}</b>
        </>
      ) : (
        <b>{shownCredits(amount)}</b>
      )}
      {why ? <span className={s.dot} aria-hidden="true" title={why[0].toUpperCase() + why.slice(1)} /> : null}{' '}
      <span className={wordClass}>{now ? creditWord(amount) + tail : 'Credits'}</span>
    </button>
  );
}

/** Its children, and `gone` called when they leave the page (a popover closed): the badge's aria-expanded. */
function WhileShown({ gone, children }: { gone: () => void; children: ReactNode }) {
  const last = useRef(gone);
  useEffect(() => {
    last.current = gone;
  });
  useEffect(() => () => last.current(), []);
  return <>{children}</>;
}

/** A price as the server gave it, with who pays and what is left (POST /api/estimate, /api/motion/estimate). */
export type Priced = {
  credits: number;
  balance: number | null;
  payer?: string | null;
  payer_ref?: string | null;
  payer_role?: string | null;
  left_today?: number | null;
  left_month?: number | null;
  month_resets?: number;
  month_resets_words?: string;
  /** the module's and the project's credit limits, where they have one (Task 14) */
  module_limit?: PlaceLimit | null;
  project_limit?: PlaceLimit | null;
};

/** What is left of a module's or a project's credit limit (all time, everybody together). */
export type PlaceLimit = { id: number; ref: string; name: string; limit: number; used: number; left: number };

/** "24 credits from North Films", and what is left of the module or project when under 20% of its limit (or just
 *  the credits where nobody may pay). */
export const priceWords = (q: Priced) => {
  const low = [q.module_limit, q.project_limit].find((l) => l && l.left < 0.2 * l.limit);
  return `${creditsText(q.credits)}${q.payer ? ` from ${q.payer}` : ''}${
    low ? ` · ${low === q.project_limit ? 'This project' : low.name} has ${shownCredits(low.left)} left` : ''
  }`;
};

/** The words of a module's or project's limit that stops a price (the server's module_limits words), or ''. */
function placeProblem(q: Priced) {
  const m = q.module_limit;
  if (m && q.credits > m.left)
    return m.left <= 0
      ? `${m.name} has reached its credit limit.`
      : `${m.name} has ${shownCredits(m.left)} credits left. This needs ${shownCredits(q.credits)}.`;
  const p = q.project_limit;
  if (p && q.credits > p.left)
    return p.left <= 0
      ? 'This project has reached its credit limit.'
      : `This project has ${shownCredits(p.left)} credits left. This needs ${shownCredits(q.credits)}.`;
  return '';
}

/** Which of the three stops this price, in the server's plain words, or '' when it fits (the server checks again). */
export function priceProblem(q: Priced) {
  if (q.balance == null || !q.payer) return '';
  if (q.left_today != null && q.credits > q.left_today)
    return `You have ${shownCredits(q.left_today)} credits left today in ${q.payer}. This needs ${shownCredits(q.credits)}.`;
  if (q.left_month != null && q.credits > q.left_month) {
    const on = q.month_resets_words ?? (q.month_resets ? resets(q.month_resets) : 'on the 1st');
    return q.left_month <= 0
      ? `You've reached your monthly limit in ${q.payer}. It starts again ${on}.`
      : `You have ${shownCredits(q.left_month)} credits left this month in ${q.payer}. This needs ${shownCredits(q.credits)}. It starts again ${on}.`;
  }
  const place = placeProblem(q);
  if (place) return place;
  if (q.credits > q.balance)
    return `${q.payer} has ${shownCredits(q.balance)} credits left. This needs ${shownCredits(q.credits)}. ${
      q.payer_role === 'owner' ? 'Ask the Studio admin to add credits.' : 'Ask its owner.'
    }`;
  return '';
}

// ---------------------------------------------------------------- asking for more (Task 6)

/** Which limit stopped a piece of work: the period ('module' or 'project': a module's or project's credit limit, Task
 *  14, with its id and name), the organization's ref, what it needed and what was left. */
export type LimitStop = {
  period: 'day' | 'month' | 'module' | 'project';
  org: string;
  need: number;
  left: number;
  project_id?: number;
  name?: string;
};

/** A "limit" as the studio says it (a 429's body, an agent turn's error line), checked, or null. */
export function asLimitStop(value: unknown): LimitStop | null {
  const limit = value as LimitStop | null | undefined;
  if (!limit || typeof limit.org !== 'string' || !limit.org) return null;
  if (limit.period === 'day' || limit.period === 'month') return limit;
  return (limit.period === 'module' || limit.period === 'project') && typeof limit.project_id === 'number'
    ? limit
    : null;
}

/** The limit a refused request names (a 429's "limit"), or null: the balance or anything else is not one to ask about. */
export function limitStopOf(error: unknown): LimitStop | null {
  if (!(error instanceof ApiError) || error.status !== 429) return null;
  return asLimitStop((error.body as { limit?: unknown } | null)?.limit);
}

/** The limit that stops a price shown before generating, or null (it fits, or the balance stops it: a higher limit
 *  won't help then). */
export function quoteStop(q: Priced | null | undefined): LimitStop | null {
  if (!q || q.balance == null || !q.payer_ref || q.credits > q.balance) return null;
  if (q.left_today != null && q.credits > q.left_today)
    return { period: 'day', org: q.payer_ref, need: q.credits, left: q.left_today };
  if (q.left_month != null && q.credits > q.left_month)
    return { period: 'month', org: q.payer_ref, need: q.credits, left: q.left_month };
  for (const [period, l] of [
    ['module', q.module_limit],
    ['project', q.project_limit],
  ] as const)
    if (l && q.credits > l.left)
      return { period, org: q.payer_ref, need: q.credits, left: l.left, project_id: l.id, name: l.name };
  return null;
}

/** Bumped when a project's credit limits changed (the live connection's "limits_changed"): a price shown before
 *  generating is asked again. */
export const LIMITS_REV = ['limits-rev'];
export const useLimitsRev = () =>
  useQuery({ queryKey: LIMITS_REV, queryFn: () => 0, enabled: false, initialData: 0 }).data;

/** "Ask for more", beside the words of a limit that stopped something. Opens the request window (loaded when used).
 *  A module's or project's limit stopping its organization's Owner: "Set credit limit" instead (Task 14). */
export function AskForMore({ stop, quiet = false }: { stop: LimitStop | null; quiet?: boolean }) {
  const role = useStanding(stop?.org ?? null).data?.role;
  if (!stop) return null;
  if ((stop.period === 'module' || stop.period === 'project') && role === 'owner')
    return (
      <button
        type="button"
        className={'btn small' + (quiet ? ' quiet' : '')}
        data-testid="set-credit-limit"
        onClick={() =>
          void import('./limitDialog').then((m) =>
            m.setLimitForStop(stop.project_id ?? 0, stop.name ?? '', stop.period as 'module' | 'project'),
          )
        }
      >
        Set credit limit
      </button>
    );
  return (
    <button
      type="button"
      className={'btn small' + (quiet ? ' quiet' : '')}
      data-testid="ask-for-more"
      onClick={() => void import('./askMore').then((m) => m.askForMore(stop))}
    >
      Ask for more
    </button>
  );
}

// The low balance warning is shown once per top-up: dismissed in this browser for that top-up.
export const lowKey = (ref: string, low: LowBalance) => `scene.low.${ref}.${low.topup}`;
export function lowSeen(ref: string, low: LowBalance) {
  try {
    return window.localStorage.getItem(lowKey(ref, low)) === '1';
  } catch {
    return false;
  }
}
