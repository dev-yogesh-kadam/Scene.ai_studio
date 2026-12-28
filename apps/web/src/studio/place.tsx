// A project's places by their ids. A project's pages show its id and its module's, like
// /canvas/PRJ7fK2mQ9xLt4wA/module/MODa83JdpQ0zR1cX: a link that names one place, for every tab and anyone it is sent to.
// The page is the first part (/canvas), the ids the rest. Before the page opens, the id is looked up (/api/refs/{ref});
// with no id in the address, the page opens on the project worked in last.

import { useQuery } from '@tanstack/react-query';
import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from 'react';
import { Link, Navigate, useLocation } from 'react-router';
import { ApiError, api } from '../common/api';
import { EmptyState, Skeleton } from '../common/components/States';
import { tabTitle } from '../common/format';
import { prefs } from '../common/prefs';
import g from './place.module.css';
import { OLDER, chooseOrg } from './orgs';
import { useSession } from './session';
import { userPrefs } from './userPrefs';

export const here = (path = window.location.pathname) => path.replace(/\/+$/, '') || '/';

/** The page part of an address: /canvas for /canvas/PRJ.../module/MOD... */
export const pageOf = (path?: string) => '/' + (here(path).split('/')[1] || '');

/** {project, module}: the ids the address names ('' for none). */
export function placeIds(path?: string) {
  const parts = here(path).split('/');
  return { project: parts[2] || '', module: parts[3] === 'module' ? parts[4] || '' : '' };
}

type Row = { ref?: string; parent_ref?: string | null };

/** The address of `to` (/canvas, /project, /analytics) for a project, or a module of one. `p` is a project row
 *  ({ref, parent_ref}) or a module of a project's page with its project's ref; the project's own canvas has no module
 *  part. */
export function placePath(to: string, p: Row | null | undefined, projectRef = '') {
  if (!p || !p.ref) return to;
  const top = p.parent_ref || projectRef || p.ref;
  const module = to === '/canvas' && p.ref !== top;
  return to + '/' + top + (module ? '/module/' + p.ref : '');
}

/** The project or module worked in last (0 = all work), kept in this browser. */
export const lastPlace = () => userPrefs.studio().project || 0;

const PlaceContext = createContext(0);

/** The id of the project or module the address names, or the one worked in last (0 = all work). */
export const usePlaceId = () => useContext(PlaceContext);

/** Looks up the place the address names before drawing the page. Until it is known: a quiet loading state. Not found
 *  (a wrong link, a deleted project, or one the user is not in, which the server answers alike): Access required.
 *  The server out of reach: Couldn't open, with Try again. A session that ended goes to sign-in (session.tsx), which
 *  comes back to this address. */
export function PlaceGate({ children }: { children: ReactNode }) {
  const location = useLocation();
  const { user } = useSession();
  const ids = placeIds(location.pathname);
  const ref = ids.module || ids.project;
  const inProject = ids.module ? ids.project : ''; // a module's link names its project too: they must belong together
  const found = useQuery({
    queryKey: ['ref', ref, inProject],
    queryFn: () =>
      api<{ id: number; kind?: string; parent_ref?: string | null; org: { ref: string; name: string } | null }>(
        '/api/refs/' + encodeURIComponent(ref) + (inProject ? '?project=' + encodeURIComponent(inProject) : ''),
      ),
    enabled: !!ref,
    staleTime: Infinity, // a place found stays found; a failed look is asked again (live.ts, on library_changed)
    gcTime: 60_000,
    retry: false,
  });
  // a link to a project elsewhere opens it and switches what the page shows to its organization (only a view)
  const orgOf = found.data && !found.isError ? (found.data.org ? found.data.org.ref : OLDER) : '';
  useEffect(() => {
    if (orgOf) chooseOrg(user.id, orgOf);
  }, [orgOf, user.id]);
  if (!ref) return <PlaceContext.Provider value={lastPlace()}>{children}</PlaceContext.Provider>;
  if (found.data && !found.isError && found.data.kind === 'assets' && found.data.parent_ref) {
    // a project's Assets is its own page, never a canvas (a link to it from elsewhere opens that page)
    return <Navigate to={'/project/' + found.data.parent_ref + '/assets'} replace />;
  }
  if (found.data && !found.isError) {
    userPrefs.setStudio({ project: found.data.id }); // remembered as the one worked in last
    return (
      <PlaceContext.Provider value={found.data.id} key={found.data.id}>
        {children}
      </PlaceContext.Provider>
    );
  }
  if (found.isError) {
    const status = found.error instanceof ApiError ? found.error.status : 0;
    if (status === 404 || status === 403)
      return <AccessRequired asked={ref} send={{ ref, project: ids.module ? ids.project : '' }} />;
    return <CouldNotOpen retry={() => void found.refetch()} busy={found.isFetching} />;
  }
  return (
    <div className={g.gate} aria-busy="true">
      <div className={g.loading}>
        <Skeleton count={3} shape="line" />
      </div>
    </div>
  );
}

/** A heading that takes the focus when its state appears, and names the browser tab. */
export function useHeading(title: string) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    tabTitle(title);
    heading.current?.focus();
  }, [title]);
  return heading;
}

/** Kept in this browser, never asked of the server: that this person asked for this link. A server answer like "you
 *  already asked" would tell that the link is real. */
const askedKey = (userId: number, ref: string) => `scene.asked.${userId}.${ref}`;
const SENT_WORDS = {
  project: "Request sent. If this link is right, the project's owner will see it.",
  video: "Request sent. If this link is right, the video's owner will see it.",
};
const ABOUT_WORDS = {
  project: '. This link may be wrong, or you may not have access to this project.',
  video: '. This link may be wrong, or you may not have access to this video.',
};

/** What someone sees at a link to a place, or a video, they can't open. It never says whether it exists, nor its name.
 *  They can ask for access, with a short note; the answer is the same whatever the link names. `asked`: what the
 *  link names (kept in this browser once asked), `send`: what the request names (a place's ref, or a video's item). */
export function AccessRequired({
  asked: ref,
  send: body,
  about = 'project',
}: {
  asked: string;
  send: Record<string, string>;
  about?: 'project' | 'video';
}) {
  const { user, signOut } = useSession();
  const heading = useHeading('Access required');
  const [asked, setAsked] = useState(() => prefs.get(askedKey(user.id, ref)) === '1');
  const [writing, setWriting] = useState(false);
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const box = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    if (writing) box.current?.focus();
  }, [writing]);
  const send = async () => {
    setBusy(true);
    setError('');
    try {
      await api('/api/access-requests', {
        method: 'POST',
        json: { ...body, note: note.trim() },
      });
      prefs.set(askedKey(user.id, ref), '1');
      setAsked(true);
      setWriting(false);
    } catch (e) {
      setError((e as Error).message);
    }
    setBusy(false);
  };
  return (
    <div className={g.gate}>
      <div className={g.card}>
        <EmptyState icon="shield">
          <h1 ref={heading} tabIndex={-1} className={g.title}>
            Access required
          </h1>
          <p className={g.text}>
            {"You're signed in as "}
            <b className={g.email}>{user.email}</b>
            {ABOUT_WORDS[about]}
          </p>
          {asked && (
            <p className={g.sent} role="status">
              {SENT_WORDS[about]}
            </p>
          )}
          {writing && (
            <div className={g.ask}>
              <label className="label" htmlFor="access-note">
                Note for the owner (optional)
              </label>
              <textarea
                ref={box}
                id="access-note"
                rows={3}
                maxLength={200}
                value={note}
                placeholder="Who you are, and why you need it"
                onChange={(e) => setNote(e.target.value)}
              />
              <span className="muted small">{`${note.length}/200`}</span>
            </div>
          )}
          {error && (
            <p className="error" role="alert">
              {error}
            </p>
          )}
          <div className={g.buttons}>
            {!asked &&
              (writing ? (
                <button className="btn primary" type="button" disabled={busy} onClick={() => void send()}>
                  Send request
                </button>
              ) : (
                <button className="btn primary" type="button" onClick={() => setWriting(true)}>
                  Request access
                </button>
              ))}
            <button className="btn" type="button" onClick={() => void signOut({ stay: true })}>
              Switch account
            </button>
            <Link className="btn" to="/projects">
              All projects
            </Link>
          </div>
        </EmptyState>
      </div>
    </div>
  );
}

/** The studio could not be asked (offline, too many requests, a server error): nothing is known about the link. */
export function CouldNotOpen({
  retry,
  busy,
  what = 'canvas',
}: {
  retry: () => void;
  busy: boolean;
  what?: 'canvas' | 'video';
}) {
  const heading = useHeading(`Couldn't open this ${what}`);
  return (
    <div className={g.gate}>
      <div className={g.card}>
        <EmptyState icon="retry">
          <h1 ref={heading} tabIndex={-1} className={g.title}>
            {`Couldn't open this ${what}`}
          </h1>
          <p className={g.text} role="alert">
            The studio didn't answer. Check your connection, then try again.
          </p>
          <div className={g.buttons}>
            <button className="btn primary" type="button" onClick={retry} disabled={busy}>
              Try again
            </button>
            <Link className="btn" to="/projects">
              All projects
            </Link>
          </div>
        </EmptyState>
      </div>
    </div>
  );
}
