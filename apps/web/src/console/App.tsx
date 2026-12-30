// The admin console: a site of its own beside the studio, on its own port, with its own sign-in (email, password, and
// the second step when it is on). Only an admin (or a staff role) can sign in. One section per address.

import { Suspense, lazy, useCallback, useEffect, useState } from 'react';
import { BrowserRouter } from 'react-router';
import { api, setOnUnauthorized } from '../common/api';
import { LinkClicks } from '../common/LinkClicks';
import { ConsoleShell } from './ConsoleShell';
import { Failsafe } from './Failsafe';
import { FIRST, part, sectionAt } from './sectionList';
import type { ConsoleUser } from './sections/shared/consoleContext';

// Loaded when needed (Task 45): the sign-in page only when signed out (opened: a failure reloads, preloadError.ts); the
// query client (queryHost.tsx) with the first section, the sign-in page or the overlays.
const ConsoleSignIn = part(() => import('./ConsoleSignIn')).Component;
const Overlays = lazy(() => import('./queryHost'));

const here = () => location.pathname.replace(/\/+$/, '') || '/';

function Root() {
  const [user, setUser] = useState<ConsoleUser | null | undefined>(undefined);
  const [message, setMessage] = useState('');

  useEffect(() => {
    // The section under the address is fetched at once, beside the sign-in check (Task 45: each section loads alone).
    sectionAt(here())?.preload();
    api<ConsoleUser>('/api/console/me').then(
      (me) => {
        if (here() === '/signin' || here() === '/') history.replaceState(null, '', FIRST);
        setUser(me);
      },
      () => setUser(null),
    );
    // A call refused for want of a sign-in (it ran out, or the account stopped being an admin) leads back to signing in.
    const ended = () =>
      setUser((was) => {
        if (was) setMessage('Your sign-in to the console ended. Sign in again.');
        return null;
      });
    setOnUnauthorized((path) => {
      if (path !== '/api/console/login') ended();
    });
    window.addEventListener('scene:signed-out', ended);
    return () => {
      setOnUnauthorized(null);
      window.removeEventListener('scene:signed-out', ended);
    };
  }, []);

  const signOut = useCallback(async () => {
    await api('/api/console/logout', { method: 'POST' }).catch(() => {});
    setMessage('');
    setUser(null);
  }, []);

  if (user === undefined) return null;
  if (!user)
    return (
      <Suspense fallback={null}>
        <ConsoleSignIn message={message} onSignedIn={setUser} />
      </Suspense>
    );
  return <ConsoleShell user={user} onSignOut={() => void signOut()} />;
}

export function App() {
  return (
    <>
      <BrowserRouter>
        <LinkClicks />
        {/* createBrowserRouter's error page went with it (Task 45): an error shows a message and Reload */}
        <Failsafe where="console">
          <Root />
        </Failsafe>
      </BrowserRouter>
      <Suspense fallback={null}>
        <Overlays />
      </Suspense>
    </>
  );
}
