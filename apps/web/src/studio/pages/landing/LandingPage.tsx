// The landing page: what a visitor who is not signed in sees at the site's address. Its hero is Live Take (a prompt
// typed by itself, and real takes of its plan), then the four parts of Sections. Every picture and take on it is real,
// made on this studio (content.ts).

import { useLayoutEffect } from 'react';
import { useNavigate } from 'react-router';
import { LandingRoot } from '../../../common/landing/LandingRoot';
import { withPrompt } from '../../../common/landing/words';
import { Hero } from './Hero';
import { Sections, type Door } from './Sections';
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/landing/Landing.module.css';
import css1 from './Parts.module.css';
const css = classesOf(css0, css1);

export function LandingPage({ signupOpen }: { signupOpen: boolean }) {
  const navigate = useNavigate();
  useLayoutEffect(() => {
    window.scrollTo(0, 0);
  }, []);
  const signIn: Door = (cls = '') => (
    <a className={css('la-btn ' + cls)} href="/signin">
      Sign in
    </a>
  );
  const join: Door = signupOpen
    ? (cls = '') => (
        <a className={css('la-btn ' + cls)} href="/signup">
          Create an account
        </a>
      )
    : signIn;
  // "Plan it" and the wall's takes: the prompt goes to the sign-up form (Sign in while new accounts are closed).
  const start = (text: string) => void navigate(withPrompt(signupOpen ? '/signup' : '/signin', text));
  return (
    <LandingRoot>
      <Hero join={join} signupOpen={signupOpen} start={start} />
      <Sections join={join} signIn={signIn} signupOpen={signupOpen} start={start} />
    </LandingRoot>
  );
}

/** The landing's parts under the sign-in form, their buttons leading back up to the form (`open`), and a prompt
 *  picked there waiting for after signing in (`pick`). */
export function SignInBelow({
  signupOpen,
  open,
  pick,
}: {
  signupOpen: boolean;
  open: (to: 'login' | 'register') => void;
  pick: (text: string) => void;
}) {
  const toForm =
    (to: 'login' | 'register', label: string): Door =>
    (cls = '') => (
      <button type="button" className={css('la-btn ' + cls)} onClick={() => open(to)}>
        {label}
      </button>
    );
  const signIn = toForm('login', 'Sign in');
  const join = signupOpen ? toForm('register', 'Create an account') : signIn;
  return <Sections join={join} signIn={signIn} signupOpen={signupOpen} start={pick} />;
}
