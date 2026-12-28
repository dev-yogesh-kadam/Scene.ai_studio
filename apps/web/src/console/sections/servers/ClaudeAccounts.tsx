// Servers & APIs → Providers: the agent's Claude accounts, as /api/admin/claude-connection/accounts lists them
// (backend/scene/api/claude_accounts.py, claude_accounts.py): Claude subscriptions signed in on this PC, each in a
// Claude Code folder of its own, and Anthropic API keys. A key, a folder or a sign-in code never comes back here. See
// docs/claude-on-this-pc.md, "Accounts".

import { useEffect, useRef, useState, type ReactNode } from 'react';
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
  budget?: Budget | null; // an API key's monthly budget for the agent; none: it never takes over a chat
  signing_in: boolean;
  signed_in?: boolean | null;
  detail?: string;
  session?: PlanWindow;
  week?: PlanWindow;
};
export type Budget = { monthly_usd: number; spent_usd: number; reserved_usd: number; share: number };
export type Takeover = { mode: 'auto' | 'ask'; return_home: boolean };
export type Owner = { id: number; name: string; email: string; role: string };
export type AccountsData = {
  supports_sharing?: boolean;
  accounts: ClaudeAccount[];
  owners: Owner[];
  parallel: number;
  running: number;
  subscriptions_off: boolean;
  takeover?: Takeover;
};

const PATH = '/api/admin/claude-connection/accounts';

/** "Spent $12.40 of $50.00 this month (an estimate)", or that the key never takes over without one. */
export function budgetWords(b: Budget | null | undefined): string {
  if (!b) return 'No monthly budget: this key never takes over a chat whose account ran out.';
  const money = (n: number) => '$' + n.toFixed(2);
  const state =
    b.share >= 1 ? ': not used for the agent until next month' : b.share >= 0.8 ? ': the admins were told' : '';
  return `Spent ${money(b.spent_usd)} of ${money(b.monthly_usd)} this month (an estimate)${state}.`;
}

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

function accessValue(value: string) {
  return value === 'everyone' ? value : value ? Number(value) : null;
}

function ownerName(owners: Owner[], id: number | null): string {
  if (id == null) return 'No owner yet: admins only';
  const o = owners.find((x) => x.id === id);
  return o ? `${o.name} (${o.email})` : 'User ' + id;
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

function AccountRow({ a, owners, done }: { a: ClaudeAccount; owners: Owner[]; done: (d: AccountsData) => void }) {
  const { notice, run } = useNotice();
  const [busy, setBusy] = useState('');
  const [renaming, setRenaming] = useState<string | null>(null);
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
  const remove = () =>
    run(async () => {
      if (!window.confirm(`Remove ${a.label}?`)) return;
      setBusy('Removing…');
      try {
        done(await api<AccountsData>(one, { method: 'DELETE' }));
        return 'Removed.';
      } catch (error) {
        const said = error instanceof Error ? error.message : String(error);
        if (!/chats? uses?/.test(said) || !window.confirm(said)) throw error;
        done(await api<AccountsData>(one + '?confirm=true', { method: 'DELETE' }));
        return 'Removed. Its chats go on with their person’s default account.';
      } finally {
        setBusy('');
      }
    });
  const subscription = a.kind === 'subscription';
  return (
    <div className={css('card')} data-testid="claude-account" data-account={a.id}>
      <div className={css('card-head')} style={{ justifyContent: 'flex-start', gap: 10, flexWrap: 'wrap' }}>
        <span
          className={css(
            'dot ' + (!a.active ? '' : a.status === 'invalid' || a.signed_in === false ? 'offline' : 'online'),
          )}
        />
        {renaming === null ? (
          <h2>{a.label}</h2>
        ) : (
          <input
            aria-label="Name"
            value={renaming}
            maxLength={60}
            onChange={(e) => setRenaming(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && renaming.trim()) {
                void change({ label: renaming.trim() }, 'Renamed.');
                setRenaming(null);
              }
              if (e.key === 'Escape') setRenaming(null);
            }}
          />
        )}
        <span className={css('pill')}>{subscription ? 'Claude subscription' : 'Anthropic API key'}</span>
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
        {!subscription ? ` · priority ${a.priority}` : ''}
      </p>
      {a.last_error && a.status !== 'invalid' ? <p className="muted small">Last error: {a.last_error}</p> : null}
      {!subscription && !a.fixed ? (
        <BudgetField
          a={a}
          busy={!!busy}
          save={(json, said) =>
            void act('Saving…', () => api<AccountsData>(one + '/budget', { method: 'PUT', json }), said)
          }
        />
      ) : null}
      {subscription ? (
        <div className="field">
          <div className="label">Owner</div>
          <select
            aria-label={'Owner of ' + a.label}
            value={a.shared ? 'everyone' : a.owner_id == null ? '' : String(a.owner_id)}
            disabled={!!busy}
            onChange={(e) => void change({ owner_id: accessValue(e.target.value) }, 'Owner saved.')}
          >
            <option value="">Admins only</option>
            {a.shared !== undefined && <option value="everyone">Everyone signed in</option>}
            {owners.map((o) => (
              <option key={o.id} value={String(o.id)}>
                {o.name} ({o.email})
              </option>
            ))}
          </select>
          <div className="hint">
            {a.shared
              ? 'All signed-in Studio users share this subscription and its usage limits.'
              : a.owner_id == null
                ? 'Only admins can use this subscription.'
                : `Only ${ownerName(owners, a.owner_id)} can use this subscription.`}
          </div>
        </div>
      ) : null}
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
              <button className="btn small ghost" disabled={!!busy} onClick={() => setRenaming(a.label)}>
                Rename
              </button>
              <button
                className="btn small ghost"
                disabled={!!busy}
                onClick={() => void change({ active: !a.active }, a.active ? 'Switched off.' : 'Switched on.')}
              >
                {a.active ? 'Switch off' : 'Switch on'}
              </button>
              <button className="btn small ghost" disabled={!!busy} onClick={() => void remove()}>
                Remove
              </button>
            </>
          ) : null}
        </div>
      )}
    </div>
  );
}

/** An API key's monthly budget for the agent, in US dollars: takeover is off for the key until it has one. */
function BudgetField({
  a,
  busy,
  save,
}: {
  a: ClaudeAccount;
  busy: boolean;
  save: (json: { monthly_usd: number | null }, said: string) => void;
}) {
  const kept = a.budget ? String(a.budget.monthly_usd) : '';
  const [amount, setAmount] = useState(kept);
  return (
    <div className="field" data-testid="claude-key-budget">
      <div className="label">Monthly budget for the agent (US $)</div>
      <div className="row">
        <input
          aria-label={'Monthly budget of ' + a.label}
          type="number"
          min={1}
          step={1}
          placeholder="none"
          value={amount}
          onChange={(e) => setAmount(e.target.value)}
        />
        <button
          className="btn small"
          disabled={busy || amount === kept}
          onClick={() =>
            save(
              { monthly_usd: amount.trim() ? Number(amount) : null },
              amount.trim() ? 'Budget saved.' : 'Budget removed.',
            )
          }
        >
          Save
        </button>
      </div>
      <div className="hint">{budgetWords(a.budget)}</div>
    </div>
  );
}

/** Takeover: where a chat goes when its account runs out (only ever an API key with a budget). */
function TakeoverSettings({ takeover, done }: { takeover: Takeover; done: (d: AccountsData) => void }) {
  const { notice, run } = useNotice();
  const put = (json: Partial<Takeover>) =>
    run(async () => {
      done(await api<AccountsData>(PATH + '/takeover', { method: 'PUT', json }));
      return 'Saved.';
    });
  return (
    <div className={css('card')} data-testid="claude-takeover">
      <div className="field">
        <div className="label">When a chat’s account runs out</div>
        <select
          aria-label="Takeover"
          value={takeover.mode}
          onChange={(e) => void put({ mode: e.target.value as Takeover['mode'] })}
        >
          <option value="auto">Take over automatically</option>
          <option value="ask">Ask me first</option>
        </select>
        <div className="hint">
          The chat goes on on the next API key by priority that has a monthly budget, never on another subscription.
          Anthropic overloaded is waited out on the same account.
        </div>
      </div>
      <label className="row small">
        <input
          type="checkbox"
          checked={takeover.return_home}
          onChange={(e) => void put({ return_home: e.target.checked })}
        />
        Move a chat back to its own account once that is back
      </label>
      <Notice notice={notice} />
    </div>
  );
}

function AddSubscription({
  sharing,
  owners,
  close,
  done,
}: {
  sharing: boolean;
  owners: Owner[];
  close: () => void;
  done: (d: AccountsData) => void;
}) {
  const { notice, run } = useNotice();
  const [pending, setPending] = useState<{ pending: string; link: string } | null>(null);
  const [label, setLabel] = useState('');
  const [owner, setOwner] = useState('');
  const [busy, setBusy] = useState('');
  const started = useRef(false); // one sign-in for this card, however often React runs the effect
  useEffect(() => {
    if (started.current) return;
    started.current = true;
    void run(async () => {
      const got = await api<{ pending: string; link: string }>(PATH + '/signin', { method: 'POST' });
      setPending(got);
      window.open(got.link, '_blank', 'noopener');
      return 'Sign in on the claude.com page that opened, then paste its code here.';
    });
    // started once, when the card opens: `run` is a new function at every drawing
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const cancel = () => {
    if (pending)
      void api(PATH + '/signin?pending=' + encodeURIComponent(pending.pending), { method: 'DELETE' }).catch(
        () => undefined,
      );
    close();
  };
  return (
    <div className={css('card')} data-testid="claude-add-subscription">
      <h2>Add Claude subscription</h2>
      <Notice notice={notice} />
      {pending ? (
        <SignIn
          link={pending.link}
          busy={busy}
          extra={
            <>
              <Field label="Name">
                <input
                  aria-label="Name"
                  maxLength={60}
                  placeholder="The email it signs in as"
                  value={label}
                  onChange={(e) => setLabel(e.target.value)}
                />
              </Field>
              <div className="field">
                <div className="label">Owner</div>
                <select aria-label="Owner" value={owner} onChange={(e) => setOwner(e.target.value)}>
                  <option value="">Admins only</option>
                  {sharing && <option value="everyone">Everyone signed in</option>}
                  {owners.map((o) => (
                    <option key={o.id} value={String(o.id)}>
                      {o.name} ({o.email})
                    </option>
                  ))}
                </select>
              </div>
            </>
          }
          send={(code) =>
            void run(async () => {
              setBusy('Signing in…');
              try {
                done(
                  await api<AccountsData>(PATH + '/signin/code', {
                    method: 'POST',
                    json: { pending: pending.pending, code, label, owner_id: accessValue(owner) },
                  }),
                );
                close();
                return 'Added.';
              } finally {
                setBusy('');
              }
            })
          }
          cancel={cancel}
        />
      ) : (
        <button className="btn small ghost" onClick={cancel}>
          Cancel
        </button>
      )}
    </div>
  );
}

function AddKey({ close, done }: { close: () => void; done: (d: AccountsData) => void }) {
  const { notice, run } = useNotice();
  const [label, setLabel] = useState('');
  const [secret, setSecret] = useState('');
  const [busy, setBusy] = useState(false);
  return (
    <div className={css('card')} data-testid="claude-add-key">
      <h2>Add API key</h2>
      <Field label="Name">
        <input aria-label="Name" maxLength={60} value={label} onChange={(e) => setLabel(e.target.value)} />
      </Field>
      <Field label="Key">
        <input
          aria-label="Key"
          type="password"
          autoComplete="off"
          placeholder="sk-ant-…"
          value={secret}
          onChange={(e) => setSecret(e.target.value)}
        />
      </Field>
      <Notice notice={notice} />
      <div className="row">
        <button
          className="btn small primary"
          disabled={busy || !secret.trim()}
          onClick={() =>
            void run(async () => {
              setBusy(true);
              try {
                const got = await api<AccountsData & { saved: boolean; check?: { error?: string } }>(PATH + '/keys', {
                  method: 'POST',
                  json: { label, secret: secret.trim() },
                });
                done(got);
                if (!got.saved) throw new Error('Anthropic refused the key: ' + (got.check?.error || 'check it'));
                setSecret('');
                close();
                return 'Added.';
              } finally {
                setBusy(false);
              }
            })
          }
        >
          {busy ? 'Checking…' : 'Add'}
        </button>
        <button className="btn small ghost" disabled={busy} onClick={close}>
          Cancel
        </button>
      </div>
    </div>
  );
}

/** The agent's Claude accounts: one card each, and Add Claude subscription / Add API key. */
export function ClaudeAccounts() {
  const [data, setData] = useState<AccountsData | null>(null);
  const [adding, setAdding] = useState<'' | 'subscription' | 'key'>('');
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
        <h2>Claude accounts</h2>
        <div className="row">
          {data && !data.subscriptions_off ? (
            <button className="btn small" onClick={() => setAdding('subscription')}>
              Add Claude subscription
            </button>
          ) : null}
          <button className="btn small primary" onClick={() => setAdding('key')}>
            Add API key
          </button>
        </div>
      </div>
      <p className="muted small">
        Each chat stays on its account.{' '}
        {data && !data.supports_sharing
          ? 'Update the Studio server to enable sharing with everyone. '
          : 'Choose everyone, admins or one user for each subscription. '}
        {data ? `${data.running} of ${data.parallel} calls running on this PC.` : ''}
      </p>
      <Notice notice={notice} />
      {adding === 'subscription' && data ? (
        <AddSubscription
          sharing={!!data.supports_sharing}
          owners={data.owners}
          close={() => setAdding('')}
          done={setData}
        />
      ) : null}
      {adding === 'key' ? <AddKey close={() => setAdding('')} done={setData} /> : null}
      {data?.takeover ? <TakeoverSettings takeover={data.takeover} done={setData} /> : null}
      {data?.accounts.map((a) => (
        <AccountRow key={a.id} a={a} owners={data.owners} done={setData} />
      ))}
      {data && !data.accounts.length ? <p className="muted small">None yet.</p> : null}
    </section>
  );
}
