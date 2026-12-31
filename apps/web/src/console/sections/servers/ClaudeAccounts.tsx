import { useEffect, useState, type ReactNode } from 'react';
import { api } from '../../../common/api';
import { useNotice } from '../shared/context';
import { Notice } from '../shared/ui';
import { Field } from '../../../common/components/AuthForm';
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/components/Shared.module.css';
import css1 from '../../../common/components/Shared2.module.css';
import css2 from '../../../common/components/Shared3.module.css';
import css3 from '../../../studio/pages/create/CreatePage.module.css';
import css4 from './Servers.module.css';
import { planName, usageWords, type PlanWindow } from './claude';
const css = classesOf(css0, css1, css2, css3, css4);

export type ClaudeAccount = {
  id: number;
  kind: 'subscription' | 'api_key';
  label: string;
  active: boolean;
  status: string;
  last_error: string;
  fixed: boolean; // set by SCENE_ANTHROPIC_API_KEY: shown, not changed here
  shared?: boolean;
  owner_id: number | null;
  limit: number | null; // its calls at once, below the PC's
  priority: number;
  email: string;
  last4: string;
  plan: string;
  chats: number;
  running: number;
  cooldown_until: number | null;
  resting: boolean; // it ran out and rests till cooldown_until (claude_takeover.py): chats don't try it first
  rest_reason?: string;
  budget?: Budget | null; // an API key's monthly budget for the agent; optional
  signing_in: boolean;
  signed_in?: boolean | null;
  detail?: string;
  session?: PlanWindow;
  week?: PlanWindow;
};
export type Budget = { monthly_usd: number; spent_usd: number; reserved_usd: number; share: number };
export type AccountsData = { accounts: ClaudeAccount[]; parallel: number; running: number };

const PATH = '/api/admin/claude-connection/accounts';

function restWords(a: ClaudeAccount): string {
  const when = a.cooldown_until
    ? new Date(a.cooldown_until * 1000).toLocaleString([], {
        hour: '2-digit',
        minute: '2-digit',
        day: 'numeric',
        month: 'short',
      })
    : '';
  return 'Resting' + (when ? ' until ' + when : '');
}

/** "Signed in as name@… · Max", "…a1b2 · key works", or why it does not work. */
export function accountWords(a: ClaudeAccount): string {
  if (a.kind === 'api_key') {
    const said =
      a.status === 'invalid'
        ? 'refused: ' + (a.last_error || 'check it')
        : a.status === 'ok'
          ? 'key works'
          : 'not checked yet';
    return ['API key', a.last4 ? '…' + a.last4 : '', said].filter(Boolean).join(' · ');
  }
  if (a.signed_in === false) return a.detail || 'Signed out.';
  return [a.email ? 'Signed in as ' + a.email : a.signed_in ? 'Signed in' : 'Not checked yet', planName(a.plan)]
    .filter(Boolean)
    .join(' · ');
}

/** The sign-in of a subscription: the claude.com link opened, then the code it shows pasted here. */
function SignIn({
  link,
  busy,
  send,
  cancel,
  extra,
}: {
  link: string;
  busy: string;
  send: (code: string) => void;
  cancel: () => void;
  extra?: ReactNode;
}) {
  const [code, setCode] = useState('');
  return (
    <div data-testid="claude-account-code">
      <p className="muted small">
        1. Sign in on{' '}
        <a href={link} target="_blank" rel="noopener noreferrer">
          the claude.com sign-in page
        </a>{' '}
        with the Claude account to add. 2. Paste the code it shows here.
      </p>
      {extra}
      <Field label="Code">
        <input
          type="text"
          autoComplete="off"
          spellCheck={false}
          aria-label="Code"
          maxLength={512}
          placeholder="Paste the code from claude.com"
          value={code}
          onChange={(e) => setCode(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && code.trim()) send(code.trim());
          }}
        />
      </Field>
      <div className="row">
        <button className="btn small" disabled={!!busy || !code.trim()} onClick={() => send(code.trim())}>
          {busy || 'Sign in'}
        </button>
        <button className="btn small ghost" disabled={!!busy} onClick={cancel}>
          Cancel
        </button>
      </div>
    </div>
  );
}

function AccountRow({ a, done }: { a: ClaudeAccount; done: (d: AccountsData) => void }) {
  const { notice, run } = useNotice();
  const [busy, setBusy] = useState('');
  const [link, setLink] = useState('');
  const one = PATH + '/' + a.id;
  const act = (words: string, work: () => Promise<AccountsData | void>, said?: string) =>
    run(async () => {
      setBusy(words);
      try {
        const got = await work();
        if (got) done(got);
        return said;
      } finally {
        setBusy('');
      }
    });
  const change = (json: Record<string, unknown>, said: string) =>
    act('Saving…', () => api<AccountsData>(one, { method: 'PATCH', json }), said);
  const subscription = a.kind === 'subscription';
  return (
    <div className={css('card')} data-testid="claude-account" data-account={a.id}>
      <div className={css('card-head')} style={{ justifyContent: 'flex-start', gap: 10, flexWrap: 'wrap' }}>
        <span
          className={css(
            'dot ' + (!a.active ? '' : a.status === 'invalid' || a.signed_in === false ? 'offline' : 'online'),
          )}
        />
        <h2>Studio Claude</h2>
        {!a.active ? <span className={css('pill')}>Switched off</span> : null}
        {a.resting ? <span className={css('pill')}>{restWords(a)}</span> : null}
        {a.fixed ? <span className={css('pill')}>SCENE_ANTHROPIC_API_KEY</span> : null}
      </div>
      <p className={'small' + (a.status === 'invalid' || a.signed_in === false ? ' error' : '')}>{accountWords(a)}</p>
      {subscription ? (
        <p className="muted small" data-testid="claude-account-usage">
          {usageWords({ session: a.session ?? null, week: a.week ?? null })}
        </p>
      ) : null}
      <p className="muted small">
        {a.chats} chat{a.chats === 1 ? '' : 's'} use it · {a.running} call{a.running === 1 ? '' : 's'} running
        {a.limit ? ` (at most ${a.limit} at once)` : ''}
      </p>
      {a.last_error && a.status !== 'invalid' ? <p className="muted small">Last error: {a.last_error}</p> : null}
      <Notice notice={notice} />
      {link ? (
        <SignIn
          link={link}
          busy={busy}
          send={(code) =>
            void act(
              'Signing in…',
              async () => {
                const got = await api<AccountsData>(one + '/signin/code', { method: 'POST', json: { code } });
                setLink('');
                return got;
              },
              'Signed in.',
            )
          }
          cancel={() => setLink('')}
        />
      ) : (
        <div className="row" style={{ flexWrap: 'wrap' }}>
          <button
            className="btn small"
            disabled={!!busy}
            onClick={() =>
              void act('Checking…', () => api<AccountsData>(one + '/check', { method: 'POST' }), 'Checked.')
            }
          >
            {busy === 'Checking…' ? busy : 'Check'}
          </button>
          {subscription ? (
            <button
              className="btn small"
              disabled={!!busy}
              onClick={() =>
                void run(async () => {
                  const got = await api<{ link: string }>(one + '/signin', { method: 'POST' });
                  setLink(got.link);
                  window.open(got.link, '_blank', 'noopener');
                  return 'Sign in on the claude.com page that opened, then paste its code here.';
                })
              }
            >
              {a.signed_in ? 'Sign in again' : 'Sign in'}
            </button>
          ) : null}
          {subscription && a.signed_in ? (
            <button
              className="btn small ghost"
              disabled={!!busy}
              onClick={() => {
                if (window.confirm(`Sign ${a.label} out? Its chats stop until someone signs it in again.`))
                  void act(
                    'Signing out…',
                    () => api<AccountsData>(one + '/signout', { method: 'POST' }),
                    'Signed out.',
                  );
              }}
            >
              Sign out
            </button>
          ) : null}
          {!a.fixed ? (
            <>
              <button
                className="btn small ghost"
                disabled={!!busy}
                onClick={() => void change({ active: !a.active }, a.active ? 'Switched off.' : 'Switched on.')}
              >
                {a.active ? 'Switch off' : 'Switch on'}
              </button>
            </>
          ) : null}
        </div>
      )}
    </div>
  );
}

export function ClaudeAccounts() {
  const [data, setData] = useState<AccountsData | null>(null);
  const { notice, setNotice } = useNotice();
  useEffect(() => {
    let live = true;
    api<AccountsData>(PATH).then(
      (got) => live && setData(got),
      (error: Error) => live && setNotice({ text: error.message, ok: false }),
    );
    return () => {
      live = false;
    };
  }, [setNotice]);
  return (
    <section data-testid="claude-accounts">
      <div className={css('card-head')} style={{ marginTop: 18 }}>
        <h2>Claude account</h2>
      </div>
      <p className="muted small">
        Studio signs in separately from VS Code. {data ? `${data.running} of ${data.parallel} calls running.` : ''}
      </p>
      <Notice notice={notice} />
      {data?.accounts.map((a) => (
        <AccountRow key={a.id} a={a} done={setData} />
      ))}
      {data && !data.accounts.length ? <p className="muted small">None yet.</p> : null}
    </section>
  );
}
