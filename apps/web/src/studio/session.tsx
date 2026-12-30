// The signed-in user, for every page: who they are, their credits (kept current by the live connection), and signing
// out. A 401 from any call (other than the sign-in's own) means the session ended: back to the sign-in page.

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { useNavigate } from 'react-router';
import type { Me } from '@scene/shared/types/api';
import { api, setOnUnauthorized } from '../common/api';
import { userPrefs } from './userPrefs';
import { IdleWatch } from './IdleWatch';
import { announceSignOut, awayNow, saveAll, signedOutAddress, watchesIdle, type SignOutReason } from './idle';

// The canvas savers' registry (Task 40A) and each tab's id and beat: loaded after the first load, when first needed.
const boards = () => import('./pages/canvas/boards');
const NOTHING = () => {};

/** Runs `start` from a module loaded later; the effect's cleanup stops it, even if it comes after. */
function startLater(load: () => Promise<() => () => void>) {
  let live = true;
  let stop: () => void = NOTHING;
  void load().then((start) => {
    if (live) stop = start();
  }, NOTHING);
  return () => {
    live = false;
    stop();
  };
}

export type Session = {
  user: Me;
  setUser: (update: (user: Me) => Me) => void;
  /** Signs out, then to the landing page; `stay`: sign-in comes up at this same address (Switch account at a link),
   *  and nothing of this user's is kept in the page for the next. */
  signOut: (options?: { stay?: boolean }) => Promise<void>;
};

const SessionContext = createContext<Session | null>(null);

export function useSession() {
  const session = useContext(SessionContext);
  if (!session) throw new Error('useSession() outside a signed-in page');
  return session;
}

export const useUser = () => useSession().user;

/** Whether Studio links this person to the admin console (Task 29 Fix 8): a Studio admin only, never in a read-only
 *  view. The server sends `console` only then; the role is checked here too, so a stale answer never shows the link. */
export const opensConsole = (user: Me) => !!user.console && user.role === 'admin' && !user.viewing;

/** Where an admin's browser finds the admin console, a site of its own: the address the studio was told, or its port
 *  on the host the studio was opened at. */
export function consoleAddress(user: Me) {
  return user.console?.url || `${location.protocol}//${location.hostname}:${user.console?.port}`;
}

/** Loads who is signed in, and draws `signedIn` for them or `signedOut` for no one. */
export function SessionGate({
  signedIn,
  signedOut,
}: {
  signedIn: ReactNode;
  signedOut: (onSignedIn: (user: Me) => void) => ReactNode;
}) {
  const [user, setUserState] = useState<Me | null | undefined>(undefined);
  const navigate = useNavigate();
  const client = useQueryClient();
  const leaving = useRef(false); // an idle sign-out is saving and keeping what it must before the page goes

  useEffect(() => {
    let live = true;
    api<Me>('/api/auth/me').then(
      (me) => live && setUserState(me),
      () => live && setUserState(null),
    );
    setOnUnauthorized((path) => {
      if (path.startsWith('/api/auth/') || leaving.current) return;
      // refused because this browser was away too long (the server's clock: a PC that slept): the idle sign-out
      if (awayNow()) window.dispatchEvent(new CustomEvent('scene:away'));
      else setUserState(null);
    });
    // The modules carried over from the classic studio say so with an event (their streamed calls).
    const signedOut = () => setUserState(null);
    window.addEventListener('scene:signed-out', signedOut);
    return () => {
      live = false;
      setOnUnauthorized(null);
      window.removeEventListener('scene:signed-out', signedOut);
    };
  }, []);

  // Signed in: canvas changes kept in this browser for anyone else, or older than 7 days, go (canvasCopy.ts). Not in an
  // admin's read-only view of someone (their own copies are not the viewed person's to delete).
  const signedInId = user && !user.viewing ? user.id : null;
  useEffect(() => {
    if (signedInId != null) void boards().then((b) => b.purgeCanvasCopies(signedInId), NOTHING);
  }, [signedInId]);
  // The canvas savers of this tab work for who is signed in only (a session ended any other way: a 401, another
  // user): any other user's stop, their changes kept in the browser.
  const boardsUser = user === undefined ? undefined : (user?.id ?? null);
  useEffect(() => {
    if (boardsUser !== undefined) void boards().then((b) => b.setBoardsUser(boardsUser), NOTHING);
  }, [boardsUser]);
  // this tab is open (typed text of a closed one goes to the next: tabs.ts)
  useEffect(() => startLater(() => import('./tabs').then((t) => () => t.startTabBeat())), []);
  // another tab signing out asks this one to save its canvas first
  useEffect(() => startLater(() => boards().then((b) => () => b.answerSaveRequests())), []);

  const setUser = useCallback((update: (user: Me) => Me) => setUserState((u) => (u ? update(u) : u)), []);
  const signOut = useCallback(
    async (options?: { stay?: boolean }) => {
      // Tried once first, in every tab: a canvas change not saved yet goes now, before its copy is deleted. Still not
      // saved: the user is asked, and Stay keeps them signed in (Task 40A).
      const [, go] = await Promise.all([
        saveAll(3000),
        import('./pages/canvas/saveEverywhere').then(
          ({ readyToSignOut }) =>
            readyToSignOut(() =>
              import('../common/components/Dialog').then(({ ask }) =>
                ask({
                  title: 'Canvas changes are not saved yet. Sign out anyway?',
                  confirm: 'Sign out',
                  cancel: 'Stay',
                }),
              ),
            ),
          // not loaded (offline): this tab's savers only, and the browser's own question
          () =>
            boards()
              .then(
                (b) => b.settleBoards(2500),
                () => false,
              )
              .then((unsaved) => !unsaved || window.confirm('Canvas changes are not saved yet. Sign out anyway?')),
        ),
      ]);
      if (!go) return;
      await boards().then((b) => b.closeAllBoards(), NOTHING); // nothing more is saved or kept from this tab
      announceSignOut('manual'); // every other Studio tab of this browser signs out too (idle.ts)
      await import('./typedText').then(
        (typed) => typed.purgeKeptText(), // a sign-out chosen keeps no typed text in this browser
        () => {},
      );
      await boards().then((b) => b.purgeCanvasCopies(), NOTHING); // nor canvas changes kept in it (canvasCopy.ts)
      await api('/api/auth/logout', { method: 'POST' }).catch(() => {}); // signed out either way
      if (options?.stay === true) {
        setUserState(null);
        setTimeout(() => client.clear()); // once the signed-in pages are gone, so none of them asks again
        return;
      }
      void navigate('/', { replace: true });
      setUserState(null);
    },
    [navigate, client],
  );
  // Signed out after being away (Task 36): what is being typed is kept in this browser to put back, every tab goes to
  // sign-in saying why, and signing in comes back to this page. Saves on their way are waited for first. The tab whose
  // time ran out ends the session; it does so a moment later, so the canvas's last saves (sent as its pages close)
  // still go with the session.
  const userRef = useRef(user);
  useEffect(() => {
    userRef.current = user;
    if (user) leaving.current = false;
  }, [user]);
  const signedOutBy = useCallback(
    async (reason: SignOutReason, fromOtherTab: boolean) => {
      const me = userRef.current;
      if (!me) return;
      userRef.current = null; // once: later 401s of the same moment find no one signed in
      if (reason !== 'idle') {
        // signed out in another tab (it asked this one to save first): this tab's canvas savers stop, their unsaved
        // changes kept in the browser
        await boards().then((b) => b.closeAllBoards({ keep: true }), NOTHING);
        setUserState(null); // sign-in comes up here
        return;
      }
      // the conversation's save on its way (sent shortly before the end, while the session held) is waited for; a 401
      // meanwhile doesn't take the page away first
      leaving.current = true;
      await saveAll();
      // nothing more is sent from this tab; unsaved canvas changes stay in the browser
      await boards().then((b) => b.closeAllBoards({ keep: true }), NOTHING);
      await import('./typedText').then(
        (typed) => typed.keepTypedText(me.id, location.pathname),
        () => {}, // not loaded: nothing kept
      );
      void navigate(signedOutAddress(me.idle_minutes || 120, location.pathname, location.search), { replace: true });
      setUserState(null);
      // nothing of this user's stays in the page for whoever signs in next; the sign-in page's own question stays
      setTimeout(() => client.removeQueries({ predicate: (q) => q.queryKey[0] !== 'auth-state' }));
      if (!fromOtherTab) setTimeout(() => void api('/api/auth/logout', { method: 'POST' }).catch(() => {}), 300);
    },
    [navigate, client],
  );
  useEffect(() => {
    const away = () => {
      announceSignOut('idle');
      void signedOutBy('idle', false);
    };
    window.addEventListener('scene:away', away);
    return () => window.removeEventListener('scene:away', away);
  }, [signedOutBy]);
  const session = useMemo(() => (user ? { user, setUser, signOut } : null), [user, setUser, signOut]);

  // The user's own choices (the agent's model and permission, the workflows used last...) before any page reads them.
  const [prefsOf, setPrefsOf] = useState<number | null>(null);
  const userId = user?.id ?? null;
  useEffect(() => {
    if (userId == null) return;
    let live = true;
    void userPrefs.load().then(() => live && setPrefsOf(userId));
    return () => {
      live = false;
    };
  }, [userId]);

  if (user === undefined) return null; // not known yet: nothing, as the classic page drew nothing
  if (!session) return <>{signedOut((me) => setUserState(me))}</>;
  if (prefsOf !== session.user.id) return null;
  return (
    <SessionContext.Provider value={session}>
      {signedIn}
      {watchesIdle(session.user) && <IdleWatch key={session.user.id} user={session.user} onSignOut={signedOutBy} />}
    </SessionContext.Provider>
  );
}
