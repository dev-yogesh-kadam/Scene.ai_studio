// Analytics (/settings/analytics, Task 35 fix 3): the whole organization's spend today, this month and between two
// chosen dates, and spend by project. No module breakdown: that is in each project's own View analytics. Only the Owner
// and a Studio admin see it (the user's choice); GET /api/orgs/{ref}/analytics refuses everyone else. It was Organization
// settings' Usage part (#usage). Charges less refunds, by the same day and month as the limits (India time).

import { useQuery } from '@tanstack/react-query';
import { useState } from 'react';
import { api } from '../../../common/api';
import { shownCredits } from '../../../common/format';
import { ErrorBanner, Skeleton } from '../../../common/components/States';
import { FieldRow, Group, g } from '../../../common/components/Grouped';
import { OrgFrame } from './orgPage';
import s from './OrganizationPage.module.css';

type Sums = { today: number; month: number; chosen: number };
type Analytics = {
  ref: string;
  name: string;
  from: number;
  to: number;
  totals: Sums;
  projects: (Sums & { id: number | null; name: string })[];
};

const iso = (d: Date) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;

export default function OrgAnalyticsPage() {
  return <OrgFrame page="analytics">{(ref) => <OrgAnalytics key={ref} orgRef={ref} />}</OrgFrame>;
}

function OrgAnalytics({ orgRef }: { orgRef: string }) {
  const today = new Date();
  const [from, setFrom] = useState(iso(new Date(today.getFullYear(), today.getMonth(), 1)));
  const [to, setTo] = useState(iso(today));
  const found = useQuery<Analytics>({
    queryKey: ['org', orgRef, 'analytics', from, to],
    queryFn: () => api<Analytics>(`/api/orgs/${orgRef}/analytics?from=${from}&to=${to}`),
    enabled: !!from && !!to,
    placeholderData: (was) => was,
  });
  const d = found.data;
  const total = (label: string, units: number) => (
    <div className={g.row}>
      <span className={g.name}>{label}</span>
      <span className={g.value}>{`${shownCredits(units)} credits`}</span>
    </div>
  );
  return (
    <div className={g.page}>
      <div className={g.pageHead}>
        <h1>Analytics</h1>
        {d && <span className="muted">{d.name}</span>}
      </div>
      <Group title="Spend" data-testid="org-analytics" id="usage" tabIndex={-1}>
        <div className={g.list}>
          <FieldRow label="From" short>
            <input type="date" value={from} max={to} onChange={(e) => setFrom(e.target.value)} />
          </FieldRow>
          <FieldRow label="To" short>
            <input type="date" value={to} min={from} onChange={(e) => setTo(e.target.value)} />
          </FieldRow>
        </div>
        <p className={g.note}>
          The whole organization: charges less refunds, by the same day and month as the limits (India time). What each
          person spent is in Manage team; a project&apos;s modules are in its own analytics.
        </p>
        {found.isError ? (
          <ErrorBanner error={found.error} onRetry={() => void found.refetch()} />
        ) : !d ? (
          <Skeleton count={3} shape="line" />
        ) : (
          <>
            <div className={g.list}>
              {total('Today', d.totals.today)}
              {total('This month', d.totals.month)}
              {total('Chosen dates', d.totals.chosen)}
            </div>
            <Table title="By project" rows={d.projects.map((p) => ({ ...p, key: String(p.id ?? p.name) }))} />
          </>
        )}
      </Group>
    </div>
  );
}

function Table({ title, rows }: { title: string; rows: (Sums & { key: string; name: string })[] }) {
  return (
    <>
      <h3 className={g.subTitle}>{title}</h3>
      {rows.length === 0 ? (
        <div className={g.list}>
          <p className={g.row + ' ' + g.empty}>Nothing used yet.</p>
        </div>
      ) : (
        <div className={g.list + ' ' + s.tableWrap}>
          <table className={s.usage} aria-label={title}>
            <thead>
              <tr>
                <th scope="col">Project</th>
                <th scope="col">Today</th>
                <th scope="col">This month</th>
                <th scope="col">Dates</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.key}>
                  <th scope="row">{r.name}</th>
                  <td>{shownCredits(r.today)}</td>
                  <td>{shownCredits(r.month)}</td>
                  <td>{shownCredits(r.chosen)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
