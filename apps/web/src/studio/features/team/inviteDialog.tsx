// Invite to Studio (admins): one or more emails and, if wanted, a project and role. An invite gives no credits:
// credits belong to organizations (Task 5).
// The studio sends no email, so each invite is a private link to copy and send (WhatsApp, email...). The link is shown
// once: only its token's hash is kept, and New link (Studio accounts) replaces it.

import { useQuery } from '@tanstack/react-query';
import { useState } from 'react';
import { api } from '../../../common/api';
import { Field } from '../../../common/components/AuthForm';
import { DialogHead, openDialog } from '../../../common/components/Dialog';
import { Icon } from '../../../common/components/Icon/Icon';
import { shareLink } from '../../links';
import s from './team.module.css';

type Made = { id: number; email: string; token: string; renewed?: boolean };
const EMAIL = /[^\s,;<>()"']+@[^\s,;<>()"']+\.[^\s,;<>()"']+/g;

/** The private link of an invite: the studio's public address, /join, and the token after # (never sent to a server
 *  in an address). */
export const inviteLink = (token: string, publicUrl?: string) =>
  shareLink('/join', publicUrl) + '#' + encodeURIComponent(token);

export const inviteMessage = (link: string, days: number) =>
  `You're invited to Scene.ai Studio. Open this link to make your account (it works once, for ${days} days): ${link}`;

/** Resolves true when any invite was made. */
export function inviteDialog({
  publicUrl,
  email = '',
  projectId,
  role = 'viewer',
}: {
  publicUrl?: string;
  email?: string;
  projectId?: number;
  role?: string;
}) {
  return openDialog<boolean>(
    (close) => <Invite publicUrl={publicUrl} email={email} projectId={projectId} role={role} close={close} />,
    { label: 'Invite to Studio' },
  ).then((made) => !!made);
}

function Invite({
  publicUrl,
  email,
  projectId,
  role,
  close,
}: {
  publicUrl?: string;
  email: string;
  projectId?: number;
  role: string;
  close: (made?: boolean | null) => void;
}) {
  const projects = useQuery({
    queryKey: ['team', 'projects'],
    queryFn: () => api<{ projects: { id: number; name: string; role: string }[] }>('/api/team/projects'),
  }).data?.projects;
  const [emails, setEmails] = useState(email);
  const [project, setProject] = useState(projectId ? String(projectId) : '');
  const [given, setGiven] = useState(role);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [made, setMade] = useState<{ invites: Made[]; days: number } | null>(null);
  const owner = projects?.find((p) => String(p.id) === project)?.role === 'owner';

  const send = async () => {
    const list = (emails.match(EMAIL) || []).map((e) => e.toLowerCase());
    EMAIL.lastIndex = 0;
    if (!list.length) return setError('Type at least one email address.');
    setBusy(true);
    setError('');
    try {
      setMade(
        await api<{ invites: Made[]; days: number }>('/api/team/invites', {
          method: 'POST',
          json: {
            emails: list,
            ...(project ? { project_id: Number(project), role: given } : {}),
          },
        }),
      );
    } catch (e) {
      setError((e as Error).message);
    }
    setBusy(false);
  };

  if (made) {
    return (
      <>
        <DialogHead title="Send these links" onClose={() => close(true)} />
        <p className="muted small">
          {`Studio can't send email: copy each link and send it yourself, by WhatsApp or email. Each works once, for ${made.days} days, and is shown only now.`}
        </p>
        <div className={s.links}>
          {made.invites.map((i) => (
            <LinkRow key={i.id} invite={i} link={inviteLink(i.token, publicUrl)} days={made.days} />
          ))}
        </div>
        <div className={s.buttons}>
          <button className="btn primary" type="button" onClick={() => close(true)}>
            Done
          </button>
        </div>
      </>
    );
  }

  return (
    <>
      <DialogHead title="Invite to Studio" onClose={() => close(false)} />
      <p className="muted small">
        Studio can't send email. Each invite is a private link you copy and send. The person makes their account with
        it, even while sign-up is closed. It gives no credits: they create or join an organization to make things.
      </p>
      <div className={s.form}>
        <Field label="Email address(es)">
          <textarea
            rows={2}
            value={emails}
            placeholder="sam@example.com, alex@example.com"
            onChange={(e) => setEmails(e.target.value)}
            autoFocus
          />
        </Field>
        <div className={s.pair}>
          <Field label="Project (optional)">
            <select value={project} onChange={(e) => setProject(e.target.value)}>
              <option value="">None</option>
              {(projects ?? []).map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Role">
            <select value={given} disabled={!project} onChange={(e) => setGiven(e.target.value)}>
              <option value="viewer">Viewer</option>
              <option value="creator">Creator</option>
              {owner && <option value="manager">Manager</option>}
            </select>
          </Field>
        </div>
      </div>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <div className={s.buttons}>
        <button className="btn" type="button" onClick={() => close(false)}>
          Cancel
        </button>
        <button className="btn primary" type="button" disabled={busy} onClick={() => void send()}>
          Make links
        </button>
      </div>
    </>
  );
}

/** One invite's link: shown in a field to select, with Copy link and Copy message. */
export function LinkRow({ invite, link, days }: { invite: { email: string }; link: string; days: number }) {
  const [said, setSaid] = useState('');
  const copy = async (text: string, what: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setSaid(what + ' copied');
    } catch {
      setSaid('Select the link and copy it');
    }
  };
  return (
    <div className={s.linkRow}>
      <b>{invite.email}</b>
      <input
        type="text"
        readOnly
        value={link}
        aria-label={'Invite link for ' + invite.email}
        onFocus={(e) => e.currentTarget.select()}
      />
      <div className={s.linkButtons}>
        <button className="btn small" type="button" onClick={() => void copy(link, 'Link')}>
          <Icon name="copy" />
          Copy link
        </button>
        <button
          className="btn small quiet"
          type="button"
          onClick={() => void copy(inviteMessage(link, days), 'Message')}
        >
          Copy message
        </button>
        <span className="muted small" aria-live="polite">
          {said}
        </span>
      </div>
    </div>
  );
}
