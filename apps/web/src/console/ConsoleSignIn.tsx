// The console's sign-in page, in a file of its own (Task 45): a signed-in admin's first load doesn't carry it, nor the
// query library its pictures are asked with (SignInSet: the site's media).

import { useEffect, useState } from 'react';
import { AuthForm, type AuthMode } from '../common/components/AuthForm';
import { SignInSet } from '../common/landing/SignInSet';
import { QueryHost } from './queryHost';
import { FIRST, SECTIONS, movedTo } from './sectionList';
import type { ConsoleUser } from './sections/shared/consoleContext';

const here = () => location.pathname.replace(/\/+$/, '') || '/';

export default function ConsoleSignInPage(props: { message: string; onSignedIn: (user: ConsoleUser) => void }) {
  return (
    <QueryHost>
      <ConsoleSignIn {...props} />
    </QueryHost>
  );
}

/** Sign in: email and password, then the authenticator code when the account has two-step sign-in on. */
function ConsoleSignIn({ message, onSignedIn }: { message: string; onSignedIn: (user: ConsoleUser) => void }) {
  const [mode, setMode] = useState<AuthMode>('login');
  // A section's address opened before signing in is where signing in lands.
  const [wanted] = useState(() =>
    SECTIONS.some((s) => s.id === here().split('/')[1]) || movedTo(here().split('/')[1] || '')
      ? here() + location.search
      : FIRST,
  );
  useEffect(() => {
    document.title = 'Admin console · Scene.ai';
    if (here() !== '/signin') history.replaceState(null, '', '/signin');
  }, []);
  return (
    <SignInSet
      heading={
        <>
          Admin
          <br />
          <b>console.</b>
        </>
      }
      sub="The queue, the model providers, users, credits and pricing of the studio. For its admins only."
      points={['Its own address, apart from the studio', 'Its own sign-in', 'Every change goes into the audit log']}
      tag={mode === 'code' ? 'Two-step' : 'Admin sign-in'}
    >
      {message && mode === 'login' && <p className="error notice">{message}</p>}
      <AuthForm
        mode={mode}
        onMode={setMode}
        info={{ first_run: false, signup_open: false }}
        loginPath="/api/console/login"
        copy={{
          title: 'Admin sign-in',
          sub: 'With the email and password of an admin account of the studio.',
          codeSub: 'Enter the 6-digit code your authenticator app shows for Scene.ai, or one of your recovery codes.',
          emailAutocomplete: 'username',
        }}
        onSignedIn={(user) => {
          history.replaceState(null, '', wanted);
          onSignedIn(user as unknown as ConsoleUser);
        }}
      />
    </SignInSet>
  );
}
