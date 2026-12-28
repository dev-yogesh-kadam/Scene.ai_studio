// Servers & APIs → Render machine: Zoro as the studio's second HyperFrames render machine (backend/scene/render_machines.py,
// zoro/render_service/, docs/zoro-render-setup.md). Add its address and the token its service showed once, test it,
// and switch it on or off. Off by default. The token is sent once and never shown again.

import { useEffect, useState } from 'react';
import { api } from '../../../common/api';
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/components/Shared.module.css';
import css1 from '../../../common/components/Shared2.module.css';
import css2 from '../../../common/components/Shared3.module.css';
import css3 from './Servers.module.css';
const css = classesOf(css0, css1, css2, css3);

export const RENDER_MACHINE = '/api/admin/render-machine';

export type RenderMachineData = { name: string; url: string; on: boolean; has_token: boolean; tailscale?: boolean };
export type RenderMachineTest = {
  ok: boolean;
  said: string;
  comfy_busy: boolean;
  rendering: boolean;
  same_install: boolean;
  hyperframes: string;
  workers?: number;
};

/** The test's answer in one line. */
export function testWords(t: RenderMachineTest): string {
  if (!t.ok) return 'It answers, but it cannot render yet: ' + (t.said || 'HyperFrames is not ready there') + '.';
  if (!t.same_install)
    return (
      'It answers, but its HyperFrames or library is not the same as this one (' +
      (t.hyperframes || 'unknown') +
      '). Run the setup again there.'
    );
  const now = t.rendering ? 'rendering now' : t.comfy_busy ? 'ComfyUI is busy, so it waits' : 'ready';
  return 'Connected · HyperFrames ' + t.hyperframes + ' · ' + (t.workers ?? '?') + ' workers · ' + now;
}

export function RenderMachine() {
  const [data, setData] = useState<RenderMachineData | null>(null);
  const [url, setUrl] = useState('');
  const [token, setToken] = useState('');
  const [tailscale, setTailscale] = useState(false);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState('');
  const [error, setError] = useState('');
  useEffect(() => {
    void api<RenderMachineData>(RENDER_MACHINE).then(
      (d) => {
        setData(d);
        setUrl(d.url);
        setTailscale(!!d.tailscale);
      },
      (e: Error) => setError(e.message),
    );
  }, []);
  const run = async (what: () => Promise<string>) => {
    setBusy(true);
    setStatus('');
    setError('');
    try {
      setStatus(await what());
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const save = (json: Record<string, unknown>, said: string) =>
    run(async () => {
      const d = await api<RenderMachineData>(RENDER_MACHINE, { method: 'PUT', json });
      setData(d);
      setUrl(d.url);
      setTailscale(!!d.tailscale);
      setToken('');
      return said;
    });
  const test = () =>
    run(async () => {
      const t = await api<RenderMachineTest>(RENDER_MACHINE + '/test', {
        method: 'POST',
        json: { url: url.trim(), tailscale, ...(token.trim() ? { token: token.trim() } : {}) },
      });
      return testWords(t);
    });
  const changed = data !== null && (url.trim() !== data.url || token.trim() !== '' || tailscale !== !!data.tailscale);
  return (
    <section className={css('card')} style={{ marginTop: 16 }} aria-label="Render machine">
      <h2>Render machine</h2>
      <p className="muted small">
        {data?.name || 'Zoro'} renders motion films while its ComfyUI is idle; this PC goes first, and a render comes
        back here if it is busy or does not answer. Off until you switch it on.
        {data ? (data.on ? ' Now: on.' : ' Now: off.') : ''}
        {data?.has_token ? ' A token is kept.' : ''}
      </p>
      <div className="row" style={{ marginTop: 12 }}>
        <input
          type="url"
          aria-label="Render service address"
          placeholder={tailscale ? 'http://100.64.0.7:8790' : 'http://192.168.1.50:8790'}
          autoComplete="off"
          style={{ flex: '1 1 220px', minWidth: 0, height: 34 }}
          disabled={busy || data === null}
          value={url}
          onChange={(e) => {
            setUrl(e.target.value);
            setError('');
            setStatus('');
          }}
        />
        <input
          type="password"
          aria-label="Render service token"
          placeholder={data?.has_token ? 'Token kept (paste a new one to replace it)' : 'Token shown once on Zoro'}
          autoComplete="new-password"
          style={{ flex: '1 1 220px', minWidth: 0, height: 34 }}
          disabled={busy || data === null}
          value={token}
          onChange={(e) => {
            setToken(e.target.value);
            setError('');
            setStatus('');
          }}
        />
      </div>
      <label className="muted small" style={{ display: 'block', marginTop: 8 }}>
        <input
          type="checkbox"
          aria-label="On Tailscale"
          checked={tailscale}
          disabled={busy || data === null}
          onChange={(e) => {
            setTailscale(e.target.checked);
            setError('');
            setStatus('');
          }}
        />{' '}
        On Tailscale: the address is Tailscale&apos;s (100.64.0.0/10). The connection is plain HTTP, so keep it on
        Tailscale or a direct cable, never the internet.
      </label>
      <div className="row" style={{ marginTop: 8 }}>
        <button
          className="btn"
          disabled={busy || !url.trim() || (!token.trim() && !data?.has_token)}
          onClick={() => void test()}
        >
          Test
        </button>
        <button
          className="btn"
          disabled={busy || !changed}
          onClick={() =>
            void save({ tailscale, url: url.trim(), ...(token.trim() ? { token: token.trim() } : {}) }, 'Saved.')
          }
        >
          Save
        </button>
        <button
          className={data?.on ? 'btn' : 'btn primary'}
          disabled={busy || data === null || changed || (!data.on && !(data.url && data.has_token))}
          onClick={() =>
            void save({ on: !data?.on }, data?.on ? 'Switched off: every render stays on this PC.' : 'Switched on.')
          }
        >
          {data?.on ? 'Switch off' : 'Switch on'}
        </button>
      </div>
      <div role="status" className={error ? 'error' : 'muted small'}>
        {busy ? 'Working…' : error || status}
      </div>
    </section>
  );
}
