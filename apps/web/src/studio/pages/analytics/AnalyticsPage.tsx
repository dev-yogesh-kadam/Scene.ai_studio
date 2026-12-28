// A project's analytics (/analytics/<project's id>): what it spent and made in a period, by day and kind of thing made,
// and by module. Reached from the project's page; Back to project returns there.
//
// Task 14: each module's credit limit as a bar (always all time, whatever period is shown), the project's at the top
// right, words as well as colour ("Almost used", "Limit reached"). An open row shows use by person and kind, with a
// subtotal for each person (a Member sees only their own rows). The organization's Owner and Admins set a limit on one
// row, or on several or all at once.

import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import { Link } from 'react-router';
import { api } from '../../../common/api';
import { ColumnChart } from '../../../common/components/Charts';
import { Icon } from '../../../common/components/Icon/Icon';
import { Segmented } from '../../../common/components/Segmented';
import { shownCredits, tabTitle } from '../../../common/format';
import { prefs } from '../../../common/prefs';
import { useCrumbs } from '../../layout/crumbs';
import { placePath, usePlaceId } from '../../place';
import s from './AnalyticsPage.module.css';
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/components/Shared2.module.css';
import css1 from '../../../common/components/Shared3.module.css';
import { ErrorBanner, Skeleton } from '../../../common/components/States';
import { LimitBar, type Bar } from '../../features/credits/limits';
const css = classesOf(css0, css1);
const dialogs = () => import('../../features/credits/limitDialog');

const PERIODS = [
  { id: 'today', label: 'Today' },
  { id: '7', label: 'Last 7 days' },
  { id: '30', label: 'Last 30 days' },
  { id: 'month', label: 'This month' },
];
// One colour per kind of thing made, the same in the chart, the legend and a module's breakdown (the --kind-* tokens).
const COLOURS: Record<string, string> = {
  video: 'var(--kind-video)',
  voiceover: 'var(--kind-voiceover)',
  music: 'var(--kind-music)',
  image: 'var(--kind-image)',
  motion: 'var(--kind-motion)',
  edit: 'var(--kind-edit)',
  llm: 'var(--kind-llm)',
};
const number = (n: number | null | undefined) => Number(n || 0).toLocaleString();
const day = (t: number) =>
  new Date(t * 1000).toLocaleDateString([], { day: 'numeric', month: 'short', year: 'numeric' });

type Kind = { id: string; label: string; credits: number; generations: number };
type Person = {
  user_id: number;
  name: string;
  credits: number;
  types: Record<string, { credits: number; generations: number }>;
};
type ModuleRow = {
  id: number;
  ref?: string;
  main?: boolean;
  number: number | null; // null: the project's Assets (Task 30), which is no module
  assets?: boolean;
  name: string;
  people?: Person[];
  /** its credit limit and use over all time (Task 14), or null for someone who doesn't see limits */
  limit?: Bar | null;
  first?: number | null;
  generations: number;
  asset_types: number;
  credits: number;
  types: Record<string, { credits: number; generations: number }>;
};
type Analytics = {
  limits?: { may_set: boolean; project: Bar & { new_modules: number | null } } | null;
  everyone?: boolean;
  project: { id: number; ref: string; name: string; parent_ref?: string | null };
  start: number;
  end: number;
  spend: number;
  spend_before?: number;
  change: number | null;
  generations: number;
  active_modules: number;
  contributors: number;
  /** the maker's email, only where the members list shows them (else ""); else the organization's name */
  owner: string;
  organization?: string;
  types: Kind[];
  days: string[];
  daily: Record<string, number>[];
  modules: ModuleRow[];
};

export default function AnalyticsPage() {
  const id = usePlaceId() || Number(new URLSearchParams(location.search).get('id')) || 0;
  const [period, setPeriod] = useState(() => prefs.get('scene.analytics.period', '7'));
  const query = useQuery({
    queryKey: ['analytics', id, period],
    queryFn: () => api<Analytics>(`/api/projects/${id}/analytics?period=${period}`),
  });
  const d = query.data;
  useCrumbs(
    d
      ? [
          { label: 'Projects', href: '/projects' },
          { label: d.project.name, href: placePath('/project', d.project) },
          { label: 'Analytics' },
        ]
      : null,
  );
  useEffect(() => {
    if (!d) return;
    document.title = `Analytics · ${d.project.name} · Scene.ai`;
    const path = placePath('/analytics', d.project); // a module's address, or an old one, shows the project's id
    if (path !== location.pathname) history.replaceState(history.state, '', path + location.search);
    return () => tabTitle('Analytics');
  }, [d]);

  return (
    <div className={s['an-page']}>
      <Link className={s['an-back']} to={d ? placePath('/project', d.project) : '/project?id=' + id}>
        <Icon name="back" />
        Back to project
      </Link>
      <div className={s['an-head']}>
        <h1>Analytics</h1>
        {d?.limits && <ProjectLimit d={d} />}
        <div className={s['an-tools']}>
          <div>
            <Segmented
              choices={PERIODS}
              current={period}
              onPick={(p) => {
                setPeriod(p);
                prefs.set('scene.analytics.period', p);
              }}
            />
          </div>
          <a className="btn" download="" href={`/api/projects/${id}/analytics.csv?period=${period}`}>
            Export CSV
          </a>
        </div>
      </div>
      <div className={s['an-body']}>
        {query.isError ? (
          <>
            <ErrorBanner error={query.error} onRetry={() => void query.refetch()} />
            <Link className="btn" to="/projects">
              All projects
            </Link>
          </>
        ) : !d ? (
          <Skeleton count={4} shape="line" />
        ) : (
          <>
            <div className={s['an-showing'] + ' muted small'}>
              <Icon name="clock" />
              {'Showing '}
              <b>{`${day(d.start)} – ${day(d.end)}`}</b>
            </div>
            <Tiles d={d} />
            <Daily d={d} />
            <Modules d={d} />
          </>
        )}
      </div>
    </div>
  );
}

function Tiles({ d }: { d: Analytics }) {
  const change = d.change == null ? null : d.change;
  return (
    <div className={s['an-tiles']}>
      <div className={s['an-tile']}>
        <span className={s['an-label']}>Project spend</span>
        <div>
          <b className={s['an-value']}>{shownCredits(d.spend)}</b>
          <span className="muted"> credits</span>
        </div>
        <span className={'small ' + (change == null ? 'muted' : change > 0 ? s['an-up'] : s['an-down'])}>
          {change == null
            ? d.spend_before
              ? ''
              : 'Nothing spent the period before'
            : `${change > 0 ? '↑' : '↓'} ${Math.abs(change)}% vs previous period`}
        </span>
      </div>
      <div className={s['an-tile']}>
        <span className={s['an-label']}>Generations</span>
        <div>
          <b className={s['an-value']}>{number(d.generations)}</b>
          <span className="muted">{d.generations === 1 ? ' generation' : ' generations'}</span>
        </div>
        <span className="small muted">{`${d.active_modules} active ${d.active_modules === 1 ? 'module' : 'modules'}`}</span>
      </div>
      <div className={s['an-tile']}>
        <span className={s['an-label']}>Contributors</span>
        <div>
          <b className={s['an-value']}>{number(d.contributors)}</b>
          <span className="muted">{d.contributors === 1 ? ' person' : ' people'}</span>
        </div>
        <span className="small muted">
          {d.owner ? `Owner: ${d.owner}` : d.organization ? `Organization: ${d.organization}` : ''}
        </span>
      </div>
    </div>
  );
}

function Legend({ kind, credits, extra }: { kind: Kind; credits: number; extra: string }) {
  return (
    <div className={s['an-legend-row']}>
      <span className={s['an-dot']} style={{ background: COLOURS[kind.id] }} />
      <span className="grow">{kind.label}</span>
      <b>{shownCredits(credits)}</b>
      <span className="muted small">{extra}</span>
    </div>
  );
}

function Daily({ d }: { d: Analytics }) {
  const total = d.types.reduce((sum, t) => sum + t.credits, 0);
  const series = d.types
    .filter((t) => t.credits)
    .map((t) => ({ name: t.label, color: COLOURS[t.id], values: d.daily.map((x) => x[t.id]) }));
  return (
    <div className={css('card ' + s['an-daily'])}>
      <div className={s['an-chart']}>
        <h2>Daily spend</h2>
        <p className="muted small">Credits spent across this project, by the kind of thing made.</p>
        {series.length ? (
          <ColumnChart labels={d.days} series={series} format={shownCredits} height={220} />
        ) : (
          <div className={s['an-empty']}>No spend in this period yet.</div>
        )}
      </div>
      <div className={s['an-legend']}>
        <h3>Spend by kind</h3>
        {d.types.map((t) => (
          <Legend
            key={t.id}
            kind={t}
            credits={t.credits}
            extra={`${t.generations} gen · ${total ? Math.round((100 * t.credits) / total) : 0}%`}
          />
        ))}
      </div>
    </div>
  );
}

/** The project's own credit limit at the top right (all time), and for the Owner and Admins the button to set it. */
function ProjectLimit({ d }: { d: Analytics }) {
  const client = useQueryClient();
  const limits = d.limits!;
  return (
    <div className={s['an-limit']}>
      <div className={s['an-limit-words']}>
        <span className={s['an-label']}>Project credit limit</span>
        <LimitBar bar={limits.project} label="Project credit limit" />
      </div>
      {limits.may_set && (
        <button
          type="button"
          className="btn small quiet"
          onClick={() =>
            void dialogs()
              .then((m) => m.projectLimitsDialog(d.project.id, limits.project))
              .then((done) => done && void client.invalidateQueries({ queryKey: ['analytics'] }))
          }
        >
          Credit limits
        </button>
      )}
    </div>
  );
}

const share = (m: ModuleRow) =>
  m.limit?.limit == null ? -1 : m.limit.limit === 0 ? 2 : Math.min(2, m.limit.used / m.limit.limit);

function Modules({ d }: { d: Analytics }) {
  const client = useQueryClient();
  const [sort, setSort] = useState<'spend' | 'limit'>('spend');
  const [chosen, setChosen] = useState<Set<number>>(new Set());
  const may = !!d.limits?.may_set;
  const rows =
    sort === 'limit' ? [...d.modules].sort((a, b) => share(b) - share(a) || b.credits - a.credits) : d.modules;
  const setLimit = (targets: ModuleRow[]) =>
    void dialogs()
      .then((m) =>
        m.setLimitDialog(
          d.project.id,
          targets.map((t) => ({ id: t.id, name: t.name, used: t.limit?.used ?? 0, limit: t.limit?.limit ?? null })),
        ),
      )
      .then((done) => {
        if (!done) return;
        setChosen(new Set());
        void client.invalidateQueries({ queryKey: ['analytics'] });
      });
  const all = chosen.size === d.modules.length && d.modules.length > 0;
  return (
    <section className={s['an-modules']}>
      <div className={s['an-modules-head']}>
        <div className="grow">
          <h2>Spend by module</h2>
          <p className="muted small">
            {sort === 'spend'
              ? 'The modules that spent the most first. Open one for what it spent on.'
              : 'The modules that used the most of their credit limit first. Open one for what it spent on.'}
          </p>
        </div>
        {d.limits && (
          <label className={'small ' + s['an-sort']}>
            <span className="muted">Sort</span>
            <select
              value={sort}
              onChange={(e) => setSort(e.target.value as 'spend' | 'limit')}
              aria-label="Sort modules"
            >
              <option value="spend">Most spent</option>
              <option value="limit">Most of the limit used</option>
            </select>
          </label>
        )}
      </div>
      {may && (
        <div className={s['an-select']} role="group" aria-label="Choose modules">
          <label className={'small ' + s['an-choose']}>
            <input
              type="checkbox"
              checked={all}
              onChange={() => setChosen(all ? new Set() : new Set(d.modules.map((m) => m.id)))}
            />
            {all ? 'All chosen' : `Choose all ${d.modules.length}`}
          </label>
          <button
            type="button"
            className="btn small"
            disabled={!chosen.size}
            data-testid="set-many-limits"
            onClick={() => setLimit(d.modules.filter((m) => chosen.has(m.id)))}
          >
            {chosen.size ? `Set credit limit for ${chosen.size}` : 'Set credit limit'}
          </button>
        </div>
      )}
      {rows.map((m) => (
        <ModuleSpend
          key={m.id ?? m.number}
          d={d}
          m={m}
          chosen={may ? chosen.has(m.id) : null}
          choose={(on) =>
            setChosen((was) => {
              const next = new Set(was);
              if (on) next.add(m.id);
              else next.delete(m.id);
              return next;
            })
          }
          setLimit={may ? () => setLimit([m]) : null}
        />
      ))}
    </section>
  );
}

function ModuleSpend({
  d,
  m,
  chosen,
  choose,
  setLimit,
}: {
  d: Analytics;
  m: ModuleRow;
  chosen: boolean | null;
  choose: (on: boolean) => void;
  setLimit: (() => void) | null;
}) {
  const [opened, setOpened] = useState(false);
  return (
    <div className={s['an-module']} data-testid="module-row">
      <div className={s['an-line']}>
        {chosen != null && (
          <input
            type="checkbox"
            className={s['an-check']}
            aria-label={'Choose ' + m.name}
            checked={chosen}
            onChange={(e) => choose(e.target.checked)}
          />
        )}
        <button className={s['an-row']} aria-expanded={opened} onClick={() => setOpened(!opened)}>
          <span className={s['an-number']}>{m.number == null ? 'A' : String(m.number)}</span>
          <span className={s['an-name']}>
            <b>{m.name}</b>
            <span className="muted small">
              {m.first ? `1st generation: ${day(m.first)}${d.owner ? ' · ' + d.owner : ''}` : 'Not generated yet'}
            </span>
          </span>
          <span className={s['an-stat']}>
            <span>Generations</span>
            <b>{number(m.generations)}</b>
          </span>
          <span className={s['an-stat']}>
            <span>Kinds</span>
            <b>{number(m.asset_types)}</b>
          </span>
          <span className={s['an-stat']}>
            <span>Credits</span>
            <b>{shownCredits(m.credits)}</b>
          </span>
          {m.limit && (
            <span className={s['an-stat'] + ' ' + s['an-limit-cell']}>
              <span>Credit limit</span>
              <LimitBar className={s['an-bar']} bar={m.limit} label={`Credit limit of ${m.name}`} />
            </span>
          )}
          <span className={s['an-open']} aria-hidden="true">
            <Icon name="right" />
          </span>
        </button>
        {setLimit && (
          <button
            type="button"
            className="icon-btn"
            title="Set credit limit"
            aria-label={'Set credit limit of ' + m.name}
            onClick={setLimit}
          >
            <Icon name="pencil" />
          </button>
        )}
      </div>
      <div className={s['an-detail'] + (opened ? '' : ' hidden')}>
        {m.people ? (
          m.people.length ? (
            m.people.map((p) => (
              <div key={p.user_id} className={s['an-person']}>
                <div className={s['an-legend-row']}>
                  <b className="grow">{p.name}</b>
                  <b>{shownCredits(p.credits)}</b>
                  <span className="muted small">credits</span>
                </div>
                {d.types
                  .filter((t) => p.types[t.id])
                  .map((t) => (
                    <Legend
                      key={t.id}
                      kind={t}
                      credits={p.types[t.id].credits}
                      extra={`${p.types[t.id].generations} gen`}
                    />
                  ))}
              </div>
            ))
          ) : (
            <p className="muted small">
              {d.everyone ? 'Nothing spent or made in this period.' : 'You spent and made nothing here in this period.'}
            </p>
          )
        ) : Object.keys(m.types).length ? (
          d.types
            .filter((t) => m.types[t.id])
            .map((t) => (
              <Legend key={t.id} kind={t} credits={m.types[t.id].credits} extra={`${m.types[t.id].generations} gen`} />
            ))
        ) : (
          <p className="muted small">Nothing spent or made in this period.</p>
        )}
      </div>
    </div>
  );
}
