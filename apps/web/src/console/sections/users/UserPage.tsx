// One person in the console: what they have done, their use in organizations and items, and how to manage the account.
// Task 35A fix 8: a page at /users/12 (it was a side panel), with everything the panel had and the Organizations table
// at full width; opened from an organization's People (/users/12?org=ORG...) it starts with their use there (fix 6),
// for those who read organizations. Its latest items open in the viewer (the Library section went, fix 9).

import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect } from 'react';
import { useLocation } from 'react-router';
import { api } from '../../../common/api';
import { openViewer } from '../../../common/media/Viewer';
import type { Item } from '../../../common/media/item';
import { askText } from '../../../common/components/Dialog';
import { REASON } from '../credits/reasons';
import { useConsole, useReads } from '../shared/context';
import {
  BackTo,
  Facts,
  Pill,
  Section,
  Table,
  Thumb,
  Tile,
  ago,
  bytes,
  failed,
  number,
  say,
  span,
  stamp,
  sure,
} from '../shared/ui';
import { shownCredits } from '../../../common/format';
import type { UserRow } from './Users';
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/components/Shared.module.css';
import css1 from '../../../common/components/Shared2.module.css';
import css2 from '../../../common/components/Shared3.module.css';
import css3 from '../shared/Console.module.css';
import css4 from './UserPage.module.css';
import css5 from '../../../studio/pages/projects/projects.module.css';
import { Loading } from '../../../common/components/States';
const css = classesOf(css0, css1, css2, css3, css4, css5);

export type StaffRole = { id: string; label: string; about?: string };

type OrgStanding = {
  ref: string;
  name: string;
  role: string;
  balance: number;
  used_today: number;
  used_month: number;
  left_today: number | null;
  left_month: number | null;
  day_limit: number | null;
  month_limit: number | null;
};
/** Their use in one organization (GET /api/admin/organizations/{ref}/people/{id}), by model. */
type OrgUse = {
  organization: { ref: string; name: string };
  person: { id: number; name: string; email: string };
  role: string | null;
  usage: { model: string; credits: number; cost_usd: number | null; events: number; last: number }[];
};
type SessionRow = {
  key: string;
  console?: boolean;
  agent?: string;
  ip?: string;
  seen?: number;
  created: number;
  here?: boolean;
};
type Detail = {
  user: UserRow & { mfa_enabled: number | boolean; last_sign_in: number | null };
  stats: { done: number; failed: number; cancelled: number; gpu_seconds: number };
  storage_bytes: number;
  assets: number;
  projects: number;
  orgs: OrgStanding[];
  sessions: SessionRow[];
  items: { id: number; kind: string; name: string }[];
  jobs: { id: string; name: string; status: string; cost: number; created: number; error?: string; summary?: string }[];
  credits: {
    created: number;
    amount: number;
    reason: string;
    job_name?: string;
    note?: string;
    org_name?: string | null;
    model?: string | null;
    cost_usd?: number | null;
  }[];
};

/** "Chrome on Windows", from a browser's own description of itself. */
function browserName(agent?: string) {
  if (!agent) return 'Unknown browser';
  const browser = /Edg\//.test(agent)
    ? 'Edge'
    : /OPR\//.test(agent)
      ? 'Opera'
      : /Firefox\//.test(agent)
        ? 'Firefox'
        : /Chrome\//.test(agent)
          ? 'Chrome'
          : /Safari\//.test(agent)
            ? 'Safari'
            : /python|curl|node|httpx/i.test(agent)
              ? 'A script'
              : 'A browser';
  const system = /Windows/.test(agent)
    ? 'Windows'
    : /Android/.test(agent)
      ? 'Android'
      : /iPhone|iPad/.test(agent)
        ? 'iPhone or iPad'
        : /Mac OS X/.test(agent)
          ? 'Mac'
          : /Linux/.test(agent)
            ? 'Linux'
            : '';
  return system ? `${browser} on ${system}` : browser;
}

function Actions({ u, roles, after }: { u: Detail['user']; roles: StaffRole[]; after: () => void }) {
  const { user } = useConsole();
  const put = (json: unknown) => api('/api/admin/users/' + u.id, { method: 'PUT', json }).then(after, failed);
  const self = u.id === user.id;
  const admin = user.role === 'admin';
  const choices: StaffRole[] = [{ id: 'user', label: 'User', about: 'no console' }, ...roles];
  return (
    <div className="row">
      <button
        className="btn small"
        onClick={() => {
          void askText({
            maxLength: 200,
            title: `New password for ${u.name} (at least 8 characters). They are signed out everywhere.`,
          }).then((password) => {
            if (password) void put({ password });
          });
        }}
      >
        Set password
      </button>
      {!self && admin && (
        <label className="role-pick">
          {'Role '}
          <select
            value={u.role}
            onChange={(e) => {
              const role = e.target.value;
              const chosen = choices.find((r) => r.id === role);
              void sure(`Make ${u.name} ${chosen?.label}${chosen?.about ? ` (${chosen.about})` : ''}?`).then((yes) => {
                if (yes) void put({ role });
              });
            }}
          >
            {choices.map((r) => (
              <option key={r.id} value={r.id} title={r.about}>
                {r.label}
              </option>
            ))}
          </select>
        </label>
      )}
      {!self && admin && u.role !== 'admin' && !u.disabled && (
        <button
          className="btn small"
          title="Opens the studio as they see it, read only, for an hour"
          onClick={() => {
            void sure(
              `View the studio as ${u.name}, read only? It opens in a new tab and is written in the audit log. In this browser your own studio sign-in is replaced while you view.`,
            ).then(async (yes) => {
              if (!yes) return;
              try {
                const view = await api<{ port: number; path: string }>(`/api/admin/users/${u.id}/view`, {
                  method: 'POST',
                });
                window.open(
                  `${location.protocol}//${location.hostname}:${view.port}${view.path}`,
                  '_blank',
                  'noopener',
                );
              } catch (e) {
                failed(e);
              }
            });
          }}
        >
          View the studio as them
        </button>
      )}
      {u.mfa_enabled ? (
        <button
          className="btn small"
          onClick={() => {
            void sure(
              `Turn off two-step sign-in for ${u.name}? Do this only when you know it is them asking, for example after a lost phone. They are signed out everywhere.`,
            ).then((yes) => {
              if (yes) void put({ mfa_off: true });
            });
          }}
        >
          Turn off two-step sign-in
        </button>
      ) : null}
      {!self && (
        <button
          className="btn small quiet danger"
          onClick={() => {
            void (
              u.disabled
                ? Promise.resolve(true)
                : sure(`Disable ${u.name}? They are signed out and can't sign in until you enable them again.`)
            ).then((yes) => {
              if (yes) void put({ disabled: !u.disabled });
            });
          }}
        >
          {u.disabled ? 'Enable account' : 'Disable account'}
        </button>
      )}
    </div>
  );
}

/** The organizations the person is in: their role and what is left of their limits there (they have no credits of their
 * own: an organization's balance pays). */
function Orgs({ d }: { d: Detail }) {
  const limit = (left: number | null, limit: number | null) =>
    limit == null ? 'No limit' : `${shownCredits(left)} of ${shownCredits(limit)} left`;
  return (
    <Section title="Organizations">
      <Table
        head={['Organization', 'Role', 'Balance', 'Used today', 'Used this month', 'Today', 'This month']}
        rows={d.orgs.map((o) => [
          o.name,
          o.role,
          shownCredits(o.balance),
          shownCredits(o.used_today),
          shownCredits(o.used_month),
          limit(o.left_today, o.day_limit),
          limit(o.left_month, o.month_limit),
        ])}
        empty="In no organization: they can't make anything paid."
      />
    </Section>
  );
}

function SignedIn({ d, after }: { d: Detail; after: () => void }) {
  const end = async (key: string) => {
    if (
      !(await sure(
        key ? 'Sign out this session?' : `Sign ${d.user.name} out everywhere, in the studio and this console?`,
      ))
    )
      return;
    try {
      await api(`/api/admin/users/${d.user.id}/sign-out`, { method: 'POST', json: key ? { key } : {} });
      after();
    } catch (e) {
      failed(e);
    }
  };
  const others = d.sessions.filter((x) => !x.here);
  return (
    <Section title={`Signed in (${d.sessions.length})`}>
      {d.sessions.length ? (
        <Table
          head={['Where', 'Browser', 'Address', 'Last used', '']}
          rows={d.sessions.map((x) => [
            x.console ? 'Admin console' : 'Studio',
            browserName(x.agent),
            x.ip || '',
            ago(x.seen || x.created),
            x.here ? (
              <span key="h" className="muted small">
                You, here
              </span>
            ) : (
              <button key="b" className="btn small quiet" onClick={() => void end(x.key)}>
                Sign out
              </button>
            ),
          ])}
        />
      ) : (
        <p className="muted">Not signed in anywhere.</p>
      )}
      {others.length > 1 && (
        <button className="btn small quiet danger" style={{ marginTop: 8 }} onClick={() => void end('')}>
          Sign out everywhere
        </button>
      )}
    </Section>
  );
}

/** An item of theirs in the viewer: asked of the library (the area it always came from; a role that can't read it is
 *  told so), with Delete for those who may. */
function openItem(userId: number, id: number, after: () => void) {
  void api<{ items: (Item & { user_name: string })[] }>(`/api/admin/library?owner=${userId}`).then((found) => {
    const item = found.items.find((i) => i.id === id);
    if (!item) return void say('This item is no longer in their library.');
    openViewer(item, {
      base: '/api/admin/library',
      owner: true,
      actions: [
        {
          label: 'Delete from their library',
          danger: true,
          run: (close) => {
            void sure(`Delete "${item.name}" from ${item.user_name}'s library? This can't be undone.`).then((yes) => {
              if (!yes) return;
              void api('/api/admin/library/' + item.id, { method: 'DELETE' }).then(() => {
                close();
                after();
              }, failed);
            });
          },
        },
      ],
    });
  }, failed);
}

const usd = (value: number | null | undefined) => (value == null ? '' : '$' + Number(value).toFixed(4));

/** Their use in the organization they were opened from (fix 6): model, credits, our cost, times, last. */
function UseInOrg({ id, org }: { id: number; org: string }) {
  const query = useQuery({
    queryKey: ['console', 'user', id, 'org', org],
    queryFn: () => api<OrgUse>(`/api/admin/organizations/${org}/people/${id}`),
    retry: false,
  });
  if (query.error) return <p className="error">{query.error.message}</p>;
  if (!query.data) return null;
  const d = query.data;
  return (
    <div className={css('card')} data-testid="use-in-org">
      <div className={css('card-head')}>
        <h2>{`Use in ${d.organization.name}`}</h2>
        <span className="muted small">{d.role ? `Role: ${d.role}` : 'No longer in it'}</span>
      </div>
      <Table
        head={['Model', 'Credits', 'Our cost', 'Times', 'Last']}
        rows={d.usage.map((u) => [u.model, shownCredits(u.credits), usd(u.cost_usd), number(u.events), ago(u.last)])}
        empty="Nothing used there yet."
      />
    </div>
  );
}

function Body({ d, roles, after }: { d: Detail; roles: StaffRole[]; after: () => void }) {
  const u = d.user;
  return (
    <>
      <div className={css('drawer-title')}>
        <div className={css('avatar')}>{(u.name[0] || '?').toUpperCase()}</div>
        <div>
          <b>{u.name}</b>
          <div className="muted">{u.email}</div>
        </div>
        <span className={css('pill ' + (u.role !== 'user' ? 'running' : 'queued'))}>{u.role}</span>
        {u.mfa_enabled ? <span className={css('pill done')}>Two-step</span> : null}
        {u.disabled ? <span className={css('pill failed')}>Disabled</span> : null}
      </div>
      <div className={css('tiles')}>
        <Tile
          label="Used in organizations"
          value={shownCredits(u.org_used)}
          sub={`old credits: ${shownCredits(u.credits)}`}
        />
        <Tile
          label="Jobs"
          value={number(u.jobs)}
          sub={`${d.stats.done} done · ${d.stats.failed} failed · ${d.stats.cancelled} cancelled`}
        />
        <Tile label="GPU time" value={span(d.stats.gpu_seconds) || '0 s'} />
        <Tile
          label="Library"
          value={number(u.generations)}
          sub={`${bytes(d.storage_bytes)} · ${d.assets} assets · ${d.projects} projects`}
        />
      </div>
      <Actions u={u} roles={roles} after={after} />
      <div className={css('card user-wide')}>
        <Orgs d={d} />
      </div>
      <Section title="Account">
        <Facts
          pairs={[
            ['Joined', stamp(u.created)],
            ['Last sign-in', u.last_sign_in ? stamp(u.last_sign_in) : 'No active session'],
            ['Last job', u.last_job ? stamp(u.last_job) : 'Never'],
          ]}
        />
      </Section>
      <SignedIn d={d} after={after} />
      <Section title="Latest items">
        {d.items.length ? (
          <div className={css('thumbs')}>
            {d.items.map((i) => (
              <button
                key={i.id}
                type="button"
                className={css('thumb-box user-item')}
                title={`Open ${i.name}`}
                aria-label={`Open ${i.name}`}
                onClick={() => openItem(u.id, i.id, after)}
              >
                <Thumb item={i} />
              </button>
            ))}
          </div>
        ) : (
          <p className="muted">Nothing made yet.</p>
        )}
      </Section>
      <Section title="Latest jobs">
        <Table
          head={['Job', 'Status', 'Credits', 'Added']}
          rows={d.jobs.map((j) => [
            <div key="j">
              {j.name}
              <div className={j.error ? 'error small' : 'muted small'}>{j.error || j.summary}</div>
            </div>,
            <Pill key="p" status={j.status} />,
            shownCredits(j.cost),
            ago(j.created),
          ])}
          empty="No jobs yet."
        />
      </Section>
      <Section title="Credit history">
        <Table
          head={['When', 'Organization', 'Credits', 'Model', 'Our cost', 'Reason']}
          rows={d.credits.map((c) => [
            ago(c.created),
            c.org_name || 'Their own (old)',
            (c.amount > 0 ? '+' : '') + shownCredits(c.amount),
            c.model || '',
            c.cost_usd == null ? '' : '$' + Number(c.cost_usd).toFixed(4),
            (REASON[c.reason] || c.reason) +
              [c.job_name, c.note]
                .filter(Boolean)
                .map((x) => ` · ${x}`)
                .join(''),
          ])}
          empty="No credit changes."
        />
      </Section>
    </>
  );
}

/** The page of one person: /users/12, its link back keeping the list's search and filters. */
export function UserPage({ id }: { id: number }) {
  const client = useQueryClient();
  const { user, refresh } = useConsole();
  const reads = useReads();
  const location = useLocation();
  const org = new URLSearchParams(location.search).get('org') || '';
  const query = useQuery({
    queryKey: ['console', 'user', id],
    queryFn: () => api<Detail>('/api/admin/users/' + id),
    enabled: id > 0,
    retry: (count, e) => (e as { status?: number }).status !== 404 && count < 2,
  });
  const roles = useQuery({
    queryKey: ['console', 'user-roles'],
    queryFn: () => api<{ roles: StaffRole[] }>('/api/admin/roles').then((a) => a.roles),
    enabled: user.role === 'admin',
  });
  const name = query.data?.user.name;
  useEffect(() => {
    if (!name) return;
    document.title = `${name} · Users · Admin console`;
    return () => {
      document.title = 'Users · Admin console';
    };
  }, [name]);
  const after = () => {
    void client.invalidateQueries({ queryKey: ['console', 'user', id] });
    void refresh();
  };
  return (
    <div className={css('user-page')} data-testid="user-page">
      <div className="row">
        <BackTo path="/users" label="Users" />
      </div>
      {!(id > 0) || (query.error && (query.error as { status?: number }).status === 404) ? (
        <div className={css('card')}>
          <p style={{ margin: 0 }}>No such user.</p>
        </div>
      ) : query.error ? (
        <p className="error">{query.error.message}</p>
      ) : query.data ? (
        <>
          {org && reads('organizations') && <UseInOrg id={id} org={org} />}
          <Body d={query.data} roles={roles.data ?? []} after={after} />
        </>
      ) : (
        <Loading />
      )}
    </div>
  );
}
