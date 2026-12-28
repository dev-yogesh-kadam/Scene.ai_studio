// The console's Credits section: what organizations hold, what was spent and refunded, and every change (of
// organizations, and the old rows of people's own credits). Credits are added to an organization in Organizations.

import { Link } from 'react-router';
import { api } from '../../../common/api';
import { Segmented } from '../../../common/components/Segmented';
import { shownCredits } from '../../../common/format';
import { useFilters, useSection } from '../shared/context';
import { ExportLink, Loaded, Person, SearchBox, Table, Tile, stamp } from '../shared/ui';
import { REASON } from './reasons';
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/components/Shared2.module.css';
import css1 from '../../../common/components/Shared3.module.css';
import css2 from '../shared/Console.module.css';
const css = classesOf(css0, css1, css2);

type Data = {
  summary: { held: number; people_held: number; charged: number; refunded: number; welcome: number; granted: number };
  events: {
    created: number;
    user_name: string;
    user_email: string;
    org_name?: string | null;
    amount: number;
    reason: string;
    model?: string | null;
    cost_usd?: number | null;
    job_name?: string;
    note?: string;
  }[];
};

export const dollars = (value: number | null | undefined) => (value == null ? '' : '$' + Number(value).toFixed(4));

export default function Credits() {
  const [s, set] = useFilters<{ reason: string; q: string }>('credits');
  const query = useSection('credits', [s.reason, s.q], () =>
    api<Data>('/api/admin/credits?' + new URLSearchParams({ reason: s.reason, q: s.q })),
  );
  return (
    <Loaded query={query}>
      {({ summary: sum, events }) => (
        <>
          <div className={css('tiles')}>
            <Tile label="Held by organizations" value={shownCredits(sum.held)} sub="what could still be spent" />
            <Tile
              label="Spent"
              value={shownCredits(sum.charged - sum.refunded)}
              sub={`${shownCredits(sum.charged)} charged · ${shownCredits(sum.refunded)} refunded`}
            />
            <Tile
              label="Added by admins"
              value={shownCredits(sum.granted)}
              sub="to organizations, less what was taken"
            />
            <Tile label="People's old credits" value={shownCredits(sum.people_held)} sub="closed at go-live" />
          </div>
          <div className={css('toolbar')}>
            <Segmented
              choices={[
                { id: '', label: 'All' },
                { id: 'generation', label: 'Charges' },
                { id: 'agent', label: 'Agent' },
                { id: 'refund', label: 'Refunds' },
                { id: 'admin grant', label: 'By admins' },
                { id: 'welcome', label: 'Sign-up (old)' },
                { id: 'invite', label: 'Invite (old)' },
                { id: 'old credits closed', label: 'Closed' },
              ]}
              current={s.reason}
              onPick={(reason) => set({ reason })}
            />
            <SearchBox placeholder="Search user" value={s.q} onChange={(q) => set({ q })} />
            <span className={css('push')} />
            <ExportLink name="credits" />
            <Link className="btn small primary" to="/organizations">
              Add credits to an organization
            </Link>
          </div>
          <div className={css('card')}>
            <Table
              head={['When', 'User', 'Organization', 'Credits', 'Reason', 'Model', 'Our cost', 'Job or note']}
              rows={events.map((e) => [
                stamp(e.created),
                <Person key="p" name={e.user_name} email={e.user_email} />,
                e.org_name || <span className="muted">Their own (old)</span>,
                <b key="b">{(e.amount > 0 ? '+' : '') + shownCredits(e.amount)}</b>,
                REASON[e.reason] || e.reason,
                e.model || '',
                dollars(e.cost_usd),
                e.job_name || e.note || '',
              ])}
              empty="No credit changes match."
            />
          </div>
          <p className="muted small" style={{ marginTop: 10 }}>
            The latest 300 changes. Export CSV gives the full history. Nobody has credits of their own any more: a
            Studio admin adds credits to an organization in Organizations.
          </p>
        </>
      )}
    </Loaded>
  );
}
