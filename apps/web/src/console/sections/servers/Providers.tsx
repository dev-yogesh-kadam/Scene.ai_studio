// Servers & APIs → Providers: every provider with its keys under it, which provider the agent uses (Claude on this PC,
// which has no key and gets one small card of its own: ClaudeOnThisPC), Add key (checked with the provider before it is
// saved: "Works · 22 models · 91,296 credits" or the exact error; a key that fails is saved only on "Save anyway"), and
// What makes what. Keys are never sent back: a key shows its label and last 4. OpenRouter (paid video models) and
// ElevenLabs (voiceovers and sound effects) each have a card of their own at the top, there before any key
// (OneOnlyCard). See backend/scene/api/providers.py,
// providers/registry.py and providers/router.py.

import { useEffect, useRef, useState } from 'react';
import { api } from '../../../common/api';
import { Field } from '../../../common/components/AuthForm';
import { Segmented } from '../../../common/components/Segmented';
import { classesOf } from '../../../common/cx';
import { Notice, ago, failed, sure } from '../shared/ui';
import { creditsText } from '../../../common/format';
import { creditsInput } from '../../../common/creditTyping';
import css0 from '../../../common/components/Shared.module.css';
import css1 from '../../../common/components/Shared2.module.css';
import css2 from '../../../common/components/Shared3.module.css';
import css3 from './Servers.module.css';
import css4 from '../../../studio/pages/create/CreatePage.module.css';
import { type ClaudeStatus } from './claude';
import { ClaudeAccounts } from './ClaudeAccounts';
import {
  catalogWords,
  pictureModels,
  videoModels,
  checkWords,
  keyDot,
  keyWords,
  manyWords,
  unlockWords,
  capOrNull,
  wholeOrNull,
  type Capability,
  type CatalogModel,
  type Check,
  type CoverageData,
  type ManyResult,
  type Provider,
  type ProviderKey,
  type ProvidersData,
} from './providerWords';
const css = classesOf(css0, css1, css2, css3, css4);

const PATH = '/api/admin/providers';
const PLACEHOLDER: Record<string, string> = {}; // an example address for each self-hosted kind
const KEY_HINT: Record<string, string> = {
  anthropic: 'sk-ant-…',
  openrouter: 'sk-or-…',
  elevenlabs: 'sk_…',
};
// The cards of the kinds with one provider, always listed (migrations 0029, 0031): their words, in the order shown.
const ONE_ONLY_CARDS: Record<string, { title: string; about: string }> = {
  openrouter: { title: 'OpenRouter', about: 'Paid video and picture models, each paid from the OpenRouter balance.' },
  elevenlabs: { title: 'ElevenLabs', about: 'Voiceovers and sound effects. Uses your ElevenLabs plan.' },
};
const NEW = 'new:'; // a choice of the Add key form's provider list: a new provider of this kind
const CLAUDE_KINDS = ['claude_local', 'anthropic']; // what the agent's model can come from

type Props = {
  data: ProvidersData;
  claude?: ClaudeStatus; // how the agent's connection is now (/api/admin/claude-connection)
  refresh: () => Promise<void>;
};

function AddKey({
  data,
  close,
  done,
  only,
}: {
  data: ProvidersData;
  close: () => void;
  done: (d: ProvidersData) => void;
  only?: Provider; // the form inside one provider's card: set to it, with no provider list and no address
}) {
  const keyless = data.keyless ?? [];
  const builtIn = data.built_in ?? [];
  const oneOnly = data.one_only ?? [];
  // Claude on this PC takes no key; a kind the studio makes itself has its one key already
  const addable = (id: string) => !keyless.includes(id) && !builtIn.includes(id);
  const keyed = data.providers.filter((p) => addable(p.kind));
  // a kind with one provider (OpenRouter) is listed as that provider, never as a second "New: …"
  const newKind = (id: string) => addable(id) && !(oneOnly.includes(id) && data.providers.some((p) => p.kind === id));
  const firstKind = Object.keys(data.kinds).find(newKind) ?? '';
  const [target, setTarget] = useState(only ? String(only.id) : keyed[0] ? String(keyed[0].id) : NEW + firstKind);
  const [name, setName] = useState('');
  const [url, setUrl] = useState('');
  const [label, setLabel] = useState('');
  const [secret, setSecret] = useState('');
  const [most, setMost] = useState('');
  const [cap, setCap] = useState('');
  const [check, setCheck] = useState<Check | null>(null);
  const [saving, setSaving] = useState(false);
  const [several, setSeveral] = useState(false); // a paste of several keys, one a line
  const [text, setText] = useState('');
  const [results, setResults] = useState<ManyResult[] | null>(null);
  const busy = useRef(false);
  const kind = target.startsWith(NEW)
    ? target.slice(NEW.length)
    : (data.providers.find((p) => String(p.id) === target)?.kind ?? '');
  const isNew = target.startsWith(NEW);
  const canPaste = kind !== '' && addable(kind) && !only;
  const pasting = several && canPaste;
  const save = async (anyway: boolean) => {
    if (busy.current) return;
    let json: Record<string, unknown>;
    try {
      json = pasting
        ? { text, max_concurrent: wholeOrNull(most), daily_cap: capOrNull(cap), save_anyway: anyway }
        : { secret, label, max_concurrent: wholeOrNull(most), daily_cap: capOrNull(cap), save_anyway: anyway };
    } catch (e) {
      setCheck({ ok: false, status: 'unknown', error: (e as Error).message, models: 0 });
      return;
    }
    if (isNew) Object.assign(json, { kind, name, base_url: url });
    else json.provider_id = Number(target);
    busy.current = true;
    setSaving(true);
    setCheck(null);
    try {
      if (pasting) {
        const got = await api<ProvidersData>(PATH + '/keys/many', { method: 'POST', json });
        const lines = got.results ?? [];
        setResults(lines);
        if (got.saved) done(got);
        if (got.provider_id) setTarget(String(got.provider_id)); // a new provider is made once: the rest go to it
        if (lines.every((r) => r.saved || r.words)) {
          setText('');
          if (got.saved) close();
        }
        return;
      }
      const got = await api<ProvidersData>(PATH + '/keys', { method: 'POST', json });
      setCheck(got.check ?? null);
      if (got.saved) {
        setSecret('');
        done(got);
        if (got.provider_id) setTarget(String(got.provider_id));
        if (got.check?.ok) close();
      }
    } catch (e) {
      setCheck({ ok: false, status: 'unknown', error: (e as Error).message, models: 0 });
    } finally {
      busy.current = false;
      setSaving(false);
    }
  };
  const failedLines = (results ?? []).some((r) => !r.saved && !r.words);
  return (
    <div className={css(only ? '' : 'card')} data-testid="add-key" style={only ? { marginTop: 8 } : undefined}>
      {/* No autofill: a browser would put the console's sign-in email and password in the address and the key. */}
      {canPaste && (
        <div className="field">
          <Segmented
            choices={[
              { id: 'one', label: 'One key' },
              { id: 'several', label: 'Several keys' },
            ]}
            current={several ? 'several' : 'one'}
            onPick={(id) => {
              setSeveral(id === 'several');
              setCheck(null);
              setResults(null);
            }}
          />
        </div>
      )}
      <div className={css('grid2')}>
        {only ? null : (
          <Field label="Provider">
            <select
              aria-label="Provider"
              value={target}
              onChange={(e) => {
                setTarget(e.target.value);
                setCheck(null);
              }}
            >
              {keyed.map((p) => (
                <option key={p.id} value={String(p.id)}>
                  {p.name} ({p.kind_name})
                </option>
              ))}
              {Object.entries(data.kinds)
                .filter(([id]) => newKind(id))
                .map(([id, label]) => (
                  <option key={id} value={NEW + id}>
                    New: {label}
                  </option>
                ))}
            </select>
          </Field>
        )}
        {pasting ? null : (
          <Field label="Label">
            <input
              type="text"
              autoComplete="off"
              aria-label="Label"
              maxLength={60}
              placeholder="studio A"
              value={label}
              onChange={(e) => setLabel(e.target.value)}
            />
          </Field>
        )}
      </div>
      {isNew && (
        <div className={css('grid2')}>
          <Field label="Name">
            <input
              type="text"
              autoComplete="off"
              aria-label="Name"
              maxLength={60}
              placeholder={data.kinds[kind]}
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          </Field>
          {data.self_hosted.includes(kind) && (
            <Field label="Address">
              <input
                type="text"
                autoComplete="off"
                aria-label="Address"
                placeholder={PLACEHOLDER[kind]}
                value={url}
                onChange={(e) => setUrl(e.target.value)}
              />
              <div className="hint">Asked once: every later key for it is only pasted.</div>
            </Field>
          )}
        </div>
      )}
      {pasting ? (
        <Field label="Keys">
          <textarea
            aria-label="Keys"
            autoComplete="off"
            spellCheck={false}
            rows={6}
            placeholder={'One a line: label<Tab>key, or the key alone\nstudio A\t<key>\n<key>'}
            value={text}
            onChange={(e) => setText(e.target.value)}
            style={{ fontFamily: 'monospace', width: '100%' }}
          />
          <div className="hint">
            A key with no label takes the provider's label for it. Each key is checked before it is saved.
          </div>
        </Field>
      ) : (
        <Field label="Key">
          <input
            type="password"
            autoComplete="new-password"
            aria-label="Key"
            placeholder={KEY_HINT[kind] ?? ''}
            value={secret}
            onChange={(e) => setSecret(e.target.value)}
          />
        </Field>
      )}
      <div className={css('grid2')}>
        <Field label="Max at once">
          <input
            type="number"
            min={1}
            max={64}
            aria-label="Max at once"
            placeholder="What the provider says"
            value={most}
            onChange={(e) => setMost(e.target.value)}
          />
        </Field>
        <Field label="Daily cap (studio credits)">
          <input
            type="text"
            inputMode="decimal"
            aria-label="Daily cap"
            placeholder="None"
            value={cap}
            onChange={(e) => setCap(e.target.value)}
          />
        </Field>
      </div>
      {check && <Notice notice={{ text: checkWords(check), ok: check.ok }} />}
      {results && (
        <ul className="small" data-testid="paste-results" style={{ margin: '8px 0', paddingLeft: 18 }}>
          {results.map((r) => (
            <li key={r.line} className={r.saved || r.words ? '' : 'error'}>
              Line {r.line}
              {r.label ? ` · ${r.label}` : ''}: {manyWords(r)}
            </li>
          ))}
        </ul>
      )}
      <div className="row" style={{ marginTop: 12 }}>
        <button className="btn primary" disabled={saving} onClick={() => void save(false)}>
          {saving ? 'Checking…' : 'Save'}
        </button>
        {((check && !check.ok) || failedLines) && (
          <button className="btn" disabled={saving} onClick={() => void save(true)}>
            Save anyway
          </button>
        )}
        <button className="btn quiet" onClick={close}>
          Cancel
        </button>
      </div>
    </div>
  );
}

function KeyLine({ k, done }: { k: ProviderKey; done: (d: ProvidersData) => void }) {
  const [editing, setEditing] = useState(false);
  const [label, setLabel] = useState(k.label);
  const [most, setMost] = useState(k.max_concurrent == null ? '' : String(k.max_concurrent));
  const [cap, setCap] = useState(k.daily_cap == null ? '' : creditsInput(k.daily_cap));
  const [fresh, setFresh] = useState(''); // a new key in this one's place: its label, settings and history kept
  const [said, setSaid] = useState<Check | null>(null);
  const [working, setWorking] = useState('');
  const act = async (what: string, work: () => Promise<ProvidersData>) => {
    setWorking(what);
    try {
      const got = await work();
      if (got.check) setSaid(got.check);
      done(got);
      return got;
    } catch (e) {
      failed(e);
    } finally {
      setWorking('');
    }
  };
  const change = (json: Record<string, unknown>) =>
    act('Saving…', () => api<ProvidersData>(`${PATH}/keys/${k.id}`, { method: 'PUT', json }));
  return (
    <div className={css('key-line')} data-testid={`key-${k.id}`}>
      <div className="row" style={{ gap: 8, alignItems: 'center' }}>
        <span className={css('dot ' + keyDot(k))} />
        <strong>{k.label}</strong>
        {k.last4 ? <code>…{k.last4}</code> : null}
        <span className="muted small">{keyWords(k)}</span>
        {k.fixed ? <span className={css('pill')}>Set by {k.label}</span> : null}
      </div>
      <p className="muted small">
        {k.last_used ? 'Last used ' + ago(k.last_used) : 'Not used yet'}
        {k.max_concurrent || k.said_max_concurrent ? ` · ${k.max_concurrent ?? k.said_max_concurrent} at once` : ''}
        {k.daily_cap != null ? ` · at most ${creditsText(k.daily_cap)} a day` : ''}
      </p>
      {k.unlocks?.length ? (
        <p className="small" data-testid={`unlocks-${k.id}`}>
          Unlocks {unlockWords(k.unlocks)}
        </p>
      ) : null}
      {k.last_error ? <p className="small error">{k.last_error}</p> : null}
      {k.alerts.map((a) => (
        <p key={a} className="small error">
          {a}
        </p>
      ))}
      {said && <Notice notice={{ text: checkWords(said), ok: said.ok }} />}
      <div className="row">
        <button
          className="btn small"
          disabled={!!working}
          onClick={() =>
            void act('Testing…', () => api<ProvidersData>(`${PATH}/keys/${k.id}/test`, { method: 'POST' }))
          }
        >
          {working === 'Testing…' ? working : 'Test'}
        </button>
        {k.fixed ? null : (
          <>
            <button className="btn small" disabled={!!working} onClick={() => setEditing((e) => !e)}>
              Edit
            </button>
            <button className="btn small" disabled={!!working} onClick={() => void change({ active: !k.active })}>
              {k.active ? 'Switch off' : 'Switch on'}
            </button>
            <button
              className="btn small quiet danger"
              disabled={!!working}
              onClick={() => {
                void sure(`Remove the key ${k.label}?`).then((yes) => {
                  if (yes)
                    void act('Removing…', () => api<ProvidersData>(`${PATH}/keys/${k.id}`, { method: 'DELETE' }));
                });
              }}
            >
              Remove
            </button>
          </>
        )}
      </div>
      {editing && (
        <div className={css('grid2')} style={{ marginTop: 8 }}>
          <Field label="Label">
            <input type="text" autoComplete="off" value={label} onChange={(e) => setLabel(e.target.value)} />
          </Field>
          <Field label="Max at once">
            <input type="number" min={1} max={64} value={most} onChange={(e) => setMost(e.target.value)} />
          </Field>
          <Field label="Daily cap (studio credits)">
            <input type="text" inputMode="decimal" value={cap} onChange={(e) => setCap(e.target.value)} />
          </Field>
          {k.fixed ? null : (
            <Field label="New key (optional)">
              <input
                type="password"
                autoComplete="new-password"
                aria-label="New key"
                placeholder="Leave empty to keep this key"
                value={fresh}
                onChange={(e) => setFresh(e.target.value)}
              />
            </Field>
          )}
          <div className="row" style={{ alignItems: 'end' }}>
            <button
              className="btn small primary"
              onClick={() => {
                try {
                  const json: Record<string, unknown> = {
                    label,
                    max_concurrent: wholeOrNull(most),
                    daily_cap: capOrNull(cap, k.daily_cap),
                  };
                  if (fresh.trim()) json.secret = fresh.trim();
                  void change(json).then((got) => {
                    if (!got) return;
                    setFresh('');
                    setEditing(false);
                  });
                } catch (e) {
                  failed(e);
                }
              }}
            >
              Save
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

/** The card of a kind with one provider, always there (its migration makes the provider with no key): OpenRouter's
 * paid video models (0029), ElevenLabs' voiceovers and sound effects (0031). Its key is added right here. No key: a grey
 * dot, "No key yet" and Add <name> key; with one, the key's line (label, last 4, what the provider says of it: dollars
 * left, or the plan with its ElevenLabs credits and reset date; models; Test, Edit, Switch off, Remove). Switched off,
 * never removed. */
function OneOnlyCard({ p, data, done }: { p: Provider; data: ProvidersData; done: (d: ProvidersData) => void }) {
  const words = ONE_ONLY_CARDS[p.kind] ?? { title: p.name, about: '' };
  const [adding, setAdding] = useState(false);
  const put = (json: Record<string, unknown>) =>
    api<ProvidersData>(`${PATH}/${p.id}`, { method: 'PUT', json }).then(done, failed);
  const keyed = p.keys.length > 0;
  const healthy = p.keys.some((k) => k.active && k.status === 'ok');
  const dot = !keyed || !p.active ? '' : healthy ? 'online' : 'offline';
  return (
    <div className={css('card')} data-testid={`${p.kind}-card`}>
      <div className={css('card-head')} style={{ justifyContent: 'flex-start', gap: 10 }}>
        <span className={css('dot ' + dot)} data-testid={`${p.kind}-dot`} />
        <h2>{words.title}</h2>
        <span className="muted small">{!keyed ? 'No key yet' : p.active ? '' : 'Off'}</span>
      </div>
      <p className="muted small">{p.catalog ? catalogWords(p.catalog) : words.about}</p>
      {p.catalog ? <ModelList models={p.catalog} /> : null}
      {p.keys.map((k) => (
        <KeyLine key={k.id} k={k} done={done} />
      ))}
      {adding ? (
        <AddKey data={data} only={p} close={() => setAdding(false)} done={done} />
      ) : !keyed ? (
        <div className="row" style={{ marginTop: 8 }}>
          <button className="btn small primary" onClick={() => setAdding(true)}>
            Add {words.title} key
          </button>
        </div>
      ) : (
        <div className="row" style={{ marginTop: 8 }}>
          <button className="btn small" onClick={() => void put({ active: !p.active })}>
            {p.active ? `Switch off ${words.title}` : `Switch on ${words.title}`}
          </button>
          {p.catalog ? <AudienceButtons models={p.catalog} done={done} /> : null}
        </div>
      )}
    </div>
  );
}

/** OpenRouter's models in lists that open, video and pictures: each one's name, and why it is not offered when it is not. */
function ModelList({ models }: { models: CatalogModel[] }) {
  const pictures = pictureModels(models);
  return (
    <>
      <ModelGroup title="Video models" models={videoModels(models)} testid="openrouter-models" />
      {pictures.length ? (
        <ModelGroup title="Picture models" models={pictures} testid="openrouter-picture-models" />
      ) : null}
    </>
  );
}

function ModelGroup({ title, models, testid }: { title: string; models: CatalogModel[]; testid: string }) {
  return (
    <details className="small" data-testid={testid}>
      <summary>
        {title} ({models.length})
      </summary>
      <ul style={{ margin: '6px 0 0', paddingLeft: 18 }}>
        {models.map((m) => (
          <li key={m.id} className={m.offered ? '' : 'muted'}>
            {m.name}
            {m.offered
              ? m.audience === 'everyone'
                ? ' · everyone'
                : m.audience === 'off'
                  ? ' · switched off'
                  : ' · admins only'
              : ''}
            {m.why ? ` · not offered: ${m.why}` : ''}
          </li>
        ))}
      </ul>
    </details>
  );
}

type What = 'video' | 'image' | 'both';

/** Offer all of a kind (video, pictures or both) to everyone, after a confirmation that says how many and that each
 *  is paid from the OpenRouter balance (refused, naming each, while a price is missing or below cost), or back to
 *  Admins only. The kind is chosen beside the buttons; with no picture models listed there is no choice: video. */
function AudienceButtons({ models, done }: { models: CatalogModel[]; done: (d: ProvidersData) => void }) {
  const hasPictures = pictureModels(models).length > 0;
  const [what, setWhat] = useState<What>(hasPictures ? 'both' : 'video');
  const chosen = models.filter((m) => m.offered && (what === 'both' || (what === 'image') === (m.kind === 'image')));
  const open = chosen.some((m) => m.audience === 'everyone');
  const set = (json: Record<string, unknown>) =>
    api<ProvidersData>(`${PATH}/openrouter/audience`, { method: 'PUT', json: { ...json, what } });
  const everyone = async () => {
    try {
      done(await set({ audience: 'everyone' }));
    } catch (e) {
      const said = (e as Error).message;
      if (!/Offer all \d+ OpenRouter/.test(said)) return failed(e as Error);
      if (await sure(said)) await set({ audience: 'everyone', confirm: true }).then(done, failed);
    }
  };
  return (
    <>
      {hasPictures ? (
        <select
          className="small"
          data-testid="openrouter-what"
          aria-label="Which OpenRouter models"
          value={what}
          onChange={(e) => setWhat(e.target.value as What)}
        >
          <option value="both">Video and pictures</option>
          <option value="video">Video</option>
          <option value="image">Pictures</option>
        </select>
      ) : null}
      <button className="btn small" data-testid="openrouter-everyone" onClick={() => void everyone()}>
        Offer all to everyone
      </button>
      {open ? (
        <button
          className="btn small"
          data-testid="openrouter-admins"
          onClick={() => void set({ audience: 'admins' }).then(done, failed)}
        >
          Admins only
        </button>
      ) : null}
    </>
  );
}

function ProviderCard({ p, done }: { p: Provider; done: (d: ProvidersData) => void }) {
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState(p.name);
  const [url, setUrl] = useState(p.base_url);
  const put = (json: Record<string, unknown>) =>
    api<ProvidersData>(`${PATH}/${p.id}`, { method: 'PUT', json }).then(done, failed);
  const healthy = p.keys.some((k) => k.active && k.status === 'ok');
  return (
    <div className={css('card')} data-testid={`provider-${p.id}`}>
      <div className={css('card-head')} style={{ justifyContent: 'flex-start', gap: 10 }}>
        <span className={css('dot ' + (p.active && healthy ? 'online' : p.active ? 'offline' : ''))} />
        <h2>{p.name}</h2>
        <span className="muted small">{p.kind_name}</span>
        {p.agent ? <span className={css('pill')}>The agent uses it</span> : null}
      </div>
      {p.base_url ? (
        <div className={css('endpoint-url')}>
          <code>{p.base_url}</code>
        </div>
      ) : null}
      <p className="muted small">
        {p.active ? '' : 'Off · '}
        {p.models ? `${p.models} model${p.models === 1 ? '' : 's'}` : 'No models known yet'} · {p.keys.length} key
        {p.keys.length === 1 ? '' : 's'}
      </p>
      {p.keys.map((k) => (
        <KeyLine key={k.id} k={k} done={done} />
      ))}
      <div className="row" style={{ marginTop: 8 }}>
        <button className="btn small" onClick={() => setEditing((e) => !e)}>
          Edit
        </button>
        <button className="btn small" onClick={() => void put({ active: !p.active })}>
          {p.active ? 'Switch off' : 'Switch on'}
        </button>
        <button
          className="btn small quiet danger"
          onClick={() => {
            void sure(`Remove ${p.name} and its keys?`).then((yes) => {
              if (yes) void api<ProvidersData>(`${PATH}/${p.id}`, { method: 'DELETE' }).then(done, failed);
            });
          }}
        >
          Remove
        </button>
      </div>
      {editing && (
        <div className={css('grid2')} style={{ marginTop: 8 }}>
          <Field label="Name">
            <input type="text" autoComplete="off" value={name} onChange={(e) => setName(e.target.value)} />
          </Field>
          {p.kind !== 'anthropic' && (
            <Field label="Address">
              <input type="text" autoComplete="off" value={url} onChange={(e) => setUrl(e.target.value)} />
            </Field>
          )}
          <div className="row" style={{ alignItems: 'end' }}>
            <button
              className="btn small primary"
              onClick={() => void put({ name, base_url: url }).then(() => setEditing(false))}
            >
              Save
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

/** One capability's line of What makes what: the models that make it, each with its keys. */
function CapabilityLine({ c }: { c: Capability }) {
  return (
    <tr data-testid={`capability-${c.capability}`}>
      <td>
        <strong>{c.words}</strong>
      </td>
      <td className="small">
        {c.state === 'none' || !c.models.length ? (
          <span className="muted">Nothing makes this yet: add a provider key</span>
        ) : (
          c.models.map((m) => (
            <div key={m.id}>
              {m.name}
              {m.keys.length ? (
                <span className="muted">
                  {' · ' + m.keys.map((k) => k.label + (k.mode === 'test' ? ' (test key)' : '')).join(', ')}
                </span>
              ) : null}
            </div>
          ))
        )}
      </td>
    </tr>
  );
}

/** What makes what: each kind of work and the providers' models (and their keys) that make it. Read only: a key added
 * or switched off above changes it. */
function WhatMakesWhat({ version }: { version: unknown }) {
  const [data, setData] = useState<CoverageData | null>(null);
  const [problem, setProblem] = useState('');
  useEffect(() => {
    let live = true;
    api<CoverageData>(PATH + '/capabilities').then(
      (got) => live && (setData(got), setProblem('')),
      (e: Error) => live && setProblem(e.message),
    );
    return () => {
      live = false;
    };
  }, [version]);
  if (problem) return <p className="small error">What makes what could not be read: {problem}</p>;
  if (!data) return null;
  const none = data.capabilities.filter((c) => c.state === 'none').length;
  return (
    <div className={css('card')} data-testid="what-makes-what" style={{ marginTop: 18 }}>
      <div className={css('card-head')}>
        <h2>What makes what</h2>
        <span className="muted small">
          {none ? `Nothing makes ${none} kind${none === 1 ? '' : 's'} of work yet` : 'Every kind of work has a model'}
        </span>
      </div>
      <p className="muted small">
        Each kind of work and the providers&apos; models that make it, from the keys above. A model with only test keys
        makes test results.
      </p>
      <div className={css('table-wrap')}>
        <table style={{ width: '100%' }}>
          <thead>
            <tr>
              <th>Work</th>
              <th>Models and their keys</th>
            </tr>
          </thead>
          <tbody>
            {data.capabilities.map((c) => (
              <CapabilityLine key={c.capability} c={c} />
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export function ProvidersPart({ data, refresh }: Props) {
  const [shown, setShown] = useState(data); // what the last change answered, until the section is asked again
  const [from, setFrom] = useState(data);
  if (from !== data) {
    setFrom(data);
    setShown(data);
  }
  const [adding, setAdding] = useState(false);
  const done = (got: ProvidersData) => {
    setShown(got);
    void refresh();
  };
  return (
    <>
      <div className={css('card-head')} style={{ marginTop: 18 }}>
        <h2>Providers</h2>
        <button className="btn small primary" onClick={() => setAdding(true)}>
          Add key
        </button>
      </div>
      <p className="muted small">
        Every model service is a provider with one or more keys. Add a key and its models appear by themselves; jobs are
        spread over healthy keys, moving on from a key that is refused.
      </p>
      {adding && <AddKey data={shown} close={() => setAdding(false)} done={done} />}
      {Object.keys(ONE_ONLY_CARDS).flatMap((kind) =>
        shown.providers
          .filter((p) => p.kind === kind)
          .map((p) => <OneOnlyCard key={p.id} p={p} data={shown} done={done} />),
      )}
      <ClaudeAccounts />
      {/* Claude on this PC and Anthropic are the Claude accounts above: each subscription and key listed there */}
      {shown.providers.map((p) =>
        CLAUDE_KINDS.includes(p.kind) || p.kind in ONE_ONLY_CARDS ? null : (
          <ProviderCard key={p.id} p={p} done={done} />
        ),
      )}
      {shown.providers.length ? null : <p className="muted small">None yet.</p>}
      <WhatMakesWhat version={shown} />
    </>
  );
}
