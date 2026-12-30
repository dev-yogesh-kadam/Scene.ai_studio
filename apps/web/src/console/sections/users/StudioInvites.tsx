// Studio invite links in the console's Users (Task 35, fix 17): moved here from Studio's Studio accounts page
// (/settings/team), which left Studio. A Studio admin makes a private link for someone to make their account (even
// while sign-up is closed; it gives no credits), optionally to an older project of theirs with a role, gives an open
// invite a New link, or revokes it. Changes need the admin's own two-step sign-in (the server says so). Only for the
// admin: the server's area "team" is ADMIN_ONLY (staff.py), so no other staff role sees it or gets its data.
// Self-contained: one card, its own requests (/api/admin/team/...), so the Users page around it can change freely.

import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { api } from '../../../common/api';
import { Field } from '../../../common/components/AuthForm';
import { DialogHead, openDialog } from '../../../common/components/Dialog';
import { LinkRow, inviteLink } from '../../../studio/features/team/inviteDialog';
import { Table, failed, sure } from '../shared/ui';
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/components/Shared2.module.css';
import css1 from '../../../common/components/Shared3.module.css';
import css2 from '../shared/Console.module.css';
const css = classesOf(css0, css1, css2);

type Invite = {
  id: number;
  email: string;
  expires: number;
  expired: boolean;
  projects: { name: string; role: string }[];
};
type Open = { invites: Invite[]; days: number; may_change: boolean; studio_url: string };
type Made = { id: number; email: string; token: string };
const KEY = ['console', 'studio-invites'];
const EMAIL = /[^\s,;<>()"']+@[^\s,;<>()"']+\.[^\s,;<>()"']+/g;

export function StudioInvites() {
  const client = useQueryClient();
  const found = useQuery({ queryKey: KEY, queryFn: () => api<Open>('/api/admin/team/invites') });
  const reload = () => void client.invalidateQueries({ queryKey: KEY });
  const d = found.data;
  const may = !!d?.may_change;
  const links = (made: Made[], title: string) =>
    openDialog<boolean>(
      (close) => (
        <>
          <DialogHead title={title} onClose={() => close(true)} />
          <p className="muted small">
            {`Studio can't send email: copy each link and send it yourself. Each works once, for ${d?.days ?? 7} days, and is shown only now.`}
          </p>
          {made.map((m) => (
            <LinkRow key={m.id} invite={m} link={inviteLink(m.token, d?.studio_url)} days={d?.days ?? 7} />
          ))}
          <div style={{ display: 'flex', justifyContent: 'flex-end', marginTop: 12 }}>
            <button className="btn primary" type="button" onClick={() => close(true)}>
              Done
            </button>
          </div>
        </>
      ),
      { label: title },
    );
  return (
    <div className={css('card')} data-testid="studio-invites" style={{ marginTop: 16 }}>
      <div className={css('card-head')}>
        <h2>Studio invite links</h2>
        <button
          className="btn small primary"
          type="button"
          disabled={!may}
          onClick={() =>
            void openDialog<Made[] | null>((close) => <MakeInvites close={close} />, {
              label: 'Make Studio invites',
            }).then((made) => {
              reload();
              if (made?.length) void links(made, 'Send these links');
            })
          }
        >
          Make invite links
        </button>
      </div>
      {d && !may && (
        <p className="muted small">Read only until your own two-step sign-in is on (Studio&apos;s Settings).</p>
      )}
      <Table
        head={['Email', 'Project', 'Expires', '']}
        rows={(d?.invites ?? []).map((i) => [
          i.email,
          i.projects.length ? i.projects.map((p) => `${p.name} (${p.role})`).join(', ') : 'None',
          i.expired ? 'Expired' : new Date(i.expires * 1000).toLocaleDateString(),
          <span key="a" style={{ display: 'flex', gap: 6 }}>
            <button
              className="btn small"
              type="button"
              disabled={!may}
              onClick={() =>
                void api<Made>(`/api/admin/team/invites/${i.id}/renew`, { method: 'POST' })
                  .then((made) => {
                    reload();
                    return links([made], 'New link');
                  })
                  .catch(failed)
              }
            >
              New link
            </button>
            <button
              className="btn small quiet"
              type="button"
              disabled={!may}
              aria-label={'Revoke the invite to ' + i.email}
              onClick={() =>
                void sure(`Revoke the invite for ${i.email}? Its link stops working.`).then((yes) =>
                  yes
                    ? api(`/api/admin/team/invites/${i.id}`, { method: 'DELETE' }).then(reload).catch(failed)
                    : undefined,
                )
              }
            >
              Revoke
            </button>
          </span>,
        ])}
        empty={found.isError ? (found.error as Error).message : 'No open Studio invites.'}
      />
      <p className="muted small" style={{ marginTop: 8 }}>
        For someone to make their account, even while sign-up is closed. It gives no credits: they join an organization
        to make things. An organization&apos;s own invites are in its Manage team in Studio.
      </p>
    </div>
  );
}

function MakeInvites({ close }: { close: (made?: Made[] | null) => void }) {
  const projects = useQuery({
    queryKey: [...KEY, 'projects'],
    queryFn: () => api<{ projects: { id: number; name: string; role: string }[] }>('/api/admin/team/projects'),
  }).data?.projects;
  const [emails, setEmails] = useState('');
  const [project, setProject] = useState('');
  const [role, setRole] = useState('viewer');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const owner = projects?.find((p) => String(p.id) === project)?.role === 'owner';
  const send = async () => {
    const list = (emails.match(EMAIL) || []).map((e) => e.toLowerCase());
    EMAIL.lastIndex = 0;
    if (!list.length) return setError('Type at least one email address.');
    setBusy(true);
    setError('');
    try {
      const made = await api<{ invites: Made[] }>('/api/admin/team/invites', {
        method: 'POST',
        json: { emails: list, ...(project ? { project_id: Number(project), role } : {}) },
      });
      close(made.invites);
    } catch (e) {
      setError((e as Error).message);
    }
    setBusy(false);
  };
  return (
    <>
      <DialogHead title="Make Studio invites" onClose={() => close(null)} />
      <Field label="Email address(es)">
        <textarea
          rows={2}
          value={emails}
          placeholder="sam@example.com, alex@example.com"
          onChange={(e) => setEmails(e.target.value)}
          autoFocus
        />
      </Field>
      <Field label="Older project (optional)">
        <select value={project} onChange={(e) => setProject(e.target.value)}>
          <option value="">None</option>
          {(projects ?? []).map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </select>
      </Field>
      <Field label="Role in it">
        <select value={role} disabled={!project} onChange={(e) => setRole(e.target.value)}>
          <option value="viewer">Viewer</option>
          <option value="creator">Creator</option>
          {owner && <option value="manager">Manager</option>}
        </select>
      </Field>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8, marginTop: 12 }}>
        <button className="btn" type="button" onClick={() => close(null)}>
          Cancel
        </button>
        <button className="btn primary" type="button" disabled={busy} onClick={() => void send()}>
          Make links
        </button>
      </div>
    </>
  );
}
