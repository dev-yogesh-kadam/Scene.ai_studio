// Plan and credits (/settings/plan, Task 15; Task 29 Fix 7): which plan the organization has, the credit plans, and my
// usage and limits. Nothing can be bought yet: no payment, checkout, order, saved request or email. Only a page to look
// at, and one Contact sales button that says it is coming soon.
//
// In this order: Current plan (the last plan a Studio admin gave the organization shown now, orgs.tsx: its name and
// credits for everyone, its price before GST and the date it was given for the Owner and Admins only, as the server
// sends them; beside it the balance and what was used this month); Credit plans (GET /api/credit-plans, the active
// ones of the console's Credit packages, lowest price first, the one it has marked "Current plan"; a plan no longer
// offered shows only in Current plan); Usage and limits (used today and this month, and my own limits as the balance
// panel's bars, myLimits.tsx); Contact sales. The organization's numbers: GET /api/orgs/{ref}/credits (kept live).
// Its Owner and Admins also see what everyone used (GET /api/orgs/{ref}/usage, Task 6); a Member's page asks for
// nothing but their own. One centred column of grouped lists (Task 26, A4).

import { useQuery } from '@tanstack/react-query';
import { useEffect, useRef, useState } from 'react';
import { api } from '../../../common/api';
import { Group, g } from '../../../common/components/Grouped';
import { ErrorBanner, Skeleton } from '../../../common/components/States';
import { creditWord, rupees, shownCredits, tabTitle } from '../../../common/format';
import { useStanding, type CurrentPlan, type Standing } from '../../features/credits/credits';
import { MyLimits } from '../../features/credits/myLimits';
import { useCurrentOrg } from '../../orgs';
import s from './PlanPage.module.css';

/** A plan as its card shows it. Credits are stored units (Task 8): shown through format.ts. */
export type Plan = {
  id: number;
  name: string;
  price_inr: number;
  credits: number;
  bonus_credits: number;
  description: string;
  popular: boolean;
};

export const COMING_SOON = 'Contact sales is coming soon.';

/** What Contact sales does, in this one place, so a real one can replace it later. For now it sends nothing, saves
 *  nothing and opens nothing: it only says, for a few seconds, that it is coming. */
export function contactSales(say: (words: string) => void) {
  say(COMING_SOON);
}

const credits = (units: number) => `${shownCredits(units)} ${creditWord(units)}`;
const usedWords = (units: number | undefined) => (units == null ? '…' : credits(units));

export default function PlanPage() {
  useEffect(() => tabTitle('Plan and credits'), []);
  const shown = useCurrentOrg();
  const ref = shown.current && !shown.isOlder ? shown.current.ref : null;
  const standing = useStanding(ref);
  const d = ref ? standing.data : undefined;
  let current;
  if (shown.loading) current = <Skeleton count={2} shape="line" />;
  else if (shown.error) current = <ErrorBanner error={shown.error} onRetry={shown.retry} />;
  else if (shown.none)
    current = (
      <div className={g.list}>
        <p className={g.row} data-testid="plan-no-org">
          Create or join an organization to use credits.
        </p>
      </div>
    );
  else if (!ref)
    current = (
      <div className={g.list}>
        <p className={g.row} data-testid="plan-older">
          Older projects belong to no organization. Pick an organization in your account menu to see its plan and
          credits.
        </p>
      </div>
    );
  else if (standing.isError) current = <ErrorBanner error={standing.error} onRetry={() => void standing.refetch()} />;
  else if (!d) current = <Skeleton count={2} shape="line" />;
  else current = <Current d={d} orgRef={ref} />;
  return (
    <div className={g.page}>
      <div className={g.pageHead}>
        <h1>Plan and credits</h1>
      </div>
      <Group
        title="Current plan"
        titleId="plan-current-title"
        aside={d ? <span className={g.aside + ' ' + s.orgName}>{d.name}</span> : null}
      >
        {current}
      </Group>
      <Plans current={d?.plan ?? null} />
      {ref && d ? <Usage d={d} orgRef={ref} /> : null}
      <ContactSales />
    </div>
  );
}

type Totals = { totals: { today: number; month: number } };

/** What everyone used (the Owner and Admins), or my own use (a Member: the page never asks for anybody else's). */
function useUsed(d: Standing, orgRef: string) {
  const everyone = d.role === 'owner' || d.role === 'admin';
  const usage = useQuery({
    queryKey: ['org', orgRef, 'usage', 'plan'],
    queryFn: () => api<Totals>(`/api/orgs/${orgRef}/usage`),
    enabled: everyone,
  });
  return { everyone, used: everyone ? usage.data?.totals : { today: d.used_today, month: d.used_month } };
}

/** The plans on offer (GET /api/credit-plans): one query for the cards and for Current plan. */
function useCreditPlans() {
  return useQuery({
    queryKey: ['credit-plans'],
    queryFn: () => api<{ plans: Plan[] }>('/api/credit-plans'),
    staleTime: 60_000,
  });
}

/** How the plan on offer now differs from what was given (renamed or repriced in Pricing since), in one line, or ''.
 *  What was given stays as it was (the server keeps it); the card shows the plan as it is offered now. */
export function changedWords(given: CurrentPlan, offered: Plan | undefined) {
  if (!offered) return '';
  const renamed = offered.name !== given.name;
  const repriced = given.price_inr != null && Math.abs(offered.price_inr - given.price_inr) > 0.005;
  if (!renamed && !repriced) return '';
  // the prices only where the price given is known (the Owner and Admins): a Member's page never names it
  const at = (value: number) => (given.price_inr != null ? ` at ${rupees(value)}` : '');
  return `Given as ${given.name}${at(given.price_inr ?? 0)}. Now offered as ${offered.name}${at(offered.price_inr)}.`;
}

function Current({ d, orgRef }: { d: Standing; orgRef: string }) {
  const { everyone, used } = useUsed(d, orgRef);
  const plan = d.plan ?? null;
  const offered = useCreditPlans().data?.plans.find((p) => plan?.id != null && p.id === plan.id);
  return (
    <div className={s.current} data-testid="plan-current">
      <div className={s.currentPlan}>{plan ? <PlanFacts plan={plan} offered={offered} /> : <NoPlan />}</div>
      <dl className={s.currentNumbers} data-testid="plan-standing">
        <div>
          <dt>Balance</dt>
          <dd className={s.balance}>
            <b>{shownCredits(d.balance)}</b> {creditWord(d.balance)}
          </dd>
        </div>
        <div>
          <dt>{everyone ? 'Used this month, everyone' : 'You used this month'}</dt>
          <dd>{usedWords(used?.month)}</dd>
        </div>
      </dl>
    </div>
  );
}

function PlanFacts({ plan, offered }: { plan: CurrentPlan; offered: Plan | undefined }) {
  const total = plan.credits + plan.bonus_credits;
  const changed = changedWords(plan, offered);
  return (
    <>
      <h3 className={s.currentName} data-testid="plan-current-name">
        {plan.name}
      </h3>
      <p className={s.currentLine}>
        <b>{credits(total)}</b>
        {plan.bonus_credits > 0 ? (
          <span className={s.bonus}>{` · includes ${shownCredits(plan.bonus_credits)} bonus`}</span>
        ) : null}
      </p>
      {/* only for the Owner and Admins: the server sends a Member neither */}
      {plan.price_inr != null ? (
        <p className={s.currentLine} data-testid="plan-current-price">{`${rupees(plan.price_inr)} before GST`}</p>
      ) : null}
      {plan.given_words ? (
        <p className={s.currentMuted} data-testid="plan-current-given">{`Given on ${plan.given_words}`}</p>
      ) : null}
      {changed ? (
        <p className={s.currentMuted} data-testid="plan-current-changed">
          {changed}
        </p>
      ) : null}
    </>
  );
}

function NoPlan() {
  return (
    <>
      <h3 className={s.currentName} data-testid="plan-none">
        No plan yet
      </h3>
      <p className={s.currentMuted}>The Studio admin gives a plan with its credits.</p>
    </>
  );
}

function Plans({ current }: { current: CurrentPlan | null }) {
  const found = useCreditPlans();
  let body;
  if (found.isError) body = <ErrorBanner error={found.error} onRetry={() => void found.refetch()} />;
  else if (!found.data) body = <Skeleton count={3} shape="line" />;
  else if (!found.data.plans.length)
    body = (
      <div className={g.list}>
        <p className={g.row} data-testid="plans-soon">
          Plans are coming soon.
        </p>
      </div>
    );
  else
    body = (
      <>
        <ul className={s.plans} data-testid="plans">
          {[...found.data.plans]
            .sort((a, b) => a.price_inr - b.price_inr || a.id - b.id)
            .map((p) => (
              <PlanCard key={p.id} plan={p} current={current?.id === p.id ? current : null} />
            ))}
        </ul>
        <p className={g.note} data-testid="plans-closed">
          Buying online isn’t open yet.
        </p>
      </>
    );
  return (
    <Group title="Credit plans" titleId="plans-title">
      {body}
    </Group>
  );
}

function PlanCard({ plan, current }: { plan: Plan; current: CurrentPlan | null }) {
  const total = plan.credits + plan.bonus_credits;
  return (
    <li
      className={s.plan + (current ? ' ' + s.isCurrent : plan.popular ? ' ' + s.popular : '')}
      data-testid="plan-card"
      aria-current={current ? 'true' : undefined}
    >
      <div className={s.planHead}>
        <h3>{plan.name}</h3>
        {current ? (
          <span className={s.mark + ' ' + s.currentMark}>Current plan</span>
        ) : plan.popular ? (
          <span className={s.mark}>Popular</span>
        ) : null}
      </div>
      <div className={s.price}>
        <b>{rupees(plan.price_inr)}</b>
        <span className="muted small">before GST · one time</span>
      </div>
      <div className={s.credits}>
        <span>
          <b>{shownCredits(total)}</b> {creditWord(total)}
        </span>
        {plan.bonus_credits > 0 ? (
          <span
            className={s.bonus}
          >{`includes ${shownCredits(plan.bonus_credits)} bonus ${creditWord(plan.bonus_credits)}`}</span>
        ) : null}
      </div>
      {plan.description ? <p className={s.description}>{plan.description}</p> : null}
      {/* renamed in Pricing since it was given: the card says so, so the two names read as one plan */}
      {current && current.name !== plan.name ? (
        <p className={s.givenAs} data-testid="plan-card-given-as">{`Yours was given as ${current.name}`}</p>
      ) : null}
    </li>
  );
}

function Usage({ d, orgRef }: { d: Standing; orgRef: string }) {
  const { everyone, used } = useUsed(d, orgRef);
  return (
    <Group
      title="Usage and limits"
      titleId="plan-usage-title"
      data-testid="plan-usage"
      note={
        d.role === 'owner'
          ? 'Credits belong to the organization. The Studio admin adds them. 1 credit is ₹1 before GST.'
          : 'Credits belong to the organization. Your limits are set by its Owner or Admins. 1 credit is ₹1 before GST.'
      }
    >
      <dl className={g.list}>
        <div className={g.row}>
          <dt className={g.name}>{everyone ? 'Used today, everyone' : 'You used today'}</dt>
          <dd className={g.value}>{usedWords(used?.today)}</dd>
        </div>
        <div className={g.row}>
          <dt className={g.name}>{everyone ? 'Used this month, everyone' : 'You used this month'}</dt>
          <dd className={g.value}>{usedWords(used?.month)}</dd>
        </div>
      </dl>
      {/* my own limits, as the balance panel shows them (Fix 9's bars, one shared component) */}
      <div className={s.myLimits} data-testid="plan-my-limits">
        <h3 className={s.myLimitsHead}>Your limits</h3>
        <MyLimits d={d} />
      </div>
      {d.switched_off ? <p className={'error ' + s.alert}>Switched off for now. Ask the Studio admin.</p> : null}
    </Group>
  );
}

function ContactSales() {
  const [said, setSaid] = useState('');
  const timer = useRef<number | undefined>(undefined);
  useEffect(() => () => window.clearTimeout(timer.current), []);
  const say = (words: string) => {
    setSaid(words);
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setSaid(''), 4000);
  };
  return (
    <section className={g.group + ' ' + s.sales} aria-label="Contact sales">
      <div className={g.list}>
        <div className={g.row}>
          <p className={g.name}>Need more credits or a plan for a bigger team?</p>
          <button type="button" className="btn small" data-testid="contact-sales" onClick={() => contactSales(say)}>
            Contact sales
          </button>
        </div>
      </div>
      <p className={s.said} role="status" aria-live="polite" data-testid="contact-sales-said">
        {said}
      </p>
    </section>
  );
}
