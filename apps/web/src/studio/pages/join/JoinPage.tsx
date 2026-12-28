// Joining from an invite (/join#<token>): who invited you, for which email and projects. With no account for that email:
// a name and a password make it. With one: sign in to it, then Accept. Signed in with another email: Switch account.
// The token is in this page's memory only (inviteToken.ts) and goes to the studio in a POST body.

import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { Link } from 'react-router';
import type { AuthInfo, Me } from '@scene/shared/types/api';
import { ApiError, api } from '../../../common/api';
import { AuthForm, Field, type AuthMode } from '../../../common/components/AuthForm';
import { EmptyState, Skeleton } from '../../../common/components/States';
import { tabTitle } from '../../../common/format';
import { inviteToken, lastJoined, setJoined } from '../../inviteToken';
import { chooseOrg } from '../../orgs';
import { LANDING } from '../../pages';
import { useSession } from '../../session';
import g from '../../place.module.css';

type Look = {
  email: string;
  has_account: boolean;
  invited_by: string;
  projects: { name: string; role: string }[];
  /** An invite to an organization: its name and the role there (migration 0039). */
  organization?: { name: string; role: string };
};
type Joined = { organization?: { ref: string; name: string } | null };
const ORG_ROLE: Record<string, string> = { admin: 'an Admin', member: 'a Member' };
const invitedTo = (look: Look, studio = false) =>
  `${look.invited_by} invited you` +
  (look.organization ? ` to ${look.organization.name}` : studio ? ' to Scene.ai Studio' : '');
type Added = { name: string; role: string; project_id: number }[];
const GONE = "This invite doesn't work any more. Ask for a new one.";
const ROLE: Record<string, string> = { viewer: 'Viewer', creator: 'Creator', manager: 'Manager' };

function useLook() {
  const token = inviteToken();
  return useQuery({
    queryKey: ['invite', token],
    queryFn: () => api<Look>('/api/invites/look', { method: 'POST', json: { token } }),
    enabled: !!token,
    retry: false,
    staleTime: Infinity,
  });
}

function Frame({ title, children }: { title: string; children: ReactNode }) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    tabTitle(title);
    heading.current?.focus();
  }, [title]);
  return (
    <div className={g.gate}>
      <div className={g.card}>
        <EmptyState icon="addperson">
          <h1 ref={heading} tabIndex={-1} className={g.title}>
            {title}
          </h1>
          {children}
        </EmptyState>
      </div>
    </div>
  );
}

function Places({ look }: { look: Look }) {
  const org = look.organization ? (
    <p className={g.text}>
      {'You will join '}
      <b>{look.organization.name}</b>
      {` as ${ORG_ROLE[look.organization.role] ?? look.organization.role}.`}
    </p>
  ) : null;
  if (!look.projects.length) return org;
  return (
    <>
      {org}
      <p className={g.text}>
        {'You will be added to '}
        {look.projects.map((p, i) => (
          <span key={p.name + i}>
            {i ? ', ' : ''}
            <b>{p.name}</b>
            {` as ${ROLE[p.role] ?? p.role}`}
          </span>
        ))}
        .
      </p>
    </>
  );
}

function Done({ added, skipped }: { added: Added; skipped: string[] }) {
  return (
    <Frame title="You're in">
      <p className={g.text}>
        {added.length
          ? `Added to ${added.map((a) => `${a.name} as ${ROLE[a.role] ?? a.role}`).join(', ')}.`
          : 'Your account is ready.'}
      </p>
      {skipped.length > 0 && (
        <p className={g.text} role="note">
          {`Not added to ${skipped.join(', ')}: the person who invited you can't share ${skipped.length === 1 ? 'it' : 'them'} any more. Ask them.`}
        </p>
      )}
      <div className={g.buttons}>
        {/* after joining: Home, where sign-in lands too (Task 25) */}
        <Link className="btn primary" to={LANDING}>
          Go to Home
        </Link>
        <Link className="btn" to="/projects">
          All projects
        </Link>
      </div>
    </Frame>
  );
}

/** Signed out: join (a new account) or sign in to the account that is there. */
export function JoinSignedOut({ onSignedIn }: { onSignedIn: (user: Me) => void }) {
  const look = useLook();
  const auth = useQuery({
    queryKey: ['auth-state'],
    queryFn: () => api<{ invite_required?: boolean }>('/api/auth/state'),
    staleTime: 60_000,
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [mode, setMode] = useState<AuthMode>('login');
  if (!inviteToken() || look.isError) return <Frame title="Invite">{<p className={g.text}>{GONE}</p>}</Frame>;
  if (!look.data)
    return (
      <div className={g.gate} aria-busy="true">
        <div className={g.loading}>
          <Skeleton count={3} shape="line" />
        </div>
      </div>
    );
  const found = look.data;
  const join = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    setBusy(true);
    setError('');
    try {
      const user = await api<Me & Joined & { added: Added; skipped: string[] }>('/api/invites/join', {
        method: 'POST',
        json: {
          token: inviteToken(),
          name: String(form.get('name') ?? ''),
          password: String(form.get('password') ?? ''),
          invite: String(form.get('invite') ?? ''),
        },
      });
      setJoined({ added: user.added, skipped: user.skipped });
      if (user.organization) chooseOrg(user.id, user.organization.ref); // the page shows the organization joined
      onSignedIn(user);
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  };
  if (found.has_account) {
    // An account is there for this email: sign in to it, and the page (signed in) offers Accept.
    const info: AuthInfo = { first_run: false, signup_open: false };
    return (
      <Frame title={invitedTo(found)}>
        <p className={g.text}>
          {'There is already an account for '}
          <b className={g.email}>{found.email}</b>
          {'. Sign in to it to accept.'}
        </p>
        <Places look={found} />
        <div className={g.ask}>
          <AuthForm
            mode={mode}
            onMode={setMode}
            info={info}
            onSignedIn={onSignedIn}
            copy={{ title: 'Sign in', sub: '' }}
          />
        </div>
      </Frame>
    );
  }
  return (
    <Frame title={invitedTo(found, true)}>
      <p className={g.text}>
        {'Make your account for '}
        <b className={g.email}>{found.email}</b>.
      </p>
      <Places look={found} />
      <form className={g.ask} onSubmit={(e) => void join(e)}>
        <Field label="Email">
          <input type="email" value={found.email} readOnly aria-readonly="true" />
        </Field>
        <Field label="Name">
          <input name="name" type="text" autoComplete="name" placeholder="Your name" />
        </Field>
        <Field label="Password">
          <input
            name="password"
            type="password"
            required
            minLength={8}
            autoComplete="new-password"
            placeholder="At least 8 characters"
          />
        </Field>
        {/* an organization's invite makes an account as a sign-up does: with the Studio's code, when it asks for one */}
        {found.organization && auth.data?.invite_required && (
          <Field label="Sign-up code">
            <input name="invite" type="text" required autoComplete="off" />
          </Field>
        )}
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        <button className="btn primary" type="submit" disabled={busy}>
          Join
        </button>
      </form>
    </Frame>
  );
}

/** Signed in: what joining did, or Accept (the invite's email), or Switch account (another email). */
export default function JoinPage() {
  const joined = lastJoined();
  const look = useLook();
  const [accepted, setAccepted] = useState<{ added: Added; skipped: string[] } | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const me = useSession();
  const client = useQueryClient();
  if (joined) return <Done added={joined.added} skipped={joined.skipped} />;
  if (accepted) return <Done added={accepted.added} skipped={accepted.skipped} />;
  if (!inviteToken() || look.isError) return <Frame title="Invite">{<p className={g.text}>{GONE}</p>}</Frame>;
  if (!look.data)
    return (
      <div className={g.gate} aria-busy="true">
        <div className={g.loading}>
          <Skeleton count={3} shape="line" />
        </div>
      </div>
    );
  const found = look.data;
  const accept = async () => {
    setBusy(true);
    setError('');
    try {
      const done = await api<Joined & { added: Added; skipped: string[] }>('/api/invites/accept', {
        method: 'POST',
        json: { token: inviteToken() },
      });
      if (done.organization) {
        chooseOrg(me.user.id, done.organization.ref);
        void client.invalidateQueries({ queryKey: ['orgs'] });
      }
      setJoined(null);
      setAccepted(done);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : String(err));
    }
    setBusy(false);
  };
  if (me.user.email.toLowerCase() !== found.email) {
    return (
      <Frame title="Another account">
        <p className={g.text}>
          {'This invite is for '}
          <b className={g.email}>{found.email}</b>
          {". You're signed in as "}
          <b className={g.email}>{me.user.email}</b>.
        </p>
        <div className={g.buttons}>
          <button className="btn primary" type="button" onClick={() => void me.signOut({ stay: true })}>
            Switch account
          </button>
          <Link className="btn" to="/projects">
            All projects
          </Link>
        </div>
      </Frame>
    );
  }
  return (
    <Frame title={invitedTo(found)}>
      <Places look={found} />
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <div className={g.buttons}>
        <button className="btn primary" type="button" disabled={busy} onClick={() => void accept()}>
          Accept invite
        </button>
      </div>
    </Frame>
  );
}
