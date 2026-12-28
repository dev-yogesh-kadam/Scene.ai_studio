// Organization settings: usage (Task 6). Used today, this month and between two chosen dates, by person, by project and
// by model: the Owner and Admins see everyone's, a Member only their own. Charges less refunds, counted by the same day
// and month as the limits (India time), so both always show the same number. Models by name, never by workflow.

import { useQuery } from '@tanstack/react-query';
import { useState } from 'react';
import { api } from '../../../common/api';
import { shownCredits } from '../../../common/format';
import { ErrorBanner, Skeleton } from '../../../common/components/States';
import { FieldRow, Group, g } from '../../../common/components/Grouped';
import s from './OrganizationPage.module.css';

type Sums = { today: number; month: number; chosen: number };
type Usage = {
  from: number;
  to: number;
  everyone: boolean;
  totals: Sums;
  people: (Sums & { user_id: number; name: string; email: string | null; member: boolean })[];
  projects: (Sums & { id: number | null; name: string })[];
  models: (Sums & { name: string })[];
};

const iso = (d: Date) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;

export function UsageCard({ orgRef }: { orgRef: string }) {
  const today = new Date();
  const [from, setFrom] = useState(iso(new Date(today.getFullYear(), today.getMonth(), 1)));
  const [to, setTo] = useState(iso(today));
  const found = useQuery<Usage>({
    queryKey: ['org', orgRef, 'usage', from, to],
    queryFn: () => api<Usage>(`/api/orgs/${orgRef}/usage?from=${from}&to=${to}`),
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
    <Group title="Usage" data-testid="org-usage" id="usage" tabIndex={-1}>
      <div className={g.list}>
        <FieldRow label="From" short>
          <input type="date" value={from} max={to} onChange={(e) => setFrom(e.target.value)} />
        </FieldRow>
        <FieldRow label="To" short>
          <input type="date" value={to} min={from} onChange={(e) => setTo(e.target.value)} />
        </FieldRow>
      </div>
      <p className={g.note}>
        {d && !d.everyone
          ? 'Your own use here: charges less refunds. The Owner and Admins see everyone’s.'
          : 'Charges less refunds, by the same day and month as the limits (India time).'}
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
          <Table
            title={d.everyone ? 'By person' : 'You'}
            rows={d.people.map((p) => ({ ...p, key: String(p.user_id), name: p.member ? p.name : `${p.name} (left)` }))}
          />
          <Table title="By project" rows={d.projects.map((p) => ({ ...p, key: String(p.id ?? p.name) }))} />
          <Table title="By model" rows={d.models.map((m) => ({ ...m, key: m.name }))} />
        </>
      )}
    </Group>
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
          <table className={s.usage}>
            <thead>
              <tr>
                <th scope="col">Name</th>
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
