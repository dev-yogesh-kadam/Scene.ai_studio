// Organization settings (/settings/organization): the organization shown now (orgs.tsx), as api/orgs.py answers it.
// Its name, its credits and spending limits (Task 5), its people and their roles, invites, public video links, handing it over, leaving it and deleting it. The
// page shows each person what their role may do (`may`); the server checks every change again. One centred column of
// grouped lists (Task 26, A4 and F4).

import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useId, useState, type FormEvent } from 'react';
import { Link, useLocation, useNavigate } from 'react-router';
import { api } from '../../../common/api';
import { ask as askConfirm } from '../../../common/components/Dialog';
import { FieldRow, Group, g } from '../../../common/components/Grouped';
import { ErrorBanner, Skeleton } from '../../../common/components/States';
import { tabTitle } from '../../../common/format';
import { LinkRow, inviteLink } from '../../features/team/inviteDialog';
import { newOrgDialog } from '../../orgDialogs';
import { CreditsCard, PersonLimits, type OrgCredits } from './CreditsCard';
import { RequestsCard } from './RequestsCard';
import { UsageCard } from './UsageCard';
import { ORGS, ROLE_LABEL, useCurrentOrg, type OrgRole } from '../../orgs';
import { useSession } from '../../session';
import { NoticeLine, type Notice } from '../../../common/components/NoticeLine';
import s from './OrganizationPage.module.css';

type Person = {
  user_id: number;
  name: string;
  email: string;
  role: OrgRole;
  joined: number;
  me: boolean;
  removable: boolean;
};
type Invite = {
  id: number;
  email: string;
  org_role: OrgRole;
  created: number;
  expires: number;
  expired: boolean;
  changeable: boolean;
  invited_by: string;
  projects: { id: number; name: string; role: string }[];
};
type Settings = {
  ref: string;
  name: string;
  role: OrgRole;
  public_links: boolean;
  people: Person[];
  invites?: Invite[];
  days: number;
  credits: OrgCredits;
  may: {
    limits: boolean;
    rename: boolean;
    roles: boolean;
    hand_over: boolean;
    delete: boolean;
    invite: boolean;
    invite_roles: OrgRole[];
    public_links: boolean;
    leave: boolean;
  };
};

export default function OrganizationPage() {
  const shown = useCurrentOrg();
  const { user } = useSession();
  useEffect(() => tabTitle('Organization settings'), []);
  if (shown.loading)
    return (
      <div className={g.page} aria-busy="true">
        <Skeleton count={4} shape="line" />
      </div>
    );
  if (shown.error) return <ErrorBanner error={shown.error} onRetry={shown.retry} />;
  if (!shown.current)
    return (
      <div className={g.page}>
        <div className={g.pageHead}>
          <h1>Organization settings</h1>
        </div>
        <div className={s.none}>
          <p>
            {shown.isOlder
              ? 'Older projects belong to no organization, so there is nothing to set here.'
              : 'You are in no organization yet.'}
          </p>
          <button type="button" className="btn primary" onClick={() => void newOrgDialog(user.id)}>
            Create an organization
          </button>
        </div>
      </div>
    );
  return <Organization key={shown.current.ref} orgRef={shown.current.ref} />;
}

function Organization({ orgRef }: { orgRef: string }) {
  const client = useQueryClient();
  const key = ['org', orgRef];
  const found = useQuery<Settings>({ queryKey: key, queryFn: () => api<Settings>('/api/orgs/' + orgRef) });
  const [notice, setNotice] = useState<Notice>(null);
  const set = (data: Settings) => {
    client.setQueryData(key, data);
    void client.invalidateQueries({ queryKey: ORGS });
  };
  const run = async (work: () => Promise<Settings | void>, ok = '') => {
    setNotice(null);
    try {
      const data = await work();
      if (data) set(data);
      if (ok) setNotice({ ok: true, text: ok });
    } catch (err) {
      setNotice({ ok: false, text: (err as Error).message });
    }
  };
  const { hash } = useLocation();
  const loaded = !!found.data;
  // Usage and Manage team (the account menu, Task 15) are parts of this page: #usage and #people go to them
  useEffect(() => {
    const part = loaded && (hash === '#usage' || hash === '#people') ? document.getElementById(hash.slice(1)) : null;
    if (!part) return;
    part.scrollIntoView({ block: 'start' });
    part.focus({ preventScroll: true });
  }, [hash, loaded]);
  if (found.isPending)
    return (
      <div className={g.page} aria-busy="true">
        <Skeleton count={4} shape="line" />
      </div>
    );
  if (found.isError) return <ErrorBanner error={found.error} onRetry={() => void found.refetch()} />;
  const org = found.data;
  return (
    <div className={g.page}>
      <div className={g.pageHead}>
        <h1>{org.name}</h1>
        <span className="muted">
          You are {ROLE_LABEL[org.role] === 'Admin' ? 'an Admin' : 'its ' + ROLE_LABEL[org.role]}
        </span>
      </div>
      <NoticeLine notice={notice} />
      <NameCard org={org} run={run} />
      <CreditsCard
        key={JSON.stringify(org.credits.limits)}
        orgRef={org.ref}
        role={org.role}
        credits={org.credits}
        run={run}
      />
      <RequestsCard orgRef={org.ref} orgName={org.name} role={org.role} />
      <PeopleCard org={org} run={run} />
      <UsageCard orgRef={org.ref} />
      {org.may.invite && <InvitesCard org={org} run={run} />}
      <LinksCard org={org} run={run} />
      <DangerCard org={org} run={run} />
    </div>
  );
}

type Run = (work: () => Promise<Settings | void>, ok?: string) => Promise<void>;

function NameCard({ org, run }: { org: Settings; run: Run }) {
  const [name, setName] = useState(org.name);
  return (
    <Group title="Name" note={org.may.rename ? undefined : 'Only its Owner renames it.'}>
      {org.may.rename ? (
        <form
          className={g.list}
          onSubmit={(e) => {
            e.preventDefault();
            void run(() => api<Settings>('/api/orgs/' + org.ref, { method: 'PUT', json: { name } }), 'Renamed.');
          }}
        >
          <FieldRow
            label="Organization name"
            after={
              <button className="btn small" type="submit" disabled={!name.trim() || name.trim() === org.name}>
                Save
              </button>
            }
          >
            <input type="text" maxLength={60} required value={name} onChange={(e) => setName(e.target.value)} />
          </FieldRow>
        </form>
      ) : (
        <div className={g.list}>
          <div className={g.row}>
            <span className={g.name}>Organization name</span>
            <span className={g.value}>{org.name}</span>
          </div>
        </div>
      )}
    </Group>
  );
}

function PeopleCard({ org, run }: { org: Settings; run: Run }) {
  const { user } = useSession();
  return (
    <Group title="People" aside={<span className={g.aside}>{org.people.length}</span>} id="people" tabIndex={-1}>
      <ul className={g.list} aria-label="People in the organization">
        {org.people.map((p) => (
          <li key={p.user_id} className={s.person}>
            <span className={s.who}>
              <span>
                <b>{p.name}</b>
                {p.me ? <span className="muted"> (you)</span> : null}
              </span>
              <span className={s.email}>{p.email}</span>
            </span>
            {org.may.roles && !p.me && p.role !== 'owner' ? (
              <select
                className={g.control + ' ' + g.short}
                aria-label={'Role of ' + p.name}
                value={p.role}
                onChange={(e) =>
                  void run(() =>
                    api<Settings>(`/api/orgs/${org.ref}/members/${p.user_id}`, {
                      method: 'PUT',
                      json: { role: e.target.value },
                    }),
                  )
                }
              >
                <option value="admin">Admin</option>
                <option value="member">Member</option>
              </select>
            ) : (
              <span className={s.role}>{ROLE_LABEL[p.role]}</span>
            )}
            {p.removable && (
              <button
                type="button"
                className="btn small quiet"
                aria-label={'Remove ' + p.name}
                onClick={() =>
                  void askConfirm({
                    title: `Remove ${p.name}?`,
                    message: `${p.name} loses every project of ${org.name} at once, and what they made there. Their work stays in its projects. Jobs already running finish; their running plans and agent messages stop.`,
                    confirm: 'Remove',
                  }).then((yes) =>
                    !yes
                      ? undefined
                      : run(
                          () => api<Settings>(`/api/orgs/${org.ref}/members/${p.user_id}`, { method: 'DELETE' }),
                          'Removed.',
                        ),
                  )
                }
              >
                Remove
              </button>
            )}
            {org.credits.people?.[String(p.user_id)] && (
              <PersonLimits
                orgRef={org.ref}
                userId={p.user_id}
                name={p.name}
                info={org.credits.people[String(p.user_id)]}
                run={run}
              />
            )}
          </li>
        ))}
      </ul>
      {org.may.hand_over && org.people.length > 1 && <HandOver org={org} run={run} me={user.id} />}
    </Group>
  );
}

function HandOver({ org, run, me }: { org: Settings; run: Run; me: number }) {
  const others = org.people.filter((p) => p.user_id !== me);
  const [to, setTo] = useState(String(others[0]?.user_id ?? ''));
  return (
    <form
      className={g.list}
      onSubmit={(e) => {
        e.preventDefault();
        const person = others.find((p) => String(p.user_id) === to);
        if (!person) return;
        void askConfirm({
          title: `Make ${person.name} the Owner?`,
          message: `${person.name} becomes the Owner of ${org.name} and you become an Admin. Only the new Owner can undo it.`,
          confirm: 'Hand over',
        }).then((yes) =>
          !yes
            ? undefined
            : run(
                () =>
                  api<Settings>(`/api/orgs/${org.ref}/hand-over`, {
                    method: 'POST',
                    json: { user_id: person.user_id },
                  }),
                'Handed over.',
              ),
        );
      }}
    >
      <FieldRow
        label="Hand the organization over to"
        after={
          <button type="submit" className="btn small">
            Hand over
          </button>
        }
      >
        <select value={to} onChange={(e) => setTo(e.target.value)}>
          {others.map((p) => (
            <option key={p.user_id} value={p.user_id}>
              {p.name} ({p.email})
            </option>
          ))}
        </select>
      </FieldRow>
    </form>
  );
}

function InvitesCard({ org, run }: { org: Settings; run: Run }) {
  const { user } = useSession();
  const projects = useQuery<{ projects: { id: number; name: string }[] }>({
    queryKey: ['org-projects', org.ref],
    queryFn: () => api(`/api/orgs/${org.ref}/projects`),
  });
  const [emails, setEmails] = useState('');
  const [role, setRole] = useState<OrgRole>('member');
  const [project, setProject] = useState('');
  const [projectRole, setProjectRole] = useState('creator');
  const [made, setMade] = useState<{ email: string; token: string }[]>([]);
  const [error, setError] = useState('');
  const client = useQueryClient();
  const send = async (e: FormEvent) => {
    e.preventDefault();
    setError('');
    const list = emails.split(/[\s,;]+/).filter(Boolean);
    try {
      const answer = await api<{ invites: { email: string; token: string }[] }>(`/api/orgs/${org.ref}/invites`, {
        method: 'POST',
        json: { emails: list, role, ...(project ? { project_id: Number(project), project_role: projectRole } : {}) },
      });
      setMade(answer.invites);
      setEmails('');
      void client.invalidateQueries({ queryKey: ['org', org.ref] });
    } catch (err) {
      setError((err as Error).message);
    }
  };
  return (
    <Group title="Invites">
      <form className={g.list} onSubmit={(e) => void send(e)}>
        <FieldRow label="Emails">
          <input
            type="text"
            required
            value={emails}
            placeholder="name@example.com"
            onChange={(e) => setEmails(e.target.value)}
          />
        </FieldRow>
        <FieldRow label="Role">
          <select value={role} onChange={(e) => setRole(e.target.value as OrgRole)}>
            {org.may.invite_roles.map((r) => (
              <option key={r} value={r}>
                {ROLE_LABEL[r]}
              </option>
            ))}
          </select>
        </FieldRow>
        <FieldRow label="Also to a project (optional)">
          <select value={project} onChange={(e) => setProject(e.target.value)}>
            <option value="">No project</option>
            {(projects.data?.projects ?? []).map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        </FieldRow>
        {project && (
          <FieldRow label="Role in the project">
            <select value={projectRole} onChange={(e) => setProjectRole(e.target.value)}>
              <option value="viewer">Viewer</option>
              <option value="creator">Creator</option>
              <option value="manager">Manager</option>
            </select>
          </FieldRow>
        )}
        <div className={g.row + ' ' + g.actions}>
          <button className="btn small primary" type="submit">
            Make invite links
          </button>
        </div>
      </form>
      <p className="error notice" role={error ? 'alert' : undefined}>
        {error}
      </p>
      <p className={g.note}>
        Studio sends no email: each invite is a private link you copy and send. It works once, for {org.days} days. A
        new account can be made with it only while sign-up is open; nobody gets credits from it.
      </p>
      {made.length > 0 && (
        <div className={s.made} aria-live="polite">
          <p>Copy each link now: it is shown only this once.</p>
          {made.map((m) => (
            <LinkRow key={m.email} invite={m} link={inviteLink(m.token, user.public_url)} days={org.days} />
          ))}
        </div>
      )}
      <h3 className={g.subTitle}>Open invites</h3>
      {(org.invites ?? []).length === 0 ? (
        <div className={g.list}>
          <p className={g.row + ' ' + g.empty}>None.</p>
        </div>
      ) : (
        <ul className={g.list}>
          {(org.invites ?? []).map((i) => (
            <li key={i.id} className={s.person}>
              <span className={s.who}>
                <b>{i.email}</b>
                <span className={s.email}>
                  {ROLE_LABEL[i.org_role]}
                  {i.projects.length ? ' · ' + i.projects.map((p) => p.name).join(', ') : ''} · by{' '}
                  {i.invited_by || 'someone'}
                  {i.expired ? ' · expired' : ''}
                </span>
              </span>
              {i.changeable && (
                <span className={g.end}>
                  <button
                    type="button"
                    className="btn small quiet"
                    onClick={() =>
                      void run(async () => {
                        const again = await api<{ email: string; token: string }>(
                          `/api/orgs/${org.ref}/invites/${i.id}/renew`,
                          {
                            method: 'POST',
                          },
                        );
                        setMade([again]);
                      })
                    }
                  >
                    New link
                  </button>
                  <button
                    type="button"
                    className="btn small quiet"
                    aria-label={'Revoke the invite to ' + i.email}
                    onClick={() =>
                      void run(async () => {
                        await api(`/api/orgs/${org.ref}/invites/${i.id}`, { method: 'DELETE' });
                        await client.invalidateQueries({ queryKey: ['org', org.ref] });
                      }, 'Revoked.')
                    }
                  >
                    Revoke
                  </button>
                </span>
              )}
            </li>
          ))}
        </ul>
      )}
    </Group>
  );
}

function LinksCard({ org, run }: { org: Settings; run: Run }) {
  const note = useId();
  return (
    <Group
      title="Public video links"
      noteId={note}
      note={
        <>
          <p>Turning this off ends every public link to this organization&apos;s videos.</p>
          {!org.may.public_links && <p>Only its Owner or an Admin changes this.</p>}
        </>
      }
    >
      <div className={g.list}>
        <label className={g.row}>
          <span className={g.name}>Allow links anyone can open without an account</span>
          <input
            type="checkbox"
            role="switch"
            className="switch"
            aria-describedby={note}
            checked={org.public_links}
            disabled={!org.may.public_links}
            onChange={(e) =>
              void run(
                () =>
                  api<Settings>('/api/orgs/' + org.ref, { method: 'PUT', json: { public_links: e.target.checked } }),
                e.target.checked
                  ? 'Public links are allowed.'
                  : 'Public links are off. Every public link here has ended.',
              )
            }
          />
        </label>
      </div>
    </Group>
  );
}

function DangerCard({ org, run }: { org: Settings; run: Run }) {
  const navigate = useNavigate();
  const client = useQueryClient();
  const { user } = useSession();
  const [typed, setTyped] = useState('');
  return (
    <Group
      title={org.may.delete ? 'Delete' : 'Leave'}
      note={
        <>
          {org.may.leave && <p>You lose every project of {org.name} at once. What you made there stays in it.</p>}
          {org.may.delete && (
            <p>
              Its projects and links stop opening for everyone. Hand it over first if you only want to leave. Only a
              Studio admin can restore it. It can&apos;t be deleted while work runs in it.
            </p>
          )}
          <p>
            <Link to="/projects">Back to projects</Link>
          </p>
        </>
      }
    >
      {org.may.leave && (
        <div className={g.list}>
          <div className={g.row}>
            <span className={g.name}>{`Leave ${org.name}`}</span>
            <button
              type="button"
              className="btn small"
              onClick={() =>
                void askConfirm({
                  title: `Leave ${org.name}?`,
                  message: 'You can come back only with a new invite.',
                  confirm: 'Leave',
                }).then((yes) =>
                  !yes
                    ? undefined
                    : run(async () => {
                        await api(`/api/orgs/${org.ref}/members/${user.id}`, { method: 'DELETE' });
                        await client.invalidateQueries();
                        void navigate('/projects');
                      }),
                )
              }
            >
              Leave organization
            </button>
          </div>
        </div>
      )}
      {org.may.delete && (
        <form
          className={g.list}
          onSubmit={(e) => {
            e.preventDefault();
            void run(async () => {
              await api('/api/orgs/' + org.ref, { method: 'DELETE', json: { name: typed } });
              await client.invalidateQueries();
              void navigate('/projects');
            });
          }}
        >
          <FieldRow
            label={`Type “${org.name}” to delete it`}
            after={
              <button className="btn small danger" type="submit" disabled={typed.trim() !== org.name}>
                Delete organization
              </button>
            }
          >
            <input type="text" value={typed} onChange={(e) => setTyped(e.target.value)} />
          </FieldRow>
        </form>
      )}
    </Group>
  );
}
