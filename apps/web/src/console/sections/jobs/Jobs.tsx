// The console's Jobs section: everyone's jobs by status, and the drawer of one. Task 35A fix 16: an Organization filter
// (each organization, or "No organization" for the older jobs) and a Project filter listing that organization's
// projects, with their columns; the status, search and both filters are in the address, and Export CSV follows them.

import { useQuery } from '@tanstack/react-query';
import { useState } from 'react';
import { api } from '../../../common/api';
import { Segmented } from '../../../common/components/Segmented';
import { useAddressFilters, useReads, useSection } from '../shared/context';
import { Loaded, Pager, Person, Pill, SearchBox, Table, ago, number, span } from '../shared/ui';
import { shownCredits } from '../../../common/format';
import { JobDrawer } from './JobDrawer';
import { took } from './TimeSpent';
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/components/Shared2.module.css';
import css1 from '../../../common/components/Shared3.module.css';
import css2 from './Jobs.module.css';
import css3 from '../shared/Console.module.css';
const css = classesOf(css0, css1, css2, css3);

type Row = {
  id: string;
  name: string;
  workflow: string;
  user_name: string;
  user_email: string;
  status: string;
  clip: number;
  clips: number;
  step: number;
  steps: number;
  node: string;
  explained?: string;
  error?: string;
  summary?: string;
  started: number | null;
  finished: number | null;
  created: number;
  cost: number;
  org_ref?: string | null;
  org_name?: string | null;
  project_id?: number | null;
  project_name?: string | null;
  slowest_step?: string | null; // Task 56: the recorded step that took longest
  slowest_seconds?: number | null;
};
type Filters = {
  organizations: { ref: string; name: string; deleted: number | null }[];
  projects: { id: number; ref: string; name: string; jobs: number; deleted?: boolean }[];
};
const DEFAULTS = { status: 'active', q: '', org: '', project: '', slowest: '', offset: '0' };
// the steps a job may have been slowest in (job_steps.SLOWEST), until the list says them
const STEP_NAMES = [
  'Waiting in the queue',
  'Preparing',
  'Making',
  'Provider',
  'Provider queue',
  'Provider making',
  'Download',
  'Finishing',
];

const detail = (j: Row) =>
  j.status === 'running'
    ? [j.clips > 1 && `clip ${j.clip}/${j.clips}`, j.steps ? `step ${j.step}/${j.steps}` : 'starting', j.node]
        .filter(Boolean)
        .join(' · ')
    : j.explained || j.error || j.summary;

export default function Jobs() {
  const reads = useReads();
  // organizations' names only for those who see them elsewhere (organizations, or the credit log): not a Moderator
  const orgs = reads('organizations') || reads('credits');
  const [s, set] = useAddressFilters('jobs', DEFAULTS);
  const [open, setOpen] = useState<string | null>(null);
  const asked = new URLSearchParams({ status: s.status, q: s.q, org: s.org, project: s.project, slowest: s.slowest });
  const query = useSection('jobs', [asked.toString(), s.offset], () =>
    api<{ jobs: Row[]; total: number; step_names?: string[] }>(`/api/admin/jobs?${asked.toString()}&offset=${Number(s.offset) || 0}`),
  );
  const filters = useQuery({
    enabled: orgs,
    queryKey: ['console', 'jobs-filters', s.org],
    queryFn: () => api<Filters>('/api/admin/jobs/filters?' + new URLSearchParams({ org: s.org })),
  });
  const offset = Number(s.offset) || 0;
  return (
    <Loaded query={query}>
      {(data) => (
        <>
          <div className={css('toolbar')}>
            <Segmented
              choices={[
                { id: 'active', label: 'Running and waiting' },
                { id: 'done', label: 'Done' },
                { id: 'failed', label: 'Failed' },
                { id: 'cancelled', label: 'Cancelled' },
                { id: '', label: 'All' },
              ]}
              current={s.status}
              onPick={(status) => set({ status, offset: '0' })}
            />
            {orgs && (
              <>
                <select
                  className={css('filter')}
                  aria-label="Organization"
                  value={s.org}
                  onChange={(e) => set({ org: e.target.value, project: '', offset: '0' })}
                >
                  <option value="">All organizations</option>
                  <option value="none">No organization</option>
                  {(filters.data?.organizations ?? []).map((o) => (
                    <option key={o.ref} value={o.ref}>
                      {o.name + (o.deleted ? ' (deleted)' : '')}
                    </option>
                  ))}
                </select>
                <select
                  className={css('filter')}
                  aria-label="Project"
                  value={s.project}
                  disabled={!s.org || s.org === 'none'}
                  title={!s.org || s.org === 'none' ? 'Choose an organization first' : undefined}
                  onChange={(e) => set({ project: e.target.value, offset: '0' })}
                >
                  <option value="">All projects</option>
                  {(filters.data?.projects ?? []).map((p) => (
                    <option
                      key={p.id}
                      value={String(p.id)}
                    >{`${p.name}${p.deleted ? ' (deleted)' : ''} (${p.jobs})`}</option>
                  ))}
                </select>
              </>
            )}
            <select
              className={css('filter')}
              aria-label="Slowest step"
              value={s.slowest}
              onChange={(e) => set({ slowest: e.target.value, offset: '0' })}
            >
              <option value="">Any slowest step</option>
              {(data.step_names ?? STEP_NAMES).map((n) => (
                <option key={n} value={n}>
                  {`Slowest: ${n}`}
                </option>
              ))}
            </select>
            <SearchBox placeholder="Search job, model or user" value={s.q} onChange={(q) => set({ q, offset: '0' })} />
            <span className="muted small" style={{ marginLeft: 'auto' }}>
              {`${number(data.total)} job${data.total === 1 ? '' : 's'}`}
            </span>
            <a
              className="btn small"
              href={`/api/admin/export/jobs.csv?${asked.toString()}`}
              download=""
              data-testid="jobs-export"
            >
              Export CSV
            </a>
          </div>
          <div className={css('card')}>
            <Table
              head={[
                'Job',
                'User',
                ...(orgs ? ['Organization'] : []),
                'Project',
                'Status',
                'Details',
                'Waited',
                'Render',
                'Slowest step',
                'Credits',
                'Added',
              ]}
              rows={data.jobs.map((j) => [
                <div key="j">
                  {j.name}
                  <div className="muted small">{j.workflow}</div>
                </div>,
                <Person key="p" name={j.user_name} email={j.user_email} />,
                ...(orgs
                  ? [
                      j.org_name || (
                        <span key="o" className="muted">
                          None
                        </span>
                      ),
                    ]
                  : []),
                j.project_name || (
                  <span key="r" className="muted">
                    —
                  </span>
                ),
                <Pill key="s" status={j.status} />,
                <span
                  key="d"
                  className={css((j.status === 'failed' ? 'error ' : '') + 'small clip-text')}
                  title={detail(j) || undefined}
                >
                  {detail(j)}
                </span>,
                j.started ? span(j.started - j.created) : '',
                j.finished && j.started ? span(j.finished - j.started) : '',
                j.slowest_step ? (
                  <span key="w" className="small">
                    {j.slowest_step}
                    {j.slowest_seconds != null && <span className="muted">{` · ${took(j.slowest_seconds)}`}</span>}
                  </span>
                ) : (
                  <span key="w" className="muted">
                    —
                  </span>
                ),
                shownCredits(j.cost),
                ago(j.created),
              ])}
              onRow={(i) => setOpen(data.jobs[i].id)}
              empty={s.status === 'active' ? 'Nothing is running or waiting.' : 'No jobs match.'}
            />
          </div>
          <Pager total={data.total} offset={offset} onOffset={(next) => set({ offset: String(next) })} />
          {open && <JobDrawer id={open} onClose={() => setOpen(null)} />}
        </>
      )}
    </Loaded>
  );
}
