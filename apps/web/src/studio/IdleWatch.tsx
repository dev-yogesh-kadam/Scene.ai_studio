// The idle clock of a signed-in Studio page (Task 36, idle.ts): listens for a person at the keyboard, pings the studio
// now and then while they are, warns 5 minutes before the 2 hours are up, and signs out when they are. Also puts back
// text that was being typed when the last idle sign-out came, once the same page opens again.

import { lazy, Suspense, useEffect, useRef, useState } from 'react';
import type { Me } from '@scene/shared/types/api';
import { ApiError, api } from '../common/api';
import {
  IdleClock,
  awayWords,
  countdown,
  hasKeptText,
  isPersonEvent,
  warnBefore,
  type IdleState,
  type SignOutReason,
} from './idle';
import s from './IdleWatch.module.css';

// Text kept at the last idle sign-out is put back by a part loaded only when some is kept (typedText.ts): the first
// load stays small.
const RestoreTyped = lazy(() => import('./RestoreTyped'));

// A person's input only: never 'scroll', which the page itself does (the chat follows a reply as it is written).
const ACTIVITY = ['mousemove', 'mousedown', 'keydown', 'wheel', 'touchstart', 'pointerdown'] as const;

export function IdleWatch({
  user,
  onSignOut,
}: {
  user: Me;
  /** Time's up (`fromOtherTab` false), another tab signed out, or a ping found the session ended (`manual`: not idle). */
  onSignOut: (reason: SignOutReason, fromOtherTab: boolean) => unknown;
}) {
  const minutes = user.idle_minutes ?? 0;
  const [state, setState] = useState<IdleState>({ warning: false, left: minutes * 60_000 });
  const clock = useRef<IdleClock | null>(null);
  const done = useRef(onSignOut);
  useEffect(() => {
    done.current = onSignOut;
  }, [onSignOut]);
  const [kept] = useState(hasKeptText); // text kept at the last idle sign-out, to put back (RestoreTyped)
  const leftAtStart = useRef((user.idle_left ?? minutes * 60) * 1000);

  useEffect(() => {
    if (minutes <= 0) return;
    const idleMs = minutes * 60_000;
    const watch = new IdleClock({
      idleMs,
      leftMs: Math.min(leftAtStart.current, idleMs),
      ping: () =>
        api('/api/auth/active', { method: 'POST' }).then(
          () => true,
          (e: unknown) => {
            // the studio ended it already (the server's clock, an admin, the 30 days): signed out here too
            if (e instanceof ApiError && e.status === 401) {
              watch.stop();
              void done.current(e.message.startsWith('You were signed out after') ? 'idle' : 'manual', false);
            }
            return false;
          },
        ),
      onState: (next) => setState((was) => (was.warning === next.warning && !next.warning ? was : next)),
      onSignOut: (reason, other) => void done.current(reason, other),
    });
    clock.current = watch.start();
    const seen = (e: Event) => {
      if (isPersonEvent(e as MouseEvent)) watch.activity(); // a script's events and a mouse that didn't move don't count
    };
    const opts = { capture: true, passive: true } as const;
    for (const name of ACTIVITY) window.addEventListener(name, seen, opts);
    return () => {
      watch.stop();
      for (const name of ACTIVITY) window.removeEventListener(name, seen, opts);
    };
  }, [minutes]);

  const restore = kept ? (
    <Suspense fallback={null}>
      <RestoreTyped user={user.id} />
    </Suspense>
  ) : null;
  if (!state.warning) return restore;
  return (
    <>
      {restore}
      <div className={s.scrim} data-idle-skip="">
        <div
          className={s.box}
          role="alertdialog"
          aria-modal="true"
          aria-labelledby="idle-title"
          aria-describedby="idle-words"
        >
          <h2 id="idle-title">Still there?</h2>
          <p id="idle-words">
            You&rsquo;ll be signed out in {inWords(warnBefore(minutes * 60_000))} because you&rsquo;ve been away.
          </p>
          <p className={s.count} aria-live="polite" data-testid="idle-countdown">
            Signing out in {countdown(state.left)}
          </p>
          <p className={s.quiet}>
            After {awayWords(minutes)} with nothing done in Studio, it signs you out. Work that is running goes on.
          </p>
          <div className={s.buttons}>
            <button type="button" className="btn primary" autoFocus onClick={() => clock.current?.activity(true)}>
              Stay signed in
            </button>
          </div>
        </div>
      </div>
    </>
  );
}

/** "5 minutes", "15 seconds". */
const inWords = (ms: number) =>
  ms >= 60_000 ? `${Math.round(ms / 60_000)} minute${ms === 60_000 ? '' : 's'}` : `${Math.round(ms / 1000)} seconds`;
