// Manage team (/settings/team, Task 35 fix 2 and 5), by the user's sketch: Invite (Task 32's Add people) at the top
// right, the role limits ("Set limits"), requests for a higher limit, then the people: name, role, what each spent in
// the whole organization today and this month (never per project), and a ⋮ menu per person with Set limit, Change role
// and Remove, each only where allowed (the server's orgs.RULES, checked again on every change). Open invite links
// under them. The Owner, a Studio admin and Managers (GET /api/orgs/{ref}/team refuses the others). It was
// /settings/organization#people; this address was Studio accounts', which left Studio (fix 17).

import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useRef, useState, type FormEvent } from 'react';
import { api } from '../../../common/api';
import { ask as askConfirm } from '../../../common/components/Dialog';
import { FieldRow, Group, g } from '../../../common/components/Grouped';
import { Icon } from '../../../common/components/Icon/Icon';
import { NoticeLine } from '../../../common/components/NoticeLine';
import { s as pop } from '../../../common/components/Popover';
import { ErrorBanner, Skeleton } from '../../../common/components/States';
import { shownCredits } from '../../../common/format';
import { LinkRow, inviteLink } from '../../features/team/inviteDialog';
import team from '../../features/team/team.module.css';
import { ROLE_LABEL, type OrgRole } from '../../orgs';
import { useSession } from '../../session';
import { addPeopleDialog } from './AddPeople';
import { CreditsCard, PersonLimitsForm } from './CreditsCard';
import { OrgFrame, RoleLine, useRun, type Person, type Run, type Team } from './orgPage';
import { RequestsCard } from './RequestsCard';
import { InviteAsksCard } from './InviteAsks';
import s from './OrganizationPage.module.css';

export default function ManageTeamPage() {
  return <OrgFrame page="team">{(ref) => <Team key={ref} orgRef={ref} />}</OrgFrame>;
}

function Team({ orgRef }: { orgRef: string }) {
  const key = ['org', orgRef, 'team'];
  const found = useQuery<Team>({ queryKey: key, queryFn: () => api<Team>(`/api/orgs/${orgRef}/team`) });
  const { notice, run } = useRun(key);
  const { user } = useSession();
  const client = useQueryClient();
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
      <div className={g.pageHead + ' ' + s.teamHead}>
        <div>
          <h1>Manage team</h1>
          <RoleLine org={org} />
        </div>
        {org.may.add_people && (
          <button
            type="button"
            className="btn primary"
            data-testid="add-people"
            onClick={() =>
              void addPeopleDialog({
                orgRef: org.ref,
                orgName: org.name,
                roles: org.may.invite_roles,
                days: org.days,
                publicUrl: user.public_url,
              }).then((changed) => changed && void client.invalidateQueries({ queryKey: ['org', org.ref] }))
            }
          >
            <Icon name="addperson" />
            Invite
          </button>
        )}
      </div>
      <NoticeLine notice={notice} />
      <CreditsCard
        key={JSON.stringify(org.credits.limits)}
        orgRef={org.ref}
        role={org.role}
        credits={org.credits}
        run={run}
      />
      <RequestsCard orgRef={org.ref} orgName={org.name} role={org.role} />
      {/* Task 33B: requests to invite someone, from a Creator's project */}
      {org.may.add_people && <InviteAsksCard orgRef={org.ref} orgName={org.name} />}
      <PeopleCard org={org} run={run} />
      {org.may.add_people && <InvitesCard org={org} run={run} />}
    </div>
  );
}

type Editing = { id: number; what: 'limit' | 'role' } | null;

function PeopleCard({ org, run }: { org: Team; run: Run }) {
  const [editing, setEditing] = useState<Editing>(null);
  return (
    <Group title="People" aside={<span className={g.aside}>{org.people.length}</span>} id="people" tabIndex={-1}>
      <ul className={g.list} aria-label="People in the organization">
        {org.people.map((p) => {
          const limits = org.credits.people?.[String(p.user_id)];
          return (
            <li key={p.user_id} className={s.person} data-testid="team-person">
              <span className={s.who}>
                <span>
                  <b>{p.name}</b>
                  {p.me ? <span className="muted"> (you)</span> : null}
                </span>
                <span className={s.email}>{p.email}</span>
              </span>
              <span className={s.role}>{ROLE_LABEL[p.role]}</span>
              <span
                className={s.spend}
                aria-label={`${p.name} used ${shownCredits(p.used_today)} credits today and ${shownCredits(p.used_month)} this month`}
              >
                <span>
                  <span className="muted small">Today </span>
                  <b>{shownCredits(p.used_today)}</b>
                </span>
                <span>
                  <span className="muted small">This month </span>
                  <b>{shownCredits(p.used_month)}</b>
                </span>
              </span>
              <PersonMenu
                person={p}
                setLimit={!!limits?.may_set}
                onPick={(what) => setEditing({ id: p.user_id, what })}
                onRemove={() =>
                  void askConfirm({
                    title: `Remove ${p.name}?`,
                    message: `${p.name} loses every project of ${org.name} at once, and what they made there. Their work stays in its projects. Jobs already running finish; their running plans and agent messages stop.`,
                    confirm: 'Remove',
                    danger: true,
                  }).then((yes) =>
                    !yes
                      ? undefined
                      : run(
                          () => api<Team>(`/api/orgs/${org.ref}/members/${p.user_id}`, { method: 'DELETE' }),
                          'Removed.',
                        ),
                  )
                }
              />
              {editing?.id === p.user_id && editing.what === 'limit' && limits && (
                <PersonLimitsForm
                  orgRef={org.ref}
                  userId={p.user_id}
                  name={p.name}
                  info={limits}
                  run={run}
                  done={() => setEditing(null)}
                />
              )}
              {editing?.id === p.user_id && editing.what === 'role' && (
                <RoleForm org={org} person={p} run={run} done={() => setEditing(null)} />
              )}
            </li>
          );
        })}
      </ul>
    </Group>
  );
}

/** The ⋮ menu of one person: Set limit (the Owner), Change role and Remove (orgs.RULES). None when nothing is allowed. */
function PersonMenu({
  person,
  setLimit,
  onPick,
  onRemove,
}: {
  person: Person;
  setLimit: boolean;
  onPick: (what: 'limit' | 'role') => void;
  onRemove: () => void;
}) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (e: Event) => {
      if (e instanceof KeyboardEvent && e.key !== 'Escape') return;
      if (e.type === 'pointerdown' && box.current?.contains(e.target as Node)) return;
      setOpen(false);
    };
    window.addEventListener('pointerdown', close);
    window.addEventListener('keydown', close);
    return () => {
      window.removeEventListener('pointerdown', close);
      window.removeEventListener('keydown', close);
    };
  }, [open]);
  const role = person.roles_to.length > 0;
  if (!setLimit && !role && !person.removable) return <span className={s.menuSpace} aria-hidden="true" />;
  const pick = (fn: () => void) => () => {
    setOpen(false);
    fn();
  };
  return (
    <div ref={box} className={team.menuWrap}>
      <button
        className="icon-btn"
        type="button"
        aria-label={`Actions for ${person.name}`}
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
      >
        <Icon name="more" />
      </button>
      {open && (
        <div className={pop.menu + ' ' + team.menu} role="menu">
          {setLimit && (
            <button role="menuitem" type="button" className={pop['pop-item']} onClick={pick(() => onPick('limit'))}>
              Set limit
            </button>
          )}
          {role && (
            <button role="menuitem" type="button" className={pop['pop-item']} onClick={pick(() => onPick('role'))}>
              Change role
            </button>
          )}
          {person.removable && (
            <button role="menuitem" type="button" className={pop['pop-item']} onClick={pick(onRemove)}>
              Remove
            </button>
          )}
        </div>
      )}
    </div>
  );
}

function RoleForm({ org, person, run, done }: { org: Team; person: Person; run: Run; done: () => void }) {
  const now = person.role === 'admin' ? 'manager' : person.role;
  const [role, setRole] = useState<OrgRole>(now);
  return (
    <form
      className={s.ruleForm}
      aria-label={`Change the role of ${person.name}`}
      onSubmit={(e) => {
        e.preventDefault();
        void run(
          () =>
            api<Team>(`/api/orgs/${org.ref}/members/${person.user_id}`, {
              method: 'PUT',
              json: { role },
            }),
          `${person.name} is ${ROLE_LABEL[role] === 'Owner' ? 'the' : 'a'} ${ROLE_LABEL[role]} now.`,
        ).then(done);
      }}
    >
      <select aria-label={'Role of ' + person.name} value={role} onChange={(e) => setRole(e.target.value as OrgRole)}>
        {[...new Set([now, ...person.roles_to])].map((r) => (
          <option key={r} value={r} disabled={r !== now && !person.roles_to.includes(r)}>
            {ROLE_LABEL[r]}
          </option>
        ))}
      </select>
      <button className="btn small" type="submit" disabled={role === now}>
        Save
      </button>
      <button className="btn small quiet" type="button" onClick={done}>
        Cancel
      </button>
    </form>
  );
}

function InvitesCard({ org, run }: { org: Team; run: Run }) {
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
    <Group title="Invite links">
      <p className={g.note}>Or make an invite link instead, for anyone who wants one.</p>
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
                          { method: 'POST' },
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
