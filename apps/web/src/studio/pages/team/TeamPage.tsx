// Studio accounts (/settings/team, was Manage team), for Studio admins, with no organization tools: who is in the
// team and what each spends, open invites, the studio's daily
// limit, and a few changes to a person. A member who types the address gets what any unknown address gets. Changes
// need the admin's own two-step sign-in; without it the page is read only. Deleting accounts, passwords, two-step and
// making admins stay in the admin console. Loaded only when opened. One centred column (Task 26, A4): each member a
// line of a grouped list, what the table's columns said under their name.

import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useRef, useState } from 'react';
import { Link, Navigate } from 'react-router';
import { api } from '../../../common/api';
import { ask, DialogHead, openDialog } from '../../../common/components/Dialog';
import { Icon } from '../../../common/components/Icon/Icon';
import { g } from '../../../common/components/Grouped';
import { s as pop } from '../../../common/components/Popover';
import { EmptyState, ErrorBanner, Skeleton } from '../../../common/components/States';
import { ago, shownCredits, tabTitle } from '../../../common/format';
import { inviteDialog, inviteLink, LinkRow } from '../../features/team/inviteDialog';
import s from '../../features/team/team.module.css';
import { LANDING } from '../../pages';
import { useUser } from '../../session';

type Member = {
  id: number;
  name: string;
  email: string;
  role: string;
  role_label: string;
  credits: number;
  mfa_enabled: number;
  disabled: number;
  last_sign_in: number | null;
  used_day: number;
  used_month: number;
};
type Invite = {
  id: number;
  email: string;
  expires: number;
  expired: boolean;
  projects: { name: string; role: string }[];
};
type Team = {
  summary: { members: number; open_invites: number; used_month: number };
  members: Member[];
  next_offset: number | null;
  invites: Invite[];
  may_change: boolean;
  me: number;
  days: number;
};

const n = (value: number) => value.toLocaleString();

export default function TeamPage() {
  const user = useUser();
  if (user.role !== 'admin') return <Navigate to={LANDING} replace />;
  return <Team />;
}

function Team() {
  const user = useUser();
  const client = useQueryClient();
  const [typed, setTyped] = useState('');
  const [q, setQ] = useState('');
  const [offset, setOffset] = useState(0);
  useEffect(() => tabTitle('Studio accounts'), []);
  useEffect(() => {
    const t = setTimeout(() => {
      setQ(typed.trim());
      setOffset(0);
    }, 250);
    return () => clearTimeout(t);
  }, [typed]);
  const key = ['team', q, offset];
  const team = useQuery({
    queryKey: key,
    queryFn: () => api<Team>(`/api/team?q=${encodeURIComponent(q)}&offset=${offset}`),
  });
  const reload = () => void client.invalidateQueries({ queryKey: ['team'] });
  const data = team.data;
  const may = !!data?.may_change;

  return (
    <div className={g.page + ' ' + s.page}>
      <div className={s.top}>
        <h1>Studio accounts</h1>
        <button
          className="btn primary"
          type="button"
          disabled={!may}
          onClick={() => void inviteDialog({ publicUrl: user.public_url }).then((made) => made && reload())}
        >
          <Icon name="addperson" />
          Invite
        </button>
      </div>
      {team.isError && <ErrorBanner error={team.error} onRetry={() => void team.refetch()} />}
      {data && !may && (
        <p className={s.notice} role="note">
          {'This page is read only until your own two-step sign-in is on. '}
          <Link to="/settings">Turn it on in Settings</Link>.
        </p>
      )}
      {data ? (
        <div className={s.tiles}>
          <div className={s.tile}>
            <span className="muted small">Members</span>
            <b>{n(data.summary.members)}</b>
          </div>
          <div className={s.tile}>
            <span className="muted small">Open invites</span>
            <b>{n(data.summary.open_invites)}</b>
          </div>
          <div className={s.tile}>
            <span className="muted small">Old credits used this month</span>
            <b>{shownCredits(data.summary.used_month)}</b>
          </div>
        </div>
      ) : (
        !team.isError && (
          <div className={s.tiles}>
            <Skeleton count={3} shape="line" />
          </div>
        )
      )}

      <section className={s.section} aria-labelledby="team-members">
        <h2 id="team-members" className={g.title}>
          Members
        </h2>
        <input
          className={s.search}
          type="search"
          placeholder="Search by name or email"
          aria-label="Search members"
          value={typed}
          onChange={(e) => setTyped(e.target.value)}
        />
        {data && !data.members.length ? (
          <EmptyState icon="search">No one matches.</EmptyState>
        ) : (
          <ul className={g.list} aria-labelledby="team-members">
            {(data?.members ?? []).map((m) => (
              <li key={m.id} className={s.member + (m.disabled ? ' ' + s.off : '')}>
                <div className={s.who}>
                  <b>
                    {m.name}
                    {m.id === data?.me && <span className={s.badge}>You</span>}
                    {m.disabled ? <span className={s.badge}>Off</span> : null}
                  </b>
                  <span className={s.address}>{m.email}</span>
                  <span className={s.facts}>
                    {`Old credits ${shownCredits(m.credits)} · Used of them today ${shownCredits(m.used_day)} · This month ${shownCredits(m.used_month)}`}
                    {` · Last sign-in ${m.last_sign_in ? ago(m.last_sign_in) : 'Never'} · Two-step ${m.mfa_enabled ? 'On' : 'Off'}`}
                  </span>
                </div>
                <span className={s.badge}>{m.role === 'admin' ? 'Admin' : m.role_label}</span>
                <PersonMenu member={m} may={may && m.id !== data?.me && m.role !== 'admin'} onDone={reload} />
              </li>
            ))}
          </ul>
        )}
        {data && (offset > 0 || data.next_offset != null) && (
          <div className={s.linkButtons}>
            <button
              className="btn small"
              type="button"
              disabled={!offset}
              onClick={() => setOffset(Math.max(0, offset - 50))}
            >
              Previous
            </button>
            <button
              className="btn small"
              type="button"
              disabled={data.next_offset == null}
              onClick={() => setOffset(data.next_offset ?? offset)}
            >
              Next
            </button>
          </div>
        )}
      </section>

      <section className={s.section} aria-labelledby="team-invites">
        <h2 id="team-invites" className={g.title}>
          Open invites
        </h2>
        {data && !data.invites.length ? (
          <EmptyState icon="addperson">No open invites.</EmptyState>
        ) : (
          <div className={s.tableWrap}>
            <table className={s.table}>
              <thead>
                <tr>
                  <th>Email</th>
                  <th>Project</th>
                  <th>Expires</th>
                  <th>
                    <span className={s.said}>Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {(data?.invites ?? []).map((i) => (
                  <tr key={i.id}>
                    <td>{i.email}</td>
                    <td>{i.projects.length ? i.projects.map((p) => `${p.name} (${p.role})`).join(', ') : 'None'}</td>
                    <td>{i.expired ? 'Expired' : new Date(i.expires * 1000).toLocaleDateString()}</td>
                    <td>
                      <div className={s.linkButtons}>
                        <button
                          className="btn small"
                          type="button"
                          disabled={!may}
                          onClick={() => void newLink(i, data!.days, user.public_url).then(reload)}
                        >
                          New link
                        </button>
                        <button
                          className="btn small quiet"
                          type="button"
                          disabled={!may}
                          onClick={() => void revoke(i).then(reload)}
                        >
                          Revoke
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <p className={g.note}>
          Studio can't send email. An invite is a private link you copy and send yourself; it works once.
        </p>
      </section>
    </div>
  );
}

async function newLink(invite: Invite, days: number, publicUrl?: string) {
  const made = await api<{ id: number; email: string; token: string }>(`/api/team/invites/${invite.id}/renew`, {
    method: 'POST',
  });
  await openDialog<boolean>(
    (close) => (
      <>
        <DialogHead title="New link" onClose={() => close(true)} />
        <p className="muted small">The old link no longer works. This one is shown only now.</p>
        <LinkRow invite={made} link={inviteLink(made.token, publicUrl)} days={days} />
        <div className={s.buttons}>
          <button className="btn primary" type="button" onClick={() => close(true)}>
            Done
          </button>
        </div>
      </>
    ),
    { label: 'New link' },
  );
}

async function revoke(invite: Invite) {
  if (
    await ask({
      title: `Revoke the invite for ${invite.email}?`,
      message: 'Its link stops working.',
      confirm: 'Revoke',
      danger: true,
    })
  )
    await api(`/api/team/invites/${invite.id}`, { method: 'DELETE' });
}

/** The actions on one person: see their projects, sign out everywhere, turn off. (Nobody has credits or a limit of
 * their own any more: credits belong to organizations, and an organization sets its people's limits.) */
function PersonMenu({ member, may, onDone }: { member: Member; may: boolean; onDone: () => void }) {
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
  const act = (fn: () => Promise<unknown>) => async () => {
    setOpen(false);
    try {
      await fn();
      onDone();
    } catch (e) {
      await ask({ title: "Couldn't do that", message: (e as Error).message, confirm: 'OK', cancel: null });
    }
  };
  const base = `/api/team/members/${member.id}`;
  return (
    <div ref={box} className={s.menuWrap}>
      <button
        className="icon-btn"
        type="button"
        aria-label={`Actions for ${member.name}`}
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
      >
        <Icon name="more" />
      </button>
      {open && (
        <div className={pop.menu + ' ' + s.menu} role="menu">
          <button role="menuitem" type="button" className={pop['pop-item']} onClick={act(() => seeProjects(member))}>
            See their projects
          </button>
          {may && (
            <>
              <button
                role="menuitem"
                type="button"
                className={pop['pop-item']}
                onClick={act(async () => {
                  if (await ask({ title: `Sign ${member.name} out everywhere?`, confirm: 'Sign out', danger: true }))
                    await api(`${base}/sign-out`, { method: 'POST' });
                })}
              >
                Sign out everywhere
              </button>
              <button
                role="menuitem"
                type="button"
                className={pop['pop-item']}
                onClick={act(async () => {
                  const off = !member.disabled;
                  if (
                    !off ||
                    (await ask({
                      title: `Turn off ${member.name}'s account?`,
                      message: "They are signed out at once and can't sign in until it is turned on again.",
                      confirm: 'Turn off',
                      danger: true,
                    }))
                  )
                    await api(`${base}/disabled`, { method: 'PUT', json: { disabled: off } });
                })}
              >
                {member.disabled ? 'Enable' : 'Disable'}
              </button>
            </>
          )}
        </div>
      )}
    </div>
  );
}

async function seeProjects(member: Member) {
  const found = await api<{ projects: { id: number; name: string; role: string }[]; labels: Record<string, string> }>(
    `/api/team/members/${member.id}/projects`,
  );
  await ask({
    title: `${member.name}'s projects`,
    message: found.projects.length
      ? found.projects.map((p) => `${p.name}: ${found.labels[p.role] ?? p.role}`).join('\n')
      : 'No projects yet.',
    confirm: 'OK',
    cancel: null,
  });
}
