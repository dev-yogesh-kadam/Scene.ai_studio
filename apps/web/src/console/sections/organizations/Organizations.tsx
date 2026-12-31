// The console's Organizations section (Task 5): every organization with its owner, members, balance and use this month,
// sortable by balance so the empty ones come first; one opened: add or take credits with a note, turn it off or on, its
// people with their use, use by person and model with our real cost in dollars, and its credit log. Studio admins only.
// Task 29 Fix 7: its current plan (the last one given "From a plan") in its row and on its page, where it can be cleared.
// Task 31: one organization opens as a full page with its own address, /organizations/ORG... (refresh, Back and a new
// tab work; main.py serves it), with its Models section (OrgModels.tsx). The list keeps its search and sorting.
// Task 35A: the Credits section came in here. On top, the tiles of what organizations hold, spent and were given; then
// two tabs, Organizations (the list; the deleted ones, which can be restored, as a filter) and Credit log (every
// organization's: CreditLog.tsx); and Add credits, which asks for the organization first. A staff role that reads
// credits but not organizations (Support, Finance) sees the tiles and the Credit log only, as it saw Credits before.
// On an organization's page, People and Who used what are one People list (a person opens their page, on their use
// here), and its credit log has the date filter.
// 31 Dec: Join, for the admin emails of org_join_emails only (admin_join.py): join the organization, and any of its
// projects, as a listed member, and leave again. Everyone else never sees the card (the server says allowed: false).

import { useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import { Link, Navigate, useLocation, useNavigate } from 'react-router';
import { DialogHead, Modal } from '../../../common/components/Dialog';
import { api } from '../../../common/api';
import { Segmented } from '../../../common/components/Segmented';
import { Icon } from '../../../common/components/Icon/Icon';
import { OrgCreditsDialog, planWords, type OrgForCredits, type OrgPlan } from '../credits/CreditsDialog';
import { useAddressFilters, useConsole, useFilters, useReads, useSection } from '../shared/context';
import { Loaded, Person, SearchBox, Table, Tabs, Tile, ago, failed, number, sure } from '../shared/ui';
import { rupees, shownCredits } from '../../../common/format';
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/components/Shared2.module.css';
import css1 from '../../../common/components/Shared3.module.css';
import css2 from '../shared/Console.module.css';
import css3 from './OrgPage.module.css';
import { Loading } from '../../../common/components/States';
import { OrgModels, type ModelSource } from './OrgModels';
import { CreditLog, type CreditPage } from './CreditLog';
const css = classesOf(css0, css1, css2, css3);
const ORG_REF = /^ORG[A-Za-z0-9]{13}$/;

type OrgRow = {
  ref: string;
  name: string;
  credits: number;
  created: number;
  switched_off: number | null;
  owner_name: string | null;
  owner_email: string | null;
  members: number;
  projects: number;
  used_month: number;
  /** the plan it has (Task 29 Fix 7): its name and the day it was given, or null */
  plan_name: string | null;
  plan_given: number | null;
  /** that day in the studio's time zone ("27 December 2026") */
  plan_given_words: string | null;
};
type Detail = {
  organization: {
    ref: string;
    name: string;
    credits: number;
    created: number;
    switched_off: number | null;
    deleted: number | null;
    plan: OrgPlan;
    plan_seq: number;
    model_source: ModelSource;
  };
  people: { user_id: number; role: string; name: string; email: string; used_today: number; used_month: number }[];
  usage: {
    name: string;
    email: string;
    model: string;
    credits: number;
    cost_usd: number | null;
    events: number;
    last: number;
  }[];
  log: {
    id: number;
    amount: number;
    reason: string;
    note: string;
    created: number;
    charged_at: number | null;
    model: string | null;
    cost_usd: number | null;
    job_cost_usd: number | null;
    workflow: string | null;
    user_name: string;
    user_email: string;
  }[];
};

// Task 32: 'member' is a Creator; an old 'admin' works as a Manager
/** After credits were added to or taken from an organization on its page: its page, the list and the credit logs
 *  (its own on the page, `CreditLog`'s ['console', 'credits', ...]) are read again, so the new row shows at once. */
export function afterCredits(client: QueryClient, ref: string) {
  void client.invalidateQueries({ queryKey: ['console', 'organization', ref] });
  void client.invalidateQueries({ queryKey: ['console', 'organizations'] });
  void client.invalidateQueries({ queryKey: ['console', 'credits'] });
}

const ROLE: Record<string, string> = {
  owner: 'Owner',
  manager: 'Manager',
  admin: 'Manager',
  member: 'Creator',
  viewer: 'Viewer',
};

export default function Organizations() {
  const location = useLocation();
  const reads = useReads();
  const ref = location.pathname.split('/')[2] || '';
  // an organization's page is an admin's: a role with the Credit log only (Finance, Support) goes there instead
  if (ref && !reads('organizations')) return <Navigate to="/organizations?tab=log" replace />;
  return ref ? <OrgPage key={ref} ref_={ref} /> : <OrgSection />;
}

/** The section's top (Task 35A fix 11): the tiles, Add credits, and the two tabs, each at its address (?tab=log). */
function OrgSection() {
  const reads = useReads();
  const orgs = reads('organizations');
  const log = reads('credits');
  const tabs = [
    ...(orgs ? [{ id: 'list', label: 'Organizations' }] : []),
    ...(log ? [{ id: 'log', label: 'Credit log' }] : []),
  ];
  const [t, setTab] = useAddressFilters('organizations-tab', { tab: tabs[0]?.id ?? 'list' });
  const tab = tabs.some((x) => x.id === t.tab) ? t.tab : tabs[0]?.id;
  const [adding, setAdding] = useState(false);
  return (
    <>
      {log && <CreditTiles />}
      <div className={css('toolbar')}>
        <Tabs choices={tabs} current={tab ?? ''} onPick={(id) => setTab({ tab: id })} />
        <span className={css('push')} />
        {orgs && (
          <button className="btn small primary" onClick={() => setAdding(true)}>
            Add credits
          </button>
        )}
      </div>
      {tab === 'list' ? <OrgList /> : tab === 'log' ? <CreditLog /> : null}
      {adding && <AddCredits onClose={() => setAdding(false)} />}
    </>
  );
}

/** What organizations hold, what was spent (charged less refunded) and what admins added: the whole studio's. */
function CreditTiles() {
  const query = useSection('credits', ['summary'], () =>
    api<{ summary: CreditPage['summary'] }>('/api/admin/credits?only=summary').then((a) => a.summary),
  );
  return (
    <Loaded query={query}>
      {(sum) => (
        <div className={css('tiles')} data-testid="credit-tiles">
          <Tile label="Held by organizations" value={shownCredits(sum.held)} sub="what could still be spent" />
          <Tile
            label="Spent"
            value={shownCredits(sum.charged - sum.refunded)}
            sub={`${shownCredits(sum.charged)} charged · ${shownCredits(sum.refunded)} refunded`}
          />
          <Tile label="Added by admins" value={shownCredits(sum.granted)} sub="to organizations, less what was taken" />
        </div>
      )}
    </Loaded>
  );
}

/** Add credits from the top: the organization first (search by name or id), then the window of its page. */
function AddCredits({ onClose }: { onClose: () => void }) {
  const client = useQueryClient();
  const [q, setQ] = useState('');
  const [org, setOrg] = useState<OrgForCredits | null>(null);
  const query = useQuery({
    queryKey: ['console', 'organizations', 'pick', q],
    queryFn: () =>
      api<{ organizations: OrgRow[] }>('/api/admin/organizations?' + new URLSearchParams({ sort: 'name', q })).then(
        (a) => a.organizations,
      ),
  });
  const pick = (ref: string) =>
    void api<Detail>(`/api/admin/organizations/${ref}/usage`).then(
      (d) => setOrg(d.organization as OrgForCredits),
      failed,
    );
  if (org)
    return (
      <OrgCreditsDialog
        org={org}
        onClose={onClose}
        after={() => {
          onClose();
          void client.invalidateQueries({ queryKey: ['console'] });
        }}
      />
    );
  return (
    <Modal onClose={onClose} label="Add credits: choose the organization">
      <DialogHead title="Add credits" onClose={onClose} />
      <p className="muted small">Which organization? Then a free amount, or a plan.</p>
      <SearchBox placeholder="Search organization" value={q} onChange={setQ} />
      <div style={{ marginTop: 10, maxHeight: 360, overflowY: 'auto' }} data-testid="pick-org">
        <Table
          head={['Organization', 'Balance']}
          rows={(query.data ?? []).map((o) => [
            <div key="n">
              <b>{o.name}</b>
              <div className="muted small">{o.ref}</div>
            </div>,
            shownCredits(o.credits),
          ])}
          onRow={(i) => query.data && pick(query.data[i].ref)}
          empty={query.isLoading ? 'Loading…' : 'No organization matches.'}
        />
      </div>
      <div className="row" style={{ marginTop: 12, justifyContent: 'flex-end' }}>
        <button className="btn quiet" onClick={onClose}>
          Cancel
        </button>
      </div>
    </Modal>
  );
}

type DeletedOrg = {
  ref: string;
  name: string;
  created: number;
  deleted: number;
  deleted_by: string | null;
  owner_name: string | null;
  owner_email: string | null;
  projects: number;
};

/** The organizations their Owner deleted, newest first, each with Restore (it was in Projects until Task 35A). */
function DeletedOrgs() {
  const { refresh } = useConsole();
  const query = useSection('organizations', ['deleted'], () =>
    api<{ organizations: DeletedOrg[] }>('/api/admin/organizations/deleted').then((a) => a.organizations),
  );
  return (
    <Loaded query={query}>
      {(list) => (
        <div className={css('card')} data-testid="deleted-orgs">
          <Table
            head={['Organization', 'Owner', 'Projects', 'Deleted', '']}
            rows={list.map((o) => [
              <div key="n">
                <b>{o.name}</b>
                <div className="muted small">{o.ref}</div>
              </div>,
              <Person key="o" name={o.owner_name || '—'} email={o.owner_email || ''} />,
              number(o.projects),
              `${ago(o.deleted)}${o.deleted_by ? ' by ' + o.deleted_by : ''}`,
              <button
                key="r"
                className="btn small"
                onClick={() =>
                  void sure(`Restore ${o.name}? Its projects and people open again as before.`).then((yes) => {
                    if (yes)
                      void api(`/api/admin/organizations/${o.ref}/restore`, { method: 'POST' }).then(refresh, failed);
                  })
                }
              >
                Restore
              </button>,
            ])}
            empty="No deleted organizations."
          />
        </div>
      )}
    </Loaded>
  );
}

/** The list's search, sorting and filter as its address says them ("?q=...&sort=used&show=deleted"), "" for the
 *  defaults; the tab, when it is not the first. */
const listSearch = (q: string, sort: string, show = '') => {
  const found = new URLSearchParams(location.search);
  for (const k of ['q', 'sort', 'show']) found.delete(k);
  if (q) found.set('q', q);
  if (sort && sort !== 'balance') found.set('sort', sort);
  if (show) found.set('show', show);
  const text = found.toString();
  return text ? '?' + text : '';
};

function OrgList() {
  const [s, setFilters] = useFilters<{ sort: string; q: string }>('organizations');
  const navigate = useNavigate();
  const location = useLocation();
  // Task 31: the search and sorting are in the address too, so Back, a refresh and the page's link back keep them
  const params = new URLSearchParams(location.search);
  const q = params.get('q') ?? s.q;
  const sort = params.get('sort') || s.sort || 'balance';
  const show = params.get('show') === 'deleted' ? 'deleted' : '';
  const set = (changes: { q?: string; sort?: string; show?: string }) => {
    setFilters({ q: changes.q ?? q, sort: changes.sort ?? sort });
    void navigate(
      { search: listSearch(changes.q ?? q, changes.sort ?? sort, changes.show ?? show) },
      { replace: true },
    );
  };
  const filter = (
    <Segmented
      choices={[
        { id: '', label: 'Active' },
        { id: 'deleted', label: 'Deleted' },
      ]}
      current={show}
      onPick={(picked) => set({ show: picked })}
    />
  );
  const query = useSection('organizations', [sort, q], () =>
    api<{ organizations: OrgRow[] }>(
      '/api/admin/organizations?' +
        new URLSearchParams({ sort, order: sort === 'balance' || sort === 'name' ? 'asc' : 'desc', q }),
    ).then((a) => a.organizations),
  );
  if (show === 'deleted')
    return (
      <>
        <div className={css('toolbar')}>{filter}</div>
        <DeletedOrgs />
      </>
    );
  return (
    <Loaded query={query}>
      {(list) => (
        <>
          <div className={css('toolbar')}>
            {filter}
            <SearchBox placeholder="Search organization" value={q} onChange={(q) => set({ q })} />
            <Segmented
              choices={[
                { id: 'balance', label: 'Lowest balance' },
                { id: 'used', label: 'Most used' },
                { id: 'name', label: 'Name' },
                { id: 'members', label: 'Most people' },
              ]}
              current={sort}
              onPick={(sort) => set({ sort })}
            />
            <span className="muted small" style={{ marginLeft: 'auto' }}>
              {`${list.length} organization${list.length === 1 ? '' : 's'}`}
            </span>
          </div>
          <div className={css('card')}>
            <Table
              head={['Organization', 'Owner', 'Plan', 'People', 'Balance', 'Used this month', 'Made', '']}
              rows={list.map((o) => [
                <div key="n">
                  <b>{o.name}</b>
                  <div className="muted small">{o.ref}</div>
                </div>,
                <Person key="o" name={o.owner_name || '—'} email={o.owner_email || ''} />,
                o.plan_name ? (
                  <div key="p" data-testid="org-row-plan">
                    {o.plan_name}
                    {o.plan_given_words ? <div className="muted small">{o.plan_given_words}</div> : null}
                  </div>
                ) : (
                  <span key="p" className="muted" data-testid="org-row-plan">
                    No plan
                  </span>
                ),
                number(o.members),
                <b key="b" className={o.credits <= 0 ? 'error' : undefined}>
                  {shownCredits(o.credits)}
                </b>,
                shownCredits(o.used_month),
                ago(o.created),
                o.switched_off ? (
                  <span key="s" className={css('pill failed')}>
                    Turned off
                  </span>
                ) : (
                  ''
                ),
              ])}
              onRow={(i) => void navigate('/organizations/' + list[i].ref, { state: { list: listSearch(q, sort) } })}
              empty="No organizations yet."
            />
          </div>
          <p className="muted small" style={{ marginTop: 10 }}>
            Credits belong to organizations: only a Studio admin adds them, here. A new organization starts at 0. Select
            one to open its page: add or take credits, turn it off, choose which models it may use, and see who used
            what. Deleted shows the organizations their Owner deleted, to restore one.
          </p>
        </>
      )}
    </Loaded>
  );
}

/** Back to the list, with the search and sorting it had (kept in the page's history entry: a refresh keeps them). */
function BackLink() {
  const location = useLocation();
  const kept = (location.state as { list?: string } | null)?.list;
  return (
    <Link className="btn small" to={'/organizations' + (typeof kept === 'string' && kept.startsWith('?') ? kept : '')}>
      <Icon name="arrowleft" /> Organizations
    </Link>
  );
}

function NoSuchOrg() {
  return (
    <div className={css('org-sections')}>
      <div className="row">
        <BackLink />
      </div>
      <div className={css('card')}>
        <p style={{ margin: 0 }}>No such organization.</p>
      </div>
    </div>
  );
}

/** One organization's page (Task 31): its head with the actions, the four tiles, then Models, People, Who used what
 *  and Credit log at full width. */
function OrgPage({ ref_ }: { ref_: string }) {
  const client = useQueryClient();
  const navigate = useNavigate();
  const location = useLocation();
  const [giving, setGiving] = useState<OrgForCredits | null>(null);
  const known = ORG_REF.test(ref_);
  const query = useQuery({
    queryKey: ['console', 'organization', ref_],
    queryFn: () => api<Detail>(`/api/admin/organizations/${ref_}/usage`),
    enabled: known,
    retry: (count, e) => (e as { status?: number }).status !== 404 && count < 2,
  });
  const o = query.data?.organization;
  useEffect(() => {
    if (!o?.name) return;
    document.title = `${o.name} · Organizations · Admin console`;
    return () => {
      document.title = 'Organizations · Admin console';
    };
  }, [o?.name]);
  if (!known || (query.isError && (query.error as { status?: number }).status === 404) || (o && o.deleted)) {
    return <NoSuchOrg />;
  }
  if (query.isError) {
    return (
      <div className={css('org-sections')}>
        <div className="row">
          <BackLink />
        </div>
        <p className="error">{(query.error as Error).message}</p>
      </div>
    );
  }
  if (!query.data || !o) return <Loading />;
  const after = () => afterCredits(client, ref_);
  const owner = query.data.people.find((p) => p.role === 'owner');
  // A person opens their page, on their use here; its link back comes here, with this page's own link back kept
  const openPerson = (id: number) =>
    void navigate(`/users/${id}?org=${o.ref}`, {
      state: { back: location.pathname + location.search, backLabel: o.name, backState: location.state },
    });
  return (
    <div className={css('org-sections')}>
      <div>
        <div className="row">
          <BackLink />
        </div>
        <div className={css('org-head')}>
          <div>
            <h2>{o.name}</h2>
            <div className={css('org-who')}>
              <span className="muted small" data-testid="org-ref">
                {o.ref}
              </span>
              <span className="muted small">Owner</span>
              <span className="small" data-testid="org-owner">
                {owner ? <Person name={owner.name} email={owner.email} /> : <span className="muted">—</span>}
              </span>
              {o.switched_off ? <span className={css('pill failed')}>Turned off</span> : null}
            </div>
          </div>
          <div className={css('org-actions')}>
            <button className="btn small primary" onClick={() => setGiving(o as OrgForCredits)}>
              Add or take credits
            </button>
            <button
              className={'btn small' + (o.switched_off ? '' : ' quiet danger')}
              onClick={() =>
                void sure(
                  o.switched_off
                    ? `Turn ${o.name} on again? Its people can generate again.`
                    : `Turn ${o.name} off? Nothing paid starts in it, and its waiting work stops before its next paid call.`,
                ).then((yes) => {
                  if (yes)
                    void api(`/api/admin/organizations/${ref_}/switch`, {
                      method: 'PUT',
                      json: { off: !o.switched_off },
                    }).then(after, failed);
                })
              }
            >
              {o.switched_off ? 'Turn on' : 'Turn off'}
            </button>
            {o.plan ? (
              <button
                className="btn small quiet"
                onClick={() =>
                  void sure(
                    `Clear the plan of ${o.name}? It shows "No plan yet". Its balance and credit log stay as they are. Now: ${planWords(o.plan)}.`,
                  ).then((yes) => {
                    if (yes)
                      void api(`/api/admin/organizations/${ref_}/plan/clear`, {
                        method: 'POST',
                        json: { expect: o.plan_seq },
                      }).then(after, failed);
                  })
                }
              >
                Clear plan
              </button>
            ) : null}
          </div>
        </div>
        <div className={css('tiles')} style={{ marginBottom: 0 }}>
          <Tile label="Balance" value={shownCredits(o.credits)} sub={o.switched_off ? 'Turned off' : 'On'} />
          <Tile label="People" value={number(query.data.people.length)} />
          <Tile
            label="Used this month"
            value={shownCredits(query.data.people.reduce((sum, p) => sum + p.used_month, 0))}
          />
          <Tile
            label="Current plan"
            value={o.plan ? o.plan.name : 'No plan yet'}
            sub={
              o.plan
                ? `${rupees(o.plan.price_inr)} · ${shownCredits(o.plan.credits + o.plan.bonus_credits)} credits · given on ${o.plan.given_words}`
                : 'Add credits from a plan to give one'
            }
          />
        </div>
      </div>
      <JoinCard org={{ ref: o.ref, name: o.name }} after={after} />
      <OrgModels key={o.model_source} org={{ ref: o.ref, name: o.name, model_source: o.model_source }} />
      <div className={css('card')} data-testid="org-people">
        <div className={css('card-head')}>
          <h2>People</h2>
          <span className="muted small">Select a person to see what they used here: model, credits, our cost</span>
        </div>
        <Table
          head={['Person', 'Role', 'Used today', 'Used this month']}
          rows={query.data.people.map((p) => [
            <Person key="p" name={p.name} email={p.email} />,
            ROLE[p.role] || p.role,
            shownCredits(p.used_today),
            shownCredits(p.used_month),
          ])}
          onRow={(i) => openPerson(query.data.people[i].user_id)}
          empty="Nobody."
        />
      </div>
      <CreditLog org={o.ref} />
      {giving && (
        <OrgCreditsDialog
          org={giving}
          onClose={() => setGiving(null)}
          after={() => {
            setGiving(null);
            after();
          }}
        />
      )}
    </div>
  );
}

type JoinState = { allowed: boolean; role?: string | null; projects?: { id: number; name: string; role: string | null }[] };
const PROJECT_ROLE: Record<string, string> = { manager: 'Manager', creator: 'Creator', viewer: 'Viewer' };

/** Join (31 Dec): the signed-in admin joins this organization and its projects as a listed member, or leaves. Only for
 *  the emails in org_join_emails: for anyone else the card is not there. */
export function JoinCard({ org, after }: { org: { ref: string; name: string }; after: () => void }) {
  const client = useQueryClient();
  const key = ['console', 'organization', org.ref, 'join'];
  const query = useQuery({ queryKey: key, queryFn: () => api<JoinState>(`/api/admin/organizations/${org.ref}/join`) });
  const [picked, setPicked] = useState<string | null>(null);
  const [projectRole, setProjectRole] = useState<Record<number, string>>({});
  const [busy, setBusy] = useState(false);
  if (!query.data?.allowed) return null;
  const mine = query.data.role ?? null;
  // the role chosen here, else the one they have, else Manager
  const role = picked ?? (mine && mine !== 'owner' ? mine : 'manager');
  const send = (path: string, json?: object) => {
    setBusy(true);
    void api<JoinState>(`/api/admin/organizations/${org.ref}${path}`, { method: 'POST', json: json ?? {} })
      .then((next) => {
        client.setQueryData(key, next);
        after();
      }, failed)
      .finally(() => setBusy(false));
  };
  const projects = query.data.projects ?? [];
  return (
    <div className={css('card')} data-testid="org-join">
      <div className={css('card-head')}>
        <h2>Join</h2>
        <span className="muted small">
          {mine
            ? `You're in ${org.name} as ${ROLE[mine] || mine}: its people see you in its team.`
            : `Join ${org.name} as a member: it shows in your Studio, and its people see you in its team.`}
        </span>
      </div>
      <div className="row">
        {mine !== 'owner' && (
          <>
            <select
              className={css('filter')}
              aria-label="Your role in the organization"
              value={role}
              onChange={(e) => setPicked(e.target.value)}
            >
              <option value="manager">Manager</option>
              <option value="member">Creator</option>
              <option value="viewer">Viewer</option>
            </select>
            <button className="btn small primary" disabled={busy || mine === role} onClick={() => send('/join', { role })}>
              {mine ? 'Change role' : 'Join organization'}
            </button>
          </>
        )}
        {mine && mine !== 'owner' && (
          <button
            className="btn small quiet danger"
            disabled={busy}
            onClick={() =>
              void sure(`Leave ${org.name}? You leave its projects too. Your work there stays.`).then((yes) => {
                if (yes) send('/leave');
              })
            }
          >
            Leave
          </button>
        )}
      </div>
      <Table
        head={['Project', 'You', '']}
        rows={projects.map((p) => {
          const pick = projectRole[p.id] ?? p.role ?? 'creator';
          return [
            p.name,
            p.role ? PROJECT_ROLE[p.role] || p.role : <span className="muted">Not in it</span>,
            mine ? (
              <span key="a" className="row" onClick={(e) => e.stopPropagation()}>
                <select
                  className={css('filter')}
                  aria-label={`Your role in ${p.name}`}
                  value={pick}
                  onChange={(e) => setProjectRole((was) => ({ ...was, [p.id]: e.target.value }))}
                >
                  <option value="manager">Manager</option>
                  <option value="creator">Creator</option>
                  <option value="viewer">Viewer</option>
                </select>
                <button
                  className="btn small"
                  disabled={busy || pick === p.role}
                  onClick={() => send(`/projects/${p.id}/join`, { role: pick })}
                >
                  {p.role ? 'Change' : 'Join'}
                </button>
                {p.role && (
                  <button className="btn small quiet" disabled={busy} onClick={() => send(`/projects/${p.id}/leave`)}>
                    Leave
                  </button>
                )}
              </span>
            ) : (
              <span key="a" className="muted small">
                Join the organization first
              </span>
            ),
          ];
        })}
        empty="No projects yet."
      />
    </div>
  );
}
