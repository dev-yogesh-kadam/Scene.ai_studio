// An invite's link to copy (LinkRow), and the share dialog's invite to the project's organization for someone with no
// account (Task 35, fix 17: Studio invites left Studio for the admin console's Users). An invite gives no credits:
// credits belong to organizations (Task 5). The studio sends no email, so each invite is a private link to copy and
// send (WhatsApp, email...). The link is shown once: only its token's hash is kept.

import { useState } from 'react';
import { api } from '../../../common/api';
import { DialogHead, openDialog } from '../../../common/components/Dialog';
import { Icon } from '../../../common/components/Icon/Icon';
import { shareLink } from '../../links';
import s from './team.module.css';

type Made = { id: number; email: string; token: string; renewed?: boolean };

/** The private link of an invite: the studio's public address, /join, and the token after # (never sent to a server
 *  in an address). */
export const inviteLink = (token: string, publicUrl?: string) =>
  shareLink('/join', publicUrl) + '#' + encodeURIComponent(token);

export const inviteMessage = (link: string, days: number) =>
  `You're invited to Scene.ai Studio. Open this link to make your account (it works once, for ${days} days): ${link}`;

/** The share dialog's "No account yet: invite" for a Studio admin (Task 35, fix 17): an invite to the project's
 *  organization (POST /api/orgs/{ref}/invites, Tasks 32 and 33B) with this project and role, made at once; its link is
 *  shown once to copy. A Viewer of the project joins the organization as a Viewer, anyone else as a Creator. Studio
 *  invites (no organization) are made in the admin console's Users. Resolves true when the invite was made. */
export function orgInviteDialog({
  orgRef,
  orgName,
  email,
  projectId,
  role = 'viewer',
  publicUrl,
}: {
  orgRef: string;
  orgName: string;
  email: string;
  projectId: number;
  role?: string;
  publicUrl?: string;
}) {
  return openDialog<boolean>(
    (close) => (
      <OrgInvite
        orgRef={orgRef}
        orgName={orgName}
        email={email}
        projectId={projectId}
        role={role}
        publicUrl={publicUrl}
        close={close}
      />
    ),
    { label: 'Invite to ' + orgName },
  ).then((made) => !!made);
}

function OrgInvite({
  orgRef,
  orgName,
  email,
  projectId,
  role,
  publicUrl,
  close,
}: {
  orgRef: string;
  orgName: string;
  email: string;
  projectId: number;
  role: string;
  publicUrl?: string;
  close: (made?: boolean | null) => void;
}) {
  const [made, setMade] = useState<{ invites: Made[]; days: number } | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const send = async () => {
    setBusy(true);
    setError('');
    try {
      setMade(
        await api<{ invites: Made[]; days: number }>(`/api/orgs/${orgRef}/invites`, {
          method: 'POST',
          json: {
            emails: [email],
            role: role === 'viewer' ? 'viewer' : 'member',
            project_id: projectId,
            project_role: role,
          },
        }),
      );
    } catch (e) {
      setError((e as Error).message);
    }
    setBusy(false);
  };
  if (made)
    return (
      <>
        <DialogHead title="Send this link" onClose={() => close(true)} />
        <p className="muted small">
          {`Studio can't send email: copy the link and send it yourself. It works once, for ${made.days} days, and is shown only now.`}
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
  return (
    <>
      <DialogHead title={'Invite to ' + orgName} onClose={() => close(false)} />
      <p className="muted small">
        {`${email} joins ${orgName} as ${role === 'viewer' ? 'a Viewer' : 'a Creator'} and this project as ${
          role === 'manager' ? 'a Manager' : role === 'creator' ? 'a Creator' : 'a Viewer'
        }. Studio can't send email: you copy the invite link and send it. It gives no credits.`}
      </p>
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
          Make invite link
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
