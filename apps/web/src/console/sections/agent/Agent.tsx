// The console's Agent section: how the agent's models did (by model, by what they were asked for), its latest runs with
// every call and its words, a replay with another model, and the models of its roles. See backend/scene/traces.py.
// Task 35A fix 15: the Sessions section came in here. Four tabs, each at its address (?tab=): Overview (the period, the
// tiles, By model, By what it was asked; the Failed tile opens those calls), Sessions (admins only, as before; one
// session still opens at /sessions/SES...), Runs (the latest, each linking to its session) and Settings.
// Task 37E: a fifth tab, Skills (AgentSkills: which skills ran and how they did), for admins only (staff "skill-quality").

import { useState } from 'react';
import { Link, useLocation } from 'react-router';
import { api } from '../../../common/api';
import { Field } from '../../../common/components/AuthForm';
import { Segmented } from '../../../common/components/Segmented';
import { useAddressFilters, useConsole, useFilters, useNotice, useReads, useSection } from '../shared/context';
import { Loaded, Notice, Person, Table, Tabs, Tile, ago, number, span } from '../shared/ui';
import Sessions from '../sessions/Sessions';
import AgentSkills from './AgentSkills';
import { RunDrawer, TraceLink, tokens, type Langfuse, type RunRow } from './RunDrawer';
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/components/Shared2.module.css';
import css1 from '../../../common/components/Shared3.module.css';
import css2 from '../shared/Console.module.css';
import css3 from '../../../studio/pages/create/CreatePage.module.css';
const css = classesOf(css0, css1, css2, css3);

const ROLES = [
  {
    id: 'main',
    label: 'Main model',
    hint: 'Plans and answers when the user picks none.',
    none: 'the first one there is',
  },
  {
    id: 'fast',
    label: 'Fast model',
    hint: 'The small jobs: image captions, notes, the check of a skill.',
    none: 'the model in use',
  },
];

type Stat = {
  model?: string;
  purpose?: string;
  calls: number;
  errors: number;
  avg_seconds: number;
  tokens_per_second?: number;
  prompt_tokens: number;
  answer_tokens: number;
};
type FailedCall = {
  id: number;
  run: string;
  purpose?: string;
  model?: string;
  asked?: string;
  tool?: string;
  error: string;
  started: number;
  seconds: number;
  user_name?: string;
  user_email?: string;
};
type Report = {
  days: number;
  failed_calls?: FailedCall[];
  totals: Partial<Stat>;
  by_model: Stat[];
  by_purpose: Stat[];
  runs: (RunRow & { session?: string | null })[];
  models: string[];
  roles: Record<string, string>;
  configured: Record<string, string>;
  langfuse: Langfuse | null;
  /** Task 39B: when a session is compacted besides 90 % of its window, in tokens. */
  context?: { ceiling: number; stage_floor: number };
  /** Task 58A: reads the agent asked again within one message, a day (the oldest first). */
  repeats?: { day: string; repeats: number }[];
  /** Task 58B: soft targets in tokens read for each kind of turn, and the turns over them a day. */
  targets?: Record<string, number>;
  target_words?: Record<string, string>;
  review_goal?: string;
  over_target?: { day: string; over: number }[];
};

function StatsTable({ rows, first }: { rows: Stat[]; first: string }) {
  return (
    <Table
      head={[first, 'Calls', 'Failed', 'Average', 'Speed', 'Read', 'Written']}
      rows={rows.map((r) => [
        r.model || r.purpose || '(none)',
        number(r.calls),
        r.errors ? (
          <span key="e" className="error">
            {number(r.errors)}
          </span>
        ) : (
          '0'
        ),
        span(r.avg_seconds),
        r.tokens_per_second ? `${r.tokens_per_second} tok/s` : '',
        tokens(r.prompt_tokens),
        tokens(r.answer_tokens),
      ])}
      empty="No calls in this period."
    />
  );
}

function RolesCard({ report }: { report: Report }) {
  const [values, setValues] = useState(report.roles);
  const { notice, run } = useNotice();
  return (
    <div className={css('card')}>
      <div className={css('card-head')}>
        <h2>Models for each role</h2>
      </div>
      <p className="muted small">
        {report.models.length
          ? `Any of the ${report.models.length} Claude models set up now. Empty follows config.json.`
          : 'No Claude models are named (claude_models in config.json), so no list: a model can still be named. Empty follows config.json.'}
      </p>
      <datalist id="agent-models">
        {report.models.map((m) => (
          <option key={m} value={m} />
        ))}
      </datalist>
      {ROLES.map((r) => (
        <Field key={r.id} label={r.label}>
          <input
            type="text"
            list="agent-models"
            value={values[r.id] ?? ''}
            placeholder={`config.json: ${report.configured[r.id] || r.none}`}
            onChange={(e) => setValues((was) => ({ ...was, [r.id]: e.target.value }))}
          />
          <div className="muted small">{r.hint}</div>
        </Field>
      ))}
      <Notice notice={notice} />
      <div className="row" style={{ marginTop: 12 }}>
        <button
          className="btn primary"
          onClick={() =>
            void run(async () => {
              await api('/api/admin/agent/roles', { method: 'PUT', json: values });
              return 'Saved. The agent uses them from its next call.';
            })
          }
        >
          Save
        </button>
      </div>
    </div>
  );
}

/** Task 39B: when an agent tab's Claude session is compacted, besides 90 % of its window. */
function ContextCard({ report }: { report: Report }) {
  const [values, setValues] = useState({
    ceiling: String(report.context?.ceiling ?? 120000),
    stage_floor: String(report.context?.stage_floor ?? 60000),
  });
  const { notice, run } = useNotice();
  return (
    <div className={css('card')} style={{ marginTop: 16 }}>
      <div className={css('card-head')}>
        <h2>Context</h2>
      </div>
      <p className="muted small">
        A conversation&apos;s Claude session is read again on every call. It is compacted between messages (never while
        a card is being answered) at 90 % of its window, past the ceiling, and when a run moves to a new stage above the
        floor.
      </p>
      <Field label="Ceiling (tokens)">
        <input
          type="number"
          min={20000}
          max={1000000}
          step={1000}
          value={values.ceiling}
          onChange={(e) => setValues((was) => ({ ...was, ceiling: e.target.value }))}
        />
      </Field>
      <div className="muted small">
        Compacted between messages once a session reads more than this. 120,000 by default.
      </div>
      <Field label="Stage-end floor (tokens)">
        <input
          type="number"
          min={0}
          max={1000000}
          step={1000}
          value={values.stage_floor}
          onChange={(e) => setValues((was) => ({ ...was, stage_floor: e.target.value }))}
        />
      </Field>
      <div className="muted small">
        When a run moves to its next stage and the session is above this, it starts that stage from a summary. 60,000 by
        default.
      </div>
      <Notice notice={notice} />
      <div className="row" style={{ marginTop: 12 }}>
        <button
          className="btn primary"
          onClick={() =>
            void run(async () => {
              if (!values.ceiling.trim() || !values.stage_floor.trim())
                throw new Error('Give both numbers of tokens (an empty field is not 0).');
              await api('/api/admin/agent/context', {
                method: 'PUT',
                json: { ceiling: Number(values.ceiling), stage_floor: Number(values.stage_floor) },
              });
              return 'Saved. It counts from the next message.';
            })
          }
        >
          Save
        </button>
      </div>
    </div>
  );
}

/** Task 58B: soft targets in tokens read for each kind of turn. A turn over its target is only marked, never stopped. */
function TargetsCard({ report }: { report: Report }) {
  const [values, setValues] = useState<Record<string, string>>(
    Object.fromEntries(Object.entries(report.targets || {}).map(([k, v]) => [k, String(v)])),
  );
  const { notice, run } = useNotice();
  return (
    <div className={css('card')} style={{ marginTop: 16 }}>
      <div className={css('card-head')}>
        <h2>Token targets</h2>
      </div>
      <p className="muted small">
        What one turn of each kind should read, in tokens. A turn over its target is marked in Runs and counted in the
        Overview; nothing is ever stopped or cut. {report.review_goal}
      </p>
      {Object.keys(report.targets || {}).map((kind) => (
        <Field key={kind} label={`${report.target_words?.[kind] || kind} (tokens)`}>
          <input
            type="number"
            min={1000}
            step={1000}
            value={values[kind] ?? ''}
            onChange={(e) => setValues((was) => ({ ...was, [kind]: e.target.value }))}
          />
        </Field>
      ))}
      <Notice notice={notice} />
      <div className="row" style={{ marginTop: 12 }}>
        <button
          className="btn primary"
          onClick={() =>
            void run(async () => {
              if (Object.values(values).some((v) => !String(v).trim()))
                throw new Error('Give every target as a number of tokens.');
              await api('/api/admin/agent/targets', {
                method: 'PUT',
                json: Object.fromEntries(Object.entries(values).map(([k, v]) => [k, Number(v)])),
              });
              return 'Saved. It counts from the next turn.';
            })
          }
        >
          Save
        </button>
      </div>
    </div>
  );
}

export default function Agent() {
  const location = useLocation();
  const reads = useReads();
  const { user } = useConsole();
  const watching = location.pathname.startsWith('/sessions/');
  const tabs = [
    { id: 'overview', label: 'Overview' },
    ...(reads('sessions') ? [{ id: 'sessions', label: 'Sessions' }] : []),
    { id: 'runs', label: 'Runs' },
    { id: 'settings', label: 'Settings' },
    ...(user.role === 'admin' ? [{ id: 'skills', label: 'Skills' }] : []), // staff.ADMIN_ONLY "skill-quality"
  ];
  const [t, setTab] = useAddressFilters('agent-tab', { tab: 'overview' }, !watching);
  const tab = watching ? 'sessions' : tabs.some((x) => x.id === t.tab) ? t.tab : 'overview';
  return (
    <>
      {!watching && (
        <div className={css('toolbar')}>
          <Tabs choices={tabs} current={tab} onPick={(id) => setTab({ tab: id })} />
        </div>
      )}
      {tab === 'sessions' ? <Sessions /> : tab === 'skills' ? <AgentSkills /> : <Report_ tab={tab} />}
    </>
  );
}

/** The report's tabs: Overview, Runs and Settings read the same answer (GET /api/admin/agent). */
function Report_({ tab }: { tab: string }) {
  const [s, set] = useFilters<{ days: number }>('agent');
  const [open, setOpen] = useState<RunRow | null>(null);
  const [failedOpen, setFailedOpen] = useState(false);
  const query = useSection('agent', [s.days], () => api<Report>('/api/admin/agent?days=' + s.days));
  return (
    <Loaded query={query}>
      {(report) => {
        const t = report.totals;
        const runOf = (key: string): RunRow =>
          report.runs.find((r) => r.run === key) ?? {
            run: key,
            started: 0,
            seconds: 0,
            tokens: 0,
            purposes: [],
            models: [],
            tools: [],
            calls: 0,
            errors: 0,
          };
        return (
          <>
            {tab === 'overview' && (
              <>
                <div className="row" style={{ marginBottom: 12 }}>
                  <span className="muted">Period</span>
                  <Segmented
                    choices={[
                      { id: 1, label: 'Today' },
                      { id: 7, label: '7 days' },
                      { id: 30, label: '30 days' },
                    ]}
                    current={report.days}
                    onPick={(days) => set({ days })}
                  />
                </div>
                <div className={css('tiles kpis')}>
                  <Tile label="Calls to the models" value={number(t.calls || 0)} />
                  <button
                    type="button"
                    className={css('tile-button')}
                    data-testid="failed-tile"
                    aria-expanded={failedOpen}
                    title="Show the failed calls"
                    onClick={() => setFailedOpen((was) => !was)}
                  >
                    <Tile
                      label="Failed"
                      value={number(t.errors || 0)}
                      sub={t.calls ? Math.round((100 * (t.errors || 0)) / t.calls) + '% of them · show them' : ''}
                    />
                  </button>
                  <Tile label="Average answer" value={span(t.avg_seconds) || '–'} />
                  <Tile
                    label="Writing speed"
                    value={t.tokens_per_second ? `${t.tokens_per_second}` : '–'}
                    sub="tokens a second"
                  />
                  <Tile
                    label="Tokens"
                    value={tokens((t.prompt_tokens || 0) + (t.answer_tokens || 0))}
                    sub={`read ${tokens(t.prompt_tokens || 0)} · wrote ${tokens(t.answer_tokens || 0)}`}
                  />
                  {report.over_target && (
                    <Tile
                      label="Over target"
                      value={number(report.over_target.reduce((sum, d) => sum + d.over, 0))}
                      sub="turns that read more than their soft target"
                    />
                  )}
                  {report.repeats && (
                    <Tile
                      label="Repeats"
                      value={number(report.repeats.reduce((sum, d) => sum + d.repeats, 0))}
                      sub={`reads asked again, answered from before · today ${number(
                        report.repeats[report.repeats.length - 1]?.repeats || 0,
                      )}`}
                    />
                  )}
                </div>
                {failedOpen && (
                  <div className={css('card')} data-testid="failed-calls">
                    <div className={css('card-head')}>
                      <h2>Failed calls</h2>
                      <span className="muted small">in this period, newest first; select one to open its run</span>
                    </div>
                    <Table
                      head={['When', 'Who', 'For', 'Model', 'Error']}
                      rows={(report.failed_calls ?? []).map((c) => [
                        ago(c.started),
                        c.user_name ? (
                          <Person key="p" name={c.user_name} email={c.user_email} />
                        ) : (
                          <span key="s" className="muted">
                            the studio
                          </span>
                        ),
                        c.purpose || '',
                        c.model || c.asked || '',
                        <span key="e" className="error small">
                          {c.error}
                        </span>,
                      ])}
                      onRow={(i) => {
                        const c = (report.failed_calls ?? [])[i];
                        setOpen(runOf(c.run || `call-${c.id}`));
                      }}
                      empty="No call failed in this period."
                    />
                  </div>
                )}
                <div className={css('grid-2')}>
                  <div className={css('card')}>
                    <div className={css('card-head')}>
                      <h2>By model</h2>
                    </div>
                    <StatsTable rows={report.by_model} first="Model" />
                  </div>
                  <div className={css('card')}>
                    <div className={css('card-head')}>
                      <h2>By what it was asked</h2>
                    </div>
                    <StatsTable rows={report.by_purpose} first="For" />
                  </div>
                </div>
              </>
            )}
            {tab === 'runs' && (
              <div className={css('card')} data-testid="agent-runs">
                <div className={css('card-head')}>
                  <h2>Latest runs</h2>
                  <span className="muted small">a run: the calls of one request</span>
                </div>
                <RunsTable runs={report.runs} langfuse={report.langfuse} onOpen={setOpen} />
                <p className="muted small" style={{ marginTop: 10 }}>
                  Each call is kept for 30 days; its words (what was sent and the answer) for a week, to read them again
                  or replay them with another model. A run&apos;s session is the Claude session of its person that was
                  at work while it ran.
                </p>
              </div>
            )}
            {tab === 'settings' && <RolesCard key={JSON.stringify(report.roles)} report={report} />}
            {tab === 'settings' && <ContextCard key={JSON.stringify(report.context ?? {})} report={report} />}
            {tab === 'settings' && report.targets && (
              <TargetsCard key={JSON.stringify(report.targets)} report={report} />
            )}
            {open && <RunDrawer run={open} models={report.models} onClose={() => setOpen(null)} />}
          </>
        );
      }}
    </Loaded>
  );
}

/** Runs in a table: when, who, what for, models, tools, calls, time, the session it was in (a link), Langfuse. */
export function RunsTable({
  runs,
  langfuse,
  onOpen,
}: {
  runs: (RunRow & { session?: string | null })[];
  langfuse?: Langfuse | null;
  onOpen: (run: RunRow) => void;
}) {
  const withSessions = runs.some((r) => r.session !== undefined);
  return (
    <Table
      head={[
        'When',
        'Who',
        'For',
        'Model',
        'Tools',
        'Calls',
        'Time',
        ...(withSessions ? ['Likely session'] : []),
        ...(langfuse ? [''] : []),
      ]}
      rows={runs.map((r) => [
        ago(r.started),
        r.user_name ? (
          <Person key="p" name={r.user_name} email={r.user_email} />
        ) : (
          <span key="s" className="muted">
            the studio
          </span>
        ),
        <span key="f">
          {r.purposes.join(', ')}
          {r.target?.over && (
            <span
              className={css('pill running')}
              title={`Read ${tokens(r.target.read)}; the target for this kind of turn is ${tokens(r.target.target)}`}
              style={{ marginLeft: 6 }}
            >
              over target
            </span>
          )}
        </span>,
        <span key="m" className="small">
          {r.models.join(', ')}
        </span>,
        <span key="t" className="small">
          {r.tools.join(', ')}
        </span>,
        r.errors ? (
          <span key="e" className="error">
            {`${r.calls} (${r.errors} failed)`}
          </span>
        ) : (
          number(r.calls)
        ),
        span(r.seconds),
        ...(withSessions
          ? [
              r.session ? (
                <Link
                  key="ses"
                  to={'/sessions/' + r.session}
                  title="A best match: the Claude session of this person that was at work while the run went on"
                  onClick={(e) => e.stopPropagation()}
                >
                  {r.session}
                </Link>
              ) : (
                <span key="ses" className="muted small">
                  none
                </span>
              ),
            ]
          : []),
        ...(langfuse ? [<TraceLink key="l" langfuse={langfuse} trace={r.trace} label="Langfuse" />] : []),
      ])}
      onRow={(i) => onOpen(runs[i])}
      empty="No calls yet. They appear as people use the agent."
    />
  );
}
