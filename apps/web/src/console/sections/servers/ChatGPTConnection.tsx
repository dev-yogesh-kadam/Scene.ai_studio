import { useEffect, useState } from 'react';
import { api } from '../../../common/api';
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/components/Shared.module.css';
import css1 from '../../../common/components/Shared2.module.css';
import css2 from '../../../common/components/Shared3.module.css';
import css3 from './Servers.module.css';
const css = classesOf(css0, css1, css2, css3);
type Status = { models?: string[]; pending?: boolean; detail?: string; url?: string; code?: string };
const path = '/api/admin/chatgpt/';
export function ChatGPTConnection() {
  const [state, setState] = useState<Status>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [waiting, setWaiting] = useState(false);
  useEffect(() => {
    let live = true;
    let timer: ReturnType<typeof setTimeout>;
    const read = async () => {
      try {
        const res = await api<Status>(path + 'status');
        if (!live) return;
        if (res.pending) {
          timer = setTimeout(read, 2500);
          return;
        }
        setState(res);
        setWaiting(false);
      } catch (e) {
        if (live) {
          setError((e as Error).message);
          setWaiting(false);
        }
      }
    };
    if (waiting) timer = setTimeout(read, 2500);
    else void read();
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [waiting]);
  async function act(action: string) {
    setBusy(true);
    setError('');
    try {
      const data = await api<Status>(path + action, { method: 'POST' });
      setState(data);
      setWaiting(!!data.code);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section aria-label="ChatGPT connection">
      <div className={css('card-head')} style={{ marginTop: 24 }}>
        <h2>ChatGPT</h2>
      </div>
      <div className={css('card')}>
        <p>
          {state.models?.length
            ? 'Connected via Codex · ' + state.models.length + ' models'
            : waiting
              ? 'Waiting for sign-in…'
              : 'Connect your ChatGPT account through Codex.'}
        </p>
        {state.models?.length ? (
          <>
            <p className="muted small">{state.models.map((m) => m.slice(8)).join(' · ')}</p>
            <p className="muted small">
              Set credits per message in Pricing before using a new model. Refresh open chats to update the model list.
            </p>
          </>
        ) : null}
        {waiting && state.url && (
          <p>
            Open{' '}
            <a href={state.url} target="_blank" rel="noreferrer">
              OpenAI device sign-in
            </a>{' '}
            and enter <strong style={{ userSelect: 'all' }}>{state.code}</strong>. Keep this code private.
          </p>
        )}
        {(error || state.detail) && (
          <p role="alert" className="error">
            {error || state.detail}
          </p>
        )}
        <div className="row">
          {waiting ? (
            <button className="btn small" disabled={busy} onClick={() => void act('cancel')}>
              Cancel
            </button>
          ) : (
            <>
              {state.models?.length ? (
                <button className="btn small" disabled={busy} onClick={() => void act('logout')}>
                  Sign out of ChatGPT
                </button>
              ) : (
                <button className="btn small primary" disabled={busy} onClick={() => void act('login')}>
                  Sign in with ChatGPT
                </button>
              )}
              <button className="btn small" disabled={busy} onClick={() => void act('check')}>
                {busy ? 'Working…' : 'Check'}
              </button>
            </>
          )}
        </div>
      </div>
    </section>
  );
}
