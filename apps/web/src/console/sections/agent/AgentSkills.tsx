// Task 37E: the Agent section's Skills view (an admin's only): per skill, how often the agent's turns used it, how many
// of those turns finished or failed, its jobs' failures and retakes, and the fast model's grade when turns were graded.
// Studio skills and craft skills by title only; users' own skills as one group. See backend/scene/skill_stats.py.

import { useState } from 'react';
import { api } from '../../../common/api';
import { Segmented } from '../../../common/components/Segmented';
import { useSection } from '../shared/context';
import { Loaded, Table, Tile, number } from '../shared/ui';
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/components/Shared2.module.css';
import css1 from '../../../common/components/Shared3.module.css';
import css2 from '../shared/Console.module.css';
const css = classesOf(css0, css1, css2);

export type SkillRow = {
  skill: string;
  title: string;
  kind: 'studio' | 'craft' | 'user';
  turns: number;
  people: number;
  done: number;
  failed: number;
  open: number;
  jobs: number;
  jobs_failed: number;
  retakes: number;
  graded: number;
  grade: number | null;
};
type Quality = {
  days: number;
  org_id: number | null;
  skills: SkillRow[];
  totals: { turns: number; people: number; jobs: number; jobs_failed: number; retakes: number };
  organizations: { id: number; name: string }[];
};

const GROUPS: { kind: SkillRow['kind']; title: string; first: string }[] = [
  { kind: 'studio', title: 'Studio skills', first: 'Skill' },
  { kind: 'craft', title: 'Craft skills', first: 'Craft skill' },
  { kind: 'user', title: "Users' own skills", first: 'Group' },
];

const bad = (n: number) =>
  n ? (
    <span key="b" className="error">
      {number(n)}
    </span>
  ) : (
    '0'
  );

function rowOf(r: SkillRow) {
  return [
    r.title,
    number(r.turns),
    number(r.people),
    number(r.done),
    bad(r.failed),
    number(r.open),
    number(r.jobs),
    bad(r.jobs_failed),
    number(r.retakes),
    r.grade === null ? (
      <span key="g" className="muted">
        –
      </span>
    ) : (
      `${Math.round(r.grade * 100)}% (${r.graded})`
    ),
  ];
}

export default function AgentSkills() {
  const [days, setDays] = useState(7);
  const [org, setOrg] = useState('');
  const query = useSection('agent-skills', [days, org], () =>
    api<Quality>(`/api/admin/skill-quality?days=${days}${org ? '&org=' + org : ''}`),
  );
  return (
    <Loaded query={query}>
      {(q) => (
        <>
          <div className={css('toolbar')}>
            <span className="muted">Period</span>
            <Segmented
              choices={[
                { id: 1, label: 'Today' },
                { id: 7, label: '7 days' },
                { id: 30, label: '30 days' },
              ]}
              current={q.days}
              onPick={setDays}
            />
            <select
              className={css('filter')}
              aria-label="Organization"
              value={org}
              onChange={(e) => setOrg(e.target.value)}
            >
              <option value="">All organizations</option>
              {q.organizations.map((o) => (
                <option key={o.id} value={String(o.id)}>
                  {o.name}
                </option>
              ))}
            </select>
          </div>
          <div className={css('tiles kpis')}>
            <Tile label="Turns with a skill" value={number(q.totals.turns)} sub={`${number(q.totals.people)} people`} />
            <Tile label="Jobs they queued" value={number(q.totals.jobs)} />
            <Tile
              label="Jobs failed"
              value={number(q.totals.jobs_failed)}
              sub={q.totals.jobs ? Math.round((100 * q.totals.jobs_failed) / q.totals.jobs) + '% of them' : ''}
            />
            <Tile label="Retakes" value={number(q.totals.retakes)} sub="a shot made again" />
          </div>
          {GROUPS.map((g) => {
            const rows = q.skills.filter((r) => r.kind === g.kind);
            return (
              <div key={g.kind} className={css('card')} data-skill-group={g.kind}>
                <div className={css('card-head')}>
                  <h2>{g.title}</h2>
                </div>
                <Table
                  head={[
                    g.first,
                    'Turns',
                    'People',
                    'Finished',
                    'Failed',
                    'Open or stopped',
                    'Jobs',
                    'Jobs failed',
                    'Retakes',
                    'Grade',
                  ]}
                  rows={rows.map(rowOf)}
                  empty="None used in this period."
                />
              </div>
            );
          })}
          <p className="muted small">
            A turn is one message to the agent; a skill counts once a turn, and a job for every skill of the turn that
            queued it (a retake keeps its first job&apos;s turn). Grade: the fast model&apos;s mark of the graded turns
            (the share set in Settings), as Langfuse gets it.
          </p>
        </>
      )}
    </Loaded>
  );
}
