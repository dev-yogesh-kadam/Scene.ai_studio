// Two-step sign-in: after the password, a code from an authenticator app (Google Authenticator, 1Password, Authy…).
// A group of Settings (Task 26, F4): its line says whether it is on, beside the switch; flipping the switch opens what
// turning it on (or off) asks for under that line, in the same list.

import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { api } from '../../../common/api';
import { FieldRow, Group, g } from '../../../common/components/Grouped';
import { NoticeLine, type Notice } from './SettingsPage';
import { Spinner } from '../../../common/components/States';
import s from './TwoStep.module.css';

type State = { enabled: boolean; recovery_left?: number };
type Step = { adding: { secret: string; uri: string } } | { saved: string[] } | null;

const formValue = (e: FormEvent<HTMLFormElement>, name: string) =>
  String(new FormData(e.currentTarget).get(name) ?? '');

function PasswordInput({ id, className }: { id?: string; className?: string }) {
  return (
    <input
      id={id}
      className={className}
      name="password"
      type="password"
      autoComplete="current-password"
      aria-label="Your password"
      required
    />
  );
}

function CodeInput({ focus = false, id, className }: { focus?: boolean; id?: string; className?: string }) {
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (focus) input.current?.focus();
  }, [focus]);
  return (
    <input
      ref={input}
      id={id}
      className={className}
      name="code"
      type="text"
      inputMode="numeric"
      autoComplete="one-time-code"
      required
      maxLength={20}
      placeholder="123456"
    />
  );
}

export function TwoStep() {
  const client = useQueryClient();
  const state = useQuery({ queryKey: ['mfa'], queryFn: () => api<State>('/api/auth/mfa') });
  const [step, setStep] = useState<Step>(null);
  // the switch was flipped: the form that turns it on (or off) is shown; flipping it back puts the form away
  const [asking, setAsking] = useState(false);
  const [notice, setNotice] = useState<Notice>(null);
  const fail = (err: unknown) => setNotice({ ok: false, text: (err as Error).message });
  const show = (next: Step) => {
    setNotice(null);
    setAsking(false);
    setStep(next);
  };
  const reload = () => {
    show(null);
    void client.invalidateQueries({ queryKey: ['mfa'] });
  };
  const run = (work: (e: FormEvent<HTMLFormElement>) => Promise<void>) => (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    work(e).catch(fail);
  };

  // the line beside the switch, and what opens under it
  let line: ReactNode = null;
  let under: ReactNode = null;
  if (step && 'adding' in step) {
    line = 'In your authenticator app, add an account and type in this key (on this phone, the link opens the app):';
    under = (
      <>
        <div className={g.block}>
          <div className={s.secret}>{step.adding.secret.match(/.{1,4}/g)?.join(' ')}</div>
          <p className={s.open}>
            <a href={step.adding.uri}>Open in the authenticator app</a>
          </p>
        </div>
        <form
          onSubmit={run(async (e) => {
            const done = await api<{ recovery_codes: string[] }>('/api/auth/mfa/enable', {
              method: 'POST',
              json: { code: formValue(e, 'code') },
            });
            show({ saved: done.recovery_codes });
          })}
        >
          <FieldRow label="The code the app shows now">
            <CodeInput focus />
          </FieldRow>
          <div className={g.row + ' ' + g.actions}>
            <button className="btn small primary" type="submit">
              Confirm and turn on
            </button>
          </div>
        </form>
      </>
    );
  } else if (step && 'saved' in step) {
    line =
      'On. Keep these recovery codes somewhere safe: each signs you in once if you lose your phone. They are not shown again.';
    under = (
      <div className={g.block}>
        <div className={s.secret + ' ' + s.codes}>
          {step.saved.map((x) => (
            <span key={x}>{x}</span>
          ))}
        </div>
        <div className={s.buttons}>
          <button
            className="btn small"
            onClick={() =>
              void navigator.clipboard
                .writeText(step.saved.join('\n'))
                .then(() => setNotice({ ok: true, text: 'Copied.' }))
            }
          >
            Copy codes
          </button>
          <button className="btn small" onClick={reload}>
            Done
          </button>
        </div>
      </div>
    );
  } else if (state.isPending) {
    line = (
      <span className="muted" role="status">
        <Spinner size={12} /> Loading…
      </span>
    );
  } else if (state.data?.enabled) {
    line = (
      <>
        {'On. '}
        <span className="muted">{`${state.data.recovery_left} recovery codes left.`}</span>
      </>
    );
    if (asking)
      under = (
        <form
          onSubmit={run(async (e) => {
            await api('/api/auth/mfa/disable', {
              method: 'POST',
              json: { password: formValue(e, 'password'), code: formValue(e, 'code') },
            });
            reload();
          })}
        >
          <FieldRow label="Your password">
            <PasswordInput />
          </FieldRow>
          <FieldRow label="A code from the app, or a recovery code">
            <CodeInput />
          </FieldRow>
          <div className={g.row + ' ' + g.actions}>
            <button className="btn small quiet danger" type="submit">
              Turn off
            </button>
          </div>
        </form>
      );
  } else if (state.data) {
    line =
      'Off. Turn it on and signing in also asks for a code from an app on your phone, so a stolen password is not enough.';
    if (asking)
      under = (
        <form
          onSubmit={run(async (e) => {
            show({
              adding: await api<{ secret: string; uri: string }>('/api/auth/mfa/setup', {
                method: 'POST',
                json: { password: formValue(e, 'password') },
              }),
            });
          })}
        >
          <FieldRow label="Your password">
            <PasswordInput />
          </FieldRow>
          <div className={g.row + ' ' + g.actions}>
            <button className="btn small" type="submit">
              Turn on
            </button>
          </div>
        </form>
      );
  }

  const failed = state.isError && !step;
  return (
    <Group title="Two-step sign-in" titleId="two-step-title">
      {!failed && (
        <div className={g.list}>
          <div className={g.row}>
            <span className={g.name}>{line}</span>
            {state.data && (
              <input
                type="checkbox"
                role="switch"
                className="switch"
                aria-labelledby="two-step-title"
                checked={step ? true : asking !== state.data.enabled}
                disabled={!!step}
                onChange={() => {
                  setNotice(null);
                  setAsking((was) => !was);
                }}
              />
            )}
          </div>
          {under}
        </div>
      )}
      <NoticeLine notice={failed ? { ok: false, text: state.error.message } : notice} />
    </Group>
  );
}
