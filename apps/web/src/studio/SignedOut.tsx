// What someone who is not signed in sees: the landing page at the site's address, Create account at /signup, and Sign
// in at /signin or at any page of the studio (an old link, or a session that ran out). At a link to a project's place
// (a canvas someone sent), signing in or creating an account comes back to that same address.

import { useQuery } from '@tanstack/react-query';
import { Suspense, lazy, useEffect, useState } from 'react';
import { useLocation, useNavigate } from 'react-router';
import type { AuthInfo, Me } from '@scene/shared/types/api';
import { api } from '../common/api';
import { promptOf, withPrompt } from '../common/landing/words';
import { tabTitle } from '../common/format';
import { AuthPage } from './pages/auth/AuthPage';
import { LANDING } from './pages';
import { here } from './place';
import { isVideoPage, returnAddress } from './links';
import { awayOf } from './idle';

// The landing (also under the sign-in form) is fetched as this page comes up, beside the studio's answer to whether new
// accounts are open, and drawn once both are here: a signed-in user's first load doesn't carry it.
const landingPage = () => import('./pages/landing/LandingPage');
const LandingPage = lazy(() => landingPage().then((found) => ({ default: found.LandingPage })));
const SignInBelow = lazy(() => landingPage().then((found) => ({ default: found.SignInBelow })));

const JoinSignedOut = lazy(() => import('./pages/join/JoinPage').then((found) => ({ default: found.JoinSignedOut })));

export function SignedOut({ onSignedIn }: { onSignedIn: (user: Me) => void }) {
  const location = useLocation();
  const navigate = useNavigate();
  const at = here(location.pathname);
  const state = useQuery({
    queryKey: ['auth-state'],
    queryFn: () => api<AuthInfo>('/api/auth/state'),
    retry: false,
  });
  useEffect(() => {
    tabTitle();
    void landingPage().catch(() => {}); // not loaded: the page drawing it says so (main.tsx loads the new build)
  }, []);

  // Signing in lands on Home (Task 25); a prompt typed on the landing page waits there, in the prompt box.
  // The studio is shown once the move has happened: a page loads its file first, and the sign-in address, still
  // current until then, is not one of the studio's (it would send the user to Home without the prompt).
  // At a link, the address it names (only a place inside the studio: links.ts).
  // Signed out after being away (Task 36): /signin?away=120&next=<the page>, which signing in goes back to.
  const away = at === '/signin' ? awayOf(location.search) : { note: '', next: null };
  const back = returnAddress(location.pathname, location.search) ?? (away.note ? away.next : null);
  // Back from being away, the studio is drawn only once the address is the page's: a page whose file is still loading
  // would otherwise leave /signin current a moment longer, which sends a signed-in studio to Home.
  const [arriving, setArriving] = useState<{ user: Me; path: string } | null>(null);
  useEffect(() => {
    if (arriving && at === here(arriving.path)) onSignedIn(arriving.user);
  }, [arriving, at, onSignedIn]);
  const signedIn = (user: Me) => {
    const prompt = promptOf(location.search);
    const to = back ?? (prompt ? withPrompt('/home', prompt) : LANDING);
    if (away.note && back) {
      setArriving({ user, path: back.split('?')[0] });
      void navigate(back, { replace: true });
      return;
    }
    void Promise.resolve(navigate(to, { replace: true })).then(() => onSignedIn(user));
  };
  if (state.isPending) return null; // drawn once the studio says whether new accounts are open
  const shown = state.data ?? { first_run: false, signup_open: false }; // shown anyway when it can't say
  if (at === '/join') {
    // An invite's link: make the account (or sign in to it), then the page signed in says what was added.
    return (
      <Suspense fallback={null}>
        <JoinSignedOut
          onSignedIn={(user) => void Promise.resolve(navigate('/join', { replace: true })).then(() => onSignedIn(user))}
        />
      </Suspense>
    );
  }
  if (away.note && !shown.first_run) {
    return <AuthPage info={shown} start="login" onSignedIn={signedIn} sub={away.note} />;
  }
  if (back && !shown.first_run) {
    // A shared link: an account first, then the same address (where someone with no access is told so).
    return (
      <AuthPage
        info={shown}
        start="login"
        onSignedIn={signedIn}
        sub={isVideoPage(back) ? 'Sign in to watch the shared video.' : 'Sign in to open the shared canvas.'}
        closedNote="No account? Ask the person who sent the link to get you invited."
      />
    );
  }
  // A link an admin sent with the invite code (?invite=) opens Create account, the code filled in.
  const register = (at === '/signup' || new URLSearchParams(location.search).has('invite')) && shown.signup_open;
  if (at === '/' && !register)
    return (
      <Suspense fallback={null}>
        <LandingPage signupOpen={shown.signup_open} />
      </Suspense>
    );
  // the whole page at once, the landing's parts under the form included
  return (
    <Suspense fallback={null}>
      <AuthPage
        key={register ? 'register' : 'login'}
        info={shown}
        start={register ? 'register' : 'login'}
        onSignedIn={signedIn}
        below={(openForm) => (
          <SignInBelow
            signupOpen={shown.signup_open}
            open={openForm}
            // A prompt picked further down waits for after signing in (it fills Home's prompt box); the form comes up to get there.
            pick={(text) => {
              void navigate(withPrompt(location.pathname, text), { replace: true });
              openForm(shown.signup_open ? 'register' : 'login');
            }}
          />
        )}
      />
    </Suspense>
  );
}
