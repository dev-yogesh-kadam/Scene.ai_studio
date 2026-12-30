// The credit log of the console (Task 35A fixes 7 and 11): every organization's in the Organizations section's Credit
// log tab (with an Organization column, and the rows of people's own credits from before organizations under one
// filter), or one organization's on its page. Filtered by reason, by person or organization, and by dates in the
// studio's time zone (Today, 7 days, This month, All, or a custom first and last day), all by the server, 50 a page,
// and kept in the address. Export CSV gives every row of the same filter. GET /api/admin/credits.

import { useState } from 'react';
import { api } from '../../../common/api';
import { Segmented } from '../../../common/components/Segmented';
import { shownCredits } from '../../../common/format';
import { REASON } from '../credits/reasons';
import { useAddressFilters, useSection } from '../shared/context';
import { Loaded, Pager, Person, SearchBox, Table, number, stamp } from '../shared/ui';
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/components/Shared2.module.css';
import css1 from '../../../common/components/Shared3.module.css';
import css2 from '../shared/Console.module.css';
import css3 from './OrgPage.module.css';
const css = classesOf(css0, css1, css2, css3);

export type CreditSummary = {
  held: number;
  people_held: number;
  charged: number;
  refunded: number;
  welcome: number;
  granted: number;
};
export type CreditEvent = {
  id: number;
  created: number;
  charged_at?: number | null;
  user_name: string;
  user_email: string;
  org_ref?: string | null;
  org_name?: string | null;
  amount: number;
  reason: string;
  model?: string | null;
  workflow?: string | null;
  cost_usd?: number | null;
  job_cost_usd?: number | null;
  job_name?: string | null;
  note?: string | null;
};
export type CreditPage = {
  summary: CreditSummary;
  events: CreditEvent[];
  total: number;
  matched: number;
  page: number;
};

const DEFAULTS = { reason: '', q: '', period: 'all', start: '', end: '', offset: '0' };
type Filter = typeof DEFAULTS;

export const PERIOD_CHOICES = [
  { id: 'today', label: 'Today' },
  { id: '7d', label: '7 days' },
  { id: 'month', label: 'This month' },
  { id: 'all', label: 'All' },
  { id: 'custom', label: 'From… to…' },
];

export const dollars = (value: number | null | undefined) => (value == null ? '' : '$' + Number(value).toFixed(4));

/** The address words the server reads for one filter (the list's and its export's). */
export function creditQuery(s: Filter, org?: string) {
  const asked = new URLSearchParams({ reason: s.reason, q: s.q, period: s.period === 'custom' ? '' : s.period });
  if (s.period === 'custom') {
    asked.set('start', s.start);
    asked.set('end', s.end);
  }
  if (org) asked.set('org', org);
  return asked;
}

/** Today, 7 days, This month, All, or a first and a last day (both counted), in the studio's time zone. */
export function DateFilter({
  period,
  start,
  end,
  onChange,
}: {
  period: string;
  start: string;
  end: string;
  onChange: (changes: { period?: string; start?: string; end?: string }) => void;
}) {
  return (
    <div className="row" data-testid="date-filter" style={{ gap: 8, flexWrap: 'wrap' }}>
      <Segmented choices={PERIOD_CHOICES} current={period} onPick={(p) => onChange({ period: p })} />
      {period === 'custom' && (
        <>
          <label className="small">
            {'From '}
            <input
              type="date"
              aria-label="From"
              value={start}
              max={end || undefined}
              onChange={(e) => onChange({ start: e.target.value })}
            />
          </label>
          <label className="small">
            {'to '}
            <input
              type="date"
              aria-label="To"
              value={end}
              min={start || undefined}
              onChange={(e) => onChange({ end: e.target.value })}
            />
          </label>
        </>
      )}
    </div>
  );
}

/** The log with its filters. `org`: one organization's (its page), else every organization's (the Credit log tab). */
export function CreditLog({ org }: { org?: string }) {
  const [s, set] = useAddressFilters<Filter>(org ? 'org-log' : 'credit-log', DEFAULTS);
  const [problem, setProblem] = useState('');
  const asked = creditQuery(s, org);
  const query = useSection('credits', [org || '', asked.toString(), s.offset], () =>
    api<CreditPage>(`/api/admin/credits?${asked.toString()}&offset=${Number(s.offset) || 0}`).then(
      (got) => {
        setProblem('');
        return got;
      },
      (e: Error) => {
        setProblem(e.message);
        throw e;
      },
    ),
  );
  const change = (changes: Partial<Filter>) => set({ ...changes, offset: '0' });
  const reasons = [
    { id: '', label: 'All' },
    { id: 'generation', label: 'Charges' },
    { id: 'agent', label: 'Agent' },
    { id: 'refund', label: 'Refunds' },
    { id: 'admin grant', label: 'By admins' },
    ...(org ? [] : [{ id: 'before', label: 'Before organizations' }]),
  ];
  return (
    <div className={css('card')} data-testid={org ? 'org-credit-log' : 'credit-log'}>
      <div className={css('card-head')}>
        <h2>Credit log</h2>
        <a
          className="btn small"
          href={`/api/admin/export/credits.csv?${asked.toString()}`}
          download=""
          data-testid="credits-export"
        >
          Export CSV
        </a>
      </div>
      <div className={css('toolbar')} style={{ flexWrap: 'wrap' }}>
        <Segmented choices={reasons} current={s.reason} onPick={(reason) => change({ reason })} />
        <SearchBox
          placeholder={org ? 'Search person' : 'Search person or organization'}
          value={s.q}
          onChange={(q) => change({ q })}
        />
      </div>
      <DateFilter period={s.period} start={s.start} end={s.end} onChange={change} />
      {problem && <p className="error">{problem}</p>}
      <Loaded query={query}>
        {(data) => (
          <>
            <div style={{ marginTop: 10 }}>
              <Table
                head={[
                  'When',
                  'Person',
                  ...(org ? [] : ['Organization']),
                  'Credits',
                  'Reason',
                  'Model',
                  'Our cost',
                  'Job or note',
                ]}
                rows={data.events.map((e) => [
                  stamp(e.created),
                  <Person key="p" name={e.user_name} email={e.user_email} />,
                  ...(org
                    ? []
                    : [
                        e.org_name || (
                          <span key="o" className="muted">
                            Their own (old)
                          </span>
                        ),
                      ]),
                  <b key="b">{(e.amount > 0 ? '+' : '') + shownCredits(e.amount)}</b>,
                  REASON[e.reason] || e.reason,
                  e.model || e.workflow || '',
                  dollars(e.cost_usd ?? e.job_cost_usd),
                  e.job_name || e.note || (e.charged_at ? `for ${stamp(e.charged_at)}` : ''),
                ])}
                empty="No credit changes match."
              />
            </div>
            <p className="muted small" style={{ marginTop: 10 }} data-testid="credit-log-count">
              {`${number(data.total)} change${data.total === 1 ? '' : 's'} · ${data.matched > 0 ? '+' : ''}${shownCredits(data.matched)} credits in all`}
            </p>
            <Pager
              total={data.total}
              offset={Number(s.offset) || 0}
              onOffset={(offset) => set({ offset: String(offset) })}
            />
          </>
        )}
      </Loaded>
    </div>
  );
}
