// The console's Servers & APIs section: the Providers (Providers.tsx: every model service with its keys, the agent's
// Claude among them, and which provider the agent uses), and Langfuse, which is sent every call of the agent's models.
// Each can be added, switched off or removed while the studio runs. See backend/scene/api/providers.py, providers/,
// endpoints.py and langfuse_trace.py.
// Task 35A fix 13: the section is "APIs & servers". Its list is What makes what on top, then one short card for each
// provider (OpenRouter, ElevenLabs, each ComfyUI server and any other), the agent's Claude, the ComfyUI address, the
// render machine and Langfuse: name, dot, one line, Switch off. Each opens a page of its own at /endpoints/<id>
// (/endpoints/claude, /comfyui, /render, /langfuse) with all it had before. Keys are never sent: a label and last 4.

import { useEffect, useRef, useState } from 'react';
import { useLocation } from 'react-router';
import { api } from '../../../common/api';
import { Field } from '../../../common/components/AuthForm';
import { useConsole, useSection } from '../shared/context';
import { BackTo, Loaded, failed, sure } from '../shared/ui';
import { classesOf } from '../../../common/cx';
import { type ConnectionData } from './ClaudeConnection';
import { ChatGPTConnection } from './ChatGPTConnection';
import { ClaudeAccounts } from './ClaudeAccounts';
import { ProviderPage, ProviderTile, ProvidersPart } from './Providers';
import { RENDER_MACHINE, RenderMachine, type RenderMachineData } from './RenderMachine';
import { type ProvidersData } from './providerWords';
import css0 from '../../../common/components/Shared.module.css';
import css1 from '../../../common/components/Shared2.module.css';
import css2 from '../../../common/components/Shared3.module.css';
import css3 from './Servers.module.css';
import css4 from '../../../studio/pages/create/CreatePage.module.css';
const css = classesOf(css0, css1, css2, css3, css4);

const ABOUT: Record<string, string> = {
  langfuse:
    "Every call of the agent's models is sent here too: the words, the answer, the tokens and what they cost, one trace per turn and one session per Agent tab. The keys are the project's, from Langfuse's Settings → API keys.",
};
const PLACEHOLDER: Record<string, string> = { langfuse: 'http://127.0.0.1:3000' };

type Endpoint = {
  id: number;
  kind: string;
  name: string;
  url: string;
  active: number | boolean;
  online?: boolean;
  detail?: string;
  has_key?: boolean;
};
type Row = Partial<Endpoint> & { kind: string };
type Data = {
  kinds: Record<string, string>;
  endpoints: Endpoint[];
  claude: ConnectionData;
  providers: ProvidersData;
  comfy: { url: string };
  render: RenderMachineData | null;
};
// The kinds of `endpoints` shown here (Langfuse is the only one).
const LISTED = new Set(['langfuse']);

/** The form for one: a new one (`row` without an id) or an existing one. */
function Form({ kinds, row, close }: { kinds: Record<string, string>; row: Row; close: () => void }) {
  const { refresh } = useConsole();
  const [kind, setKind] = useState(row.kind);
  const [name, setName] = useState(row.name || '');
  const [url, setUrl] = useState(row.url || '');
  const [active, setActive] = useState(row.active !== 0);
  const [pub, setPub] = useState('');
  const [secret, setSecret] = useState('');
  const [notice, setNotice] = useState('');
  const [saving, setSaving] = useState(false);
  const busy = useRef(false); // one click, one server: a second click while it saves does nothing
  const kept = row.has_key ? 'Kept unless you type new ones' : '';
  const save = async () => {
    if (busy.current) return;
    const body: Record<string, unknown> = { kind, name, url, active };
    if (kind === 'langfuse' && (pub.trim() || secret.trim())) {
      if (!pub.trim() || !secret.trim()) return setNotice('Type both keys, or neither to keep the ones it has.');
      body.api_key = pub.trim() + ':' + secret.trim();
    }
    busy.current = true;
    setSaving(true);
    try {
      await api('/api/admin/endpoints' + (row.id ? '/' + row.id : ''), { method: row.id ? 'PUT' : 'POST', json: body });
      close();
      await refresh();
    } catch (e) {
      setNotice((e as Error).message);
      setSaving(false);
    }
    busy.current = false;
  };
  return (
    <div className={css('card')}>
      {/* No autofill: a browser would put the console's sign-in email and password in the address and the key. */}
      <div className={css('grid2')}>
        <Field label="What it is">
          <select value={kind} onChange={(e) => setKind(e.target.value)}>
            {Object.entries(kinds).map(([id, label]) => (
              <option key={id} value={id}>
                {label}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Name">
          <input
            type="text"
            autoComplete="off"
            autoFocus
            maxLength={60}
            value={name}
            placeholder="Langfuse"
            onChange={(e) => setName(e.target.value)}
          />
        </Field>
        <Field label="Address">
          <input
            type="text"
            autoComplete="off"
            value={url}
            placeholder={PLACEHOLDER[kind]}
            onChange={(e) => setUrl(e.target.value)}
          />
        </Field>
      </div>
      {kind === 'langfuse' && (
        <div className={css('grid2')}>
          <Field label="Public key">
            <input
              type="text"
              autoComplete="off"
              placeholder={kept || 'pk-lf-…'}
              value={pub}
              onChange={(e) => setPub(e.target.value)}
            />
          </Field>
          <Field label="Secret key">
            <input
              type="password"
              autoComplete="new-password"
              placeholder={kept || 'sk-lf-…'}
              value={secret}
              onChange={(e) => setSecret(e.target.value)}
            />
          </Field>
        </div>
      )}
      <label className="check">
        <input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} />
        In use
      </label>
      <p className={'notice' + (notice ? ' error' : '')}>{notice}</p>
      <div className="row" style={{ marginTop: 12 }}>
        <button className="btn primary" disabled={saving} onClick={() => void save()}>
          {saving ? (row.id ? 'Saving…' : 'Adding…') : row.id ? 'Save' : 'Add'}
        </button>
        <button className="btn quiet" onClick={close}>
          Cancel
        </button>
      </div>
    </div>
  );
}

function Line({ e, kinds }: { e: Endpoint; kinds: Record<string, string> }) {
  const { refresh } = useConsole();
  const [editing, setEditing] = useState(false);
  const state = !e.active ? 'Off' : !e.online ? 'Not answering' : e.detail || 'Answering';
  return (
    <div className={css('card')}>
      <div className={css('card-head')} style={{ justifyContent: 'flex-start', gap: 10 }}>
        <span className={css('dot ' + (e.active && e.online ? 'online' : e.active ? 'offline' : ''))} />
        <h2>{e.name}</h2>
      </div>
      {/* the address in full, to read and copy at a glance */}
      {!e.url ? (
        <p className="muted small">No address yet. Edit to add one.</p>
      ) : (
        <div className={css('endpoint-url')}>
          <code>{e.url}</code>
          <button className="btn small quiet" onClick={() => void navigator.clipboard.writeText(e.url)}>
            Copy
          </button>
        </div>
      )}
      <p className="muted small">{state}</p>
      <div className="row">
        <button className="btn small" onClick={() => setEditing(true)}>
          Edit
        </button>
        <button
          className="btn small"
          onClick={() =>
            void api('/api/admin/endpoints/' + e.id, { method: 'PUT', json: { active: !e.active } }).then(
              refresh,
              failed,
            )
          }
        >
          {e.active ? 'Switch off' : 'Switch on'}
        </button>
        <button
          className="btn small quiet danger"
          onClick={() => {
            void sure(`Remove ${e.name}?`).then((yes) => {
              if (yes) void api('/api/admin/endpoints/' + e.id, { method: 'DELETE' }).then(refresh, failed);
            });
          }}
        >
          Remove
        </button>
      </div>
      {editing && <Form kinds={kinds} row={e} close={() => setEditing(false)} />}
    </div>
  );
}

const COMFY = '/api/admin/comfyui';

function ComfyConnection({ initial }: { initial: string }) {
  const [saved, setSaved] = useState(initial);
  const [url, setUrl] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState('');
  const [error, setError] = useState('');
  const submit = async (test: boolean) => {
    setBusy(true);
    setStatus('');
    setError('');
    const json = { url: url.trim() };
    try {
      if (test) {
        const result = await api<{ version: string; device: string; remaining: number }>(COMFY + '/test', {
          method: 'POST',
          json,
        });
        setStatus(
          'Connected · ComfyUI ' + result.version + ' · ' + result.device + ' · ' + result.remaining + ' remaining',
        );
      } else {
        const result = await api<{ url: string }>(COMFY, { method: 'PUT', json });
        setSaved(result.url);
        setUrl(result.url);
        setStatus(result.url ? 'Address saved.' : 'Address cleared.');
      }
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <section className={css('card')} style={{ marginTop: 16 }} aria-label="ComfyUI">
      <h2>ComfyUI</h2>
      <p className="muted small">Connect a GPU computer on your LAN. Saving the address does not enable generation.</p>
      <div className="row" style={{ marginTop: 12 }}>
        <input
          type="url"
          aria-label="ComfyUI server URL"
          placeholder="http://192.168.1.50:8188"
          autoComplete="off"
          style={{ flex: '1 1 240px', minWidth: 0, height: 34 }}
          disabled={busy}
          value={url}
          onChange={(e) => {
            setUrl(e.target.value);
            setError('');
            setStatus('');
          }}
        />
        <button className="btn" disabled={busy || !url.trim()} onClick={() => void submit(true)}>
          Test connection
        </button>
        <button className="btn primary" disabled={busy || url.trim() === saved} onClick={() => void submit(false)}>
          {saved && !url.trim() ? 'Clear address' : 'Save address'}
        </button>
      </div>
      <div role="status" className={error ? 'error' : 'muted small'}>
        {busy ? 'Working…' : error || status}
      </div>
    </section>
  );
}

/** Langfuse's servers (the kinds of `endpoints` listed here), each with Edit, Switch off and Remove, and Add. */
function LangfusePart({ d }: { d: Data }) {
  const [adding, setAdding] = useState<string | null>(null);
  return (
    <>
      {Object.entries(d.kinds)
        .filter(([kind]) => LISTED.has(kind))
        .map(([kind, label]) => (
          <div key={kind}>
            <div className={css('card-head')} style={{ marginTop: 18 }}>
              <h2>{label}</h2>
              <button className="btn small primary" onClick={() => setAdding(kind)}>
                Add
              </button>
            </div>
            <p className="muted small">{ABOUT[kind]}</p>
            {adding === kind && <Form kinds={d.kinds} row={{ kind, active: 1 }} close={() => setAdding(null)} />}
            {d.endpoints
              .filter((e) => e.kind === kind)
              .map((e) => (
                <Line key={e.id} e={e} kinds={d.kinds} />
              ))}
            {d.endpoints.some((e) => e.kind === kind) ? null : <p className="muted small">None yet.</p>}
          </div>
        ))}
    </>
  );
}

const switchButton = (on: boolean, change: () => Promise<unknown>) => (
  <button className="btn small" onClick={() => void change().catch(failed)}>
    {on ? 'Switch off' : 'Switch on'}
  </button>
);

/** The cards after the providers': the agent's Claude, the ComfyUI address, the render machine and Langfuse. */
function OtherTiles({ d, refresh }: { d: Data; refresh: () => Promise<void> }) {
  const langfuse = d.endpoints.filter((e) => LISTED.has(e.kind));
  const claude = d.claude.status;
  const r = d.render;
  return (
    <>
      <ProviderTile
        to="/endpoints/claude"
        title="Claude & ChatGPT"
        testid="tile-claude"
        dot={claude?.online ? 'online' : claude ? 'offline' : ''}
        line={claude?.online === false && claude.detail ? claude.detail : 'Studio model connections'}
      />
      <ProviderTile
        to="/endpoints/comfyui"
        title="ComfyUI address"
        testid="tile-comfyui"
        dot={d.comfy.url ? 'online' : ''}
        line={d.comfy.url ? 'A GPU computer on the LAN: ' + d.comfy.url : 'No address yet'}
      />
      <ProviderTile
        to="/endpoints/render"
        title={r?.name || 'Render machine'}
        testid="tile-render"
        dot={r?.on ? 'online' : ''}
        line={!r || !r.url ? 'Not added yet' : `${r.on ? 'On' : 'Off'} · ${r.url}`}
        action={
          r && r.url
            ? switchButton(r.on, () => api(RENDER_MACHINE, { method: 'PUT', json: { on: !r.on } }).then(refresh))
            : null
        }
      />
      <ProviderTile
        to="/endpoints/langfuse"
        title="Langfuse"
        testid="tile-langfuse"
        dot={langfuse.some((e) => e.active && e.online) ? 'online' : langfuse.some((e) => e.active) ? 'offline' : ''}
        line={
          langfuse.length
            ? `${langfuse.length} server${langfuse.length === 1 ? '' : 's'} · ${langfuse.filter((e) => e.active).length} in use`
            : 'None yet'
        }
        action={
          langfuse.length === 1
            ? switchButton(!!langfuse[0].active, () =>
                api('/api/admin/endpoints/' + langfuse[0].id, {
                  method: 'PUT',
                  json: { active: !langfuse[0].active },
                }).then(refresh),
              )
            : null
        }
      />
    </>
  );
}

/** One provider's page, or Claude's, the ComfyUI address's, the render machine's or Langfuse's. */
function Page({ id, d, refresh }: { id: string; d: Data; refresh: () => Promise<void> }) {
  const provider = /^\d+$/.test(id) ? d.providers.providers.find((p) => String(p.id) === id) : undefined;
  const title =
    id === 'claude'
      ? 'Claude & ChatGPT'
      : id === 'comfyui'
        ? 'ComfyUI address'
        : id === 'render'
          ? d.render?.name || 'Render machine'
          : id === 'langfuse'
            ? 'Langfuse'
            : provider?.name;
  useEffect(() => {
    if (!title) return;
    document.title = `${title} · APIs & servers · Admin console`;
    return () => {
      document.title = 'APIs & servers · Admin console';
    };
  }, [title]);
  return (
    <div data-testid="provider-page">
      <div className="row" style={{ marginBottom: 12 }}>
        <BackTo path="/endpoints" label="APIs & servers" />
      </div>
      {id === 'claude' ? (
        <>
          <ClaudeAccounts />
          <ChatGPTConnection />
        </>
      ) : id === 'comfyui' ? (
        <ComfyConnection initial={d.comfy.url} />
      ) : id === 'render' ? (
        <RenderMachine />
      ) : id === 'langfuse' ? (
        <LangfusePart d={d} />
      ) : provider ? (
        <ProviderPage data={d.providers} provider={provider} refresh={refresh} />
      ) : (
        <div className={css('card')}>
          <p style={{ margin: 0 }}>No such provider.</p>
        </div>
      )}
    </div>
  );
}

export default function Servers() {
  const fresh = useRef(false); // Check again: every server is asked now, not what was found a few seconds ago
  const { refresh } = useConsole();
  const location = useLocation();
  const id = location.pathname.split('/')[2] || '';
  const query = useSection('endpoints', [], async () => {
    const again = fresh.current ? '?fresh=1' : '';
    fresh.current = false;
    const [servers, claude, providers, comfy, render] = await Promise.all([
      api<Omit<Data, 'claude' | 'providers' | 'comfy' | 'render'>>('/api/admin/endpoints' + again),
      api<ConnectionData>('/api/admin/claude-connection' + again),
      api<ProvidersData>('/api/admin/providers'),
      api<{ url: string }>(COMFY),
      api<RenderMachineData>(RENDER_MACHINE).catch(() => null),
    ]);
    return { ...servers, claude, providers, comfy, render };
  });
  return (
    <Loaded query={query}>
      {(d) =>
        id ? (
          <Page key={id} id={id} d={d} refresh={refresh} />
        ) : (
          <>
            <div className="row">
              <p className="muted" style={{ flex: 1 }}>
                Manage connections and provider keys without restarting Studio.
              </p>
              <button
                className="btn small"
                onClick={() => {
                  fresh.current = true;
                  void refresh();
                }}
              >
                Check again
              </button>
            </div>
            <ProvidersPart
              data={d.providers}
              claude={d.claude.status}
              refresh={refresh}
              extra={<OtherTiles d={d} refresh={refresh} />}
            />
          </>
        )
      }
    </Loaded>
  );
}
