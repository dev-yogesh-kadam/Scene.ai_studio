// Organizations' screens and windows (orgs.tsx has what every page needs): the screen for someone in no organization,
// New organization, Quick creations, an older project's notice and the window to move it into an organization. Loaded
// only by the pages that show them, and by the switcher's New organization when it is clicked.

import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router';
import { api } from '../common/api';
import { Field } from '../common/components/AuthForm';
import { DialogHead, openDialog } from '../common/components/Dialog';
import { Icon } from '../common/components/Icon/Icon';
import { ErrorBanner, Skeleton } from '../common/components/States';
import { classesOf } from '../common/cx';
import css0 from '../common/components/Shared2.module.css';
import css1 from '../common/components/Shared3.module.css';
import { ORGS, OLDER_WORDS, chooseOrg, useCurrentOrg, useOrgList, type Org } from './orgs';
import s from './orgs.module.css';
import { useSession } from './session';
const css = classesOf(css0, css1);

/** Open the person's Quick creations canvas in an organization (made on first use). */
export async function openQuick(navigate: (to: string) => unknown, ref?: string) {
  if (!ref) return;
  const made = await api<{ id: number; ref: string; name: string }>(`/api/orgs/${ref}/quick`, { method: 'POST' });
  void navigate('/canvas/' + made.ref);
}

// ---------------------------------------------------------------- someone in no organization

/** Home, Projects and Create for someone in no organization: make one, or join one with the link they were sent. What
 *  was shared with them, shared videos and their settings still open. */
export function NoOrgScreen() {
  const navigate = useNavigate();
  const { user } = useSession();
  const [joining, setJoining] = useState(false);
  const [link, setLink] = useState('');
  const [error, setError] = useState('');
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus(), []);
  const join = () => setError(openInvite(link));
  return (
    <section className={s.none} aria-labelledby="no-org-title" data-testid="no-org">
      <h1 id="no-org-title" ref={heading} tabIndex={-1}>
        Make things in an organization
      </h1>
      <p className="muted">
        Projects, generations and the agent all happen in an organization. Make one for your team, or join one with the
        invite link someone sent you. What was shared with you, shared videos and your settings still open.
      </p>
      <div className={s.choices}>
        <button
          type="button"
          className="btn primary"
          onClick={() => void newOrgDialog(user.id).then((made) => made && navigate('/projects'))}
        >
          <Icon name="plus" />
          Create an organization
        </button>
        <button type="button" className="btn" aria-expanded={joining} onClick={() => setJoining((j) => !j)}>
          <Icon name="attachment" />
          Join with an invite link
        </button>
      </div>
      {joining && (
        <form
          className={s.joinForm}
          onSubmit={(e) => {
            e.preventDefault();
            join();
          }}
        >
          <Field label="Invite link">
            <input
              type="url"
              autoFocus
              value={link}
              placeholder="https://…/join#…"
              onChange={(e) => {
                setLink(e.target.value);
                setError('');
              }}
            />
          </Field>
          <p className="error notice" role={error ? 'alert' : undefined}>
            {error}
          </p>
          <button className="btn" type="submit">
            Open the invite
          </button>
        </form>
      )}
    </section>
  );
}

/** Go to the invite a pasted link names (/join#<token>): '' when it goes, else what is wrong with the link. */
function openInvite(link: string) {
  const token = link.trim().split('#')[1] || '';
  if (!/\/join#/.test(link) || !token) return 'Paste the whole invite link: it has /join# in it.';
  window.location.assign('/join#' + token);
  return '';
}

/** Join with an invite link, as a window (Home's and All projects' Welcome, Task 25): the same check as above. */
export function joinDialog() {
  return openDialog<boolean>((close) => <JoinForm close={close} />, { size: 's' });
}

function JoinForm({ close }: { close: (done?: boolean | null) => void }) {
  const [link, setLink] = useState('');
  const [error, setError] = useState('');
  return (
    <form
      method="dialog"
      onSubmit={(e) => {
        e.preventDefault();
        const wrong = openInvite(link);
        setError(wrong);
        if (!wrong) close(true);
      }}
    >
      <DialogHead title="Join with an invite link" onClose={() => close()} />
      <p className="muted">Paste the link someone in the organization sent you.</p>
      <Field label="Invite link">
        <input
          type="url"
          autoFocus
          value={link}
          placeholder="https://…/join#…"
          onChange={(e) => {
            setLink(e.target.value);
            setError('');
          }}
        />
      </Field>
      <p className="error notice" role={error ? 'alert' : undefined}>
        {error}
      </p>
      <div className={css('dialog-buttons')}>
        <button className="btn" type="button" onClick={() => close()}>
          Cancel
        </button>
        <button className="btn primary" type="submit" disabled={!link.trim()}>
          Open the invite
        </button>
      </div>
    </form>
  );
}

/** What Home, Projects and Create show before the organizations are known, if they can't be had, or in none: else
 *  null, and the page goes on. */
export function OrgGate() {
  const shown = useCurrentOrg();
  if (shown.loading)
    return (
      <div aria-busy="true">
        <Skeleton count={3} shape="line" />
      </div>
    );
  if (shown.error) return <ErrorBanner error={shown.error} onRetry={shown.retry} />;
  if (shown.none) return <NoOrgScreen />;
  return null;
}

// ---------------------------------------------------------------- making one

/** A window over the page (outside the signed-in tree: it is told whose it is). */
export function newOrgDialog(userId: number) {
  return openDialog<Org>((close) => <NewOrgForm close={close} userId={userId} />, { size: 's' });
}

function NewOrgForm({ close, userId }: { close: (org?: Org | null) => void; userId: number }) {
  const client = useQueryClient();
  const [name, setName] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  return (
    <form
      method="dialog"
      onSubmit={(e) => {
        e.preventDefault();
        setBusy(true);
        api<Org>('/api/orgs', { method: 'POST', json: { name } }).then(
          async (made) => {
            await client.invalidateQueries({ queryKey: ORGS });
            chooseOrg(userId, made.ref);
            close(made);
          },
          (err: Error) => {
            setError(err.message);
            setBusy(false);
          },
        );
      }}
    >
      <DialogHead title="New organization" onClose={() => close()} />
      <p className="muted">
        An organization holds your team&apos;s projects. You&apos;ll be its Owner and can invite people from its
        settings. It starts with no credits: a Studio admin adds them.
      </p>
      <Field label="Name">
        <input type="text" autoFocus maxLength={60} required value={name} onChange={(e) => setName(e.target.value)} />
      </Field>
      <p className="error notice" role={error ? 'alert' : undefined}>
        {error}
      </p>
      <div className={css('dialog-buttons')}>
        <button className="btn" type="button" disabled={busy} onClick={() => close()}>
          Cancel
        </button>
        <button className="btn primary" type="submit" disabled={busy || !name.trim()}>
          Create organization
        </button>
      </div>
    </form>
  );
}

// ---------------------------------------------------------------- an older project

/** On an older project's page and canvas: it opens, but makes nothing until its owner moves it. */
export function OlderNotice({ project, mayMove }: { project: { id: number; name: string }; mayMove: boolean }) {
  const client = useQueryClient();
  const { user } = useSession();
  const orgs = useOrgList().data?.orgs ?? [];
  return (
    <div className={s.older} role="note" data-testid="older-notice">
      <span>{OLDER_WORDS}</span>
      {mayMove ? (
        <button
          type="button"
          className="btn small"
          onClick={() =>
            void moveDialog(project, user.id, orgs).then((moved) => {
              if (moved) void client.invalidateQueries();
            })
          }
        >
          Move to an organization
        </button>
      ) : (
        <span className="muted">Its owner can move it.</span>
      )}
    </div>
  );
}

type MovePreview = {
  organization: { ref: string; name: string };
  losing: { user_id: number; name: string; email: string; role: string }[];
  running: string;
};

export function moveDialog(project: { id: number; name: string }, userId: number, orgs: Org[]) {
  return openDialog<boolean>((close) => <MoveForm project={project} close={close} userId={userId} orgs={orgs} />, {
    size: 'm',
  });
}

function MoveForm({
  project,
  close,
  userId,
  orgs,
}: {
  project: { id: number; name: string };
  close: (done?: boolean | null) => void;
  userId: number;
  orgs: Org[];
}) {
  const shown = { orgs };
  const user = { id: userId };
  const [ref, setRef] = useState('');
  const [failed, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const target = ref || shown.orgs[0]?.ref || '';
  const look = useQuery({
    queryKey: ['move', project.id, target],
    queryFn: () => api<MovePreview>(`/api/projects/${project.id}/move?org=${encodeURIComponent(target)}`),
    enabled: !!target,
    retry: false,
  });
  const preview = look.data ?? null;
  const error = failed || (look.error ? look.error.message : '');
  if (!shown.orgs.length)
    return (
      <div>
        <DialogHead title={`Move “${project.name}”`} onClose={() => close()} />
        <p>Make an organization first, or join one: the project moves into one you are in.</p>
        <div className={css('dialog-buttons')}>
          <button className="btn" type="button" onClick={() => close()}>
            Close
          </button>
        </div>
      </div>
    );
  return (
    <form
      method="dialog"
      onSubmit={(e) => {
        e.preventDefault();
        setBusy(true);
        api(`/api/projects/${project.id}/move`, { method: 'POST', json: { org: target } }).then(
          () => {
            chooseOrg(user.id, target);
            close(true);
          },
          (err: Error) => {
            setError(err.message);
            setBusy(false);
          },
        );
      }}
    >
      <DialogHead title={`Move “${project.name}” to an organization`} onClose={() => close()} />
      <Field label="Organization">
        <select value={target} onChange={(e) => setRef(e.target.value)}>
          {shown.orgs.map((o) => (
            <option key={o.ref} value={o.ref}>
              {o.name}
            </option>
          ))}
        </select>
      </Field>
      {!preview && !error && <Skeleton count={2} shape="line" />}
      {preview && (
        <div className={s.movePreview} aria-live="polite">
          <p>
            {preview.organization.name} will own the project. Its Owner and Admins can open it. What was charged before
            stays where it was. This can&apos;t be undone.
          </p>
          {preview.losing.length ? (
            <>
              <p>These people are not in {preview.organization.name}, so they become Viewers there:</p>
              <ul>
                {preview.losing.map((p) => (
                  <li key={p.user_id}>
                    {p.name}{' '}
                    <span className="muted">
                      · {p.email} · was {p.role}
                    </span>
                  </li>
                ))}
              </ul>
            </>
          ) : (
            <p className="muted">Nobody loses rights.</p>
          )}
          {preview.running && <p className="error notice">{preview.running}</p>}
        </div>
      )}
      <p className="error notice" role={error ? 'alert' : undefined}>
        {error}
      </p>
      <div className={css('dialog-buttons')}>
        <button className="btn" type="button" disabled={busy} onClick={() => close()}>
          Cancel
        </button>
        <button className="btn primary" type="submit" disabled={busy || !preview || !!preview.running}>
          Move project
        </button>
      </div>
    </form>
  );
}
