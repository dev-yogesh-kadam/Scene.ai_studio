// Sign in and create account: a camera monitor on a real still from the landing's takes, the form on its slate.

import { useState, type ReactNode } from 'react';
import type { Me } from '@scene/shared/types/api';
import { AuthForm, type AuthInfo, type AuthMode } from '../../../common/components/AuthForm';
import { SignInSet } from '../../../common/landing/SignInSet';

const POINTS = [
  'Turn a prompt and a few reference images into video',
  'Chain clips into longer scenes that stay consistent',
  'Keep your characters, outfits and voices to reuse',
];

const TAGS: Record<AuthMode, string> = { login: 'Sign in', register: 'New account', code: 'Two-step' };

export function AuthPage({
  info,
  start,
  onSignedIn,
  below,
  sub,
  closedNote = 'New accounts are closed on this studio. Ask its admin for access.',
}: {
  info: AuthInfo;
  start: AuthMode;
  onSignedIn: (user: Me) => void;
  /** The line under "Welcome back", where it says more (at a shared link). */
  sub?: string;
  /** Said under the sign-in form while new accounts are closed. */
  closedNote?: string;
  below?: (openForm: (to: AuthMode) => void) => ReactNode; // the landing's sections, whose buttons lead up to the form
}) {
  const [mode, setMode] = useState<AuthMode>(start);
  const openForm = (to: AuthMode) => {
    setMode(to);
    window.scrollTo({ top: 0, behavior: 'smooth' });
  };
  return (
    <SignInSet
      home="/"
      heading={
        <>
          Direct
          <br />
          your <b>scene.</b>
        </>
      }
      sub="Write the shot. The studio makes the takes, keeps the same faces from shot to shot, and cuts them together."
      points={POINTS}
      tag={TAGS[mode]}
      below={below?.(openForm)}
    >
      <AuthForm
        mode={mode}
        onMode={setMode}
        info={info}
        onSignedIn={onSignedIn}
        copy={sub ? { sub } : undefined}
        closedNote={closedNote}
      />
    </SignInSet>
  );
}
