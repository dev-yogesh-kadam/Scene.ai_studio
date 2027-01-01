import { lazy, Suspense, useState, useEffect, useRef } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '../../../common/api';
import { ask } from '../../../common/components/Dialog';
import { Icon } from '../../../common/components/Icon/Icon';
import { popover } from '../../../common/components/Popover';
import { cx } from '../../../common/cx';
import { openPremiere } from '../../../common/media/PremiereExport';
import { EFFORT_NAMES } from '../../features/agent/chat';
import cs from '../../features/agent/Composer.module.css';
import { claudeLabel, offeredModel } from '../../features/agent/claudeModels';
import { ChatMenu, PRO, presetChoice, type ChatModels } from '../../features/agent/Pickers';
import { shownCredits } from '../../../common/format';
import s from './Director.module.css';

// Task 53: what needs attention, fetched with the panel (never on the studio's first load)
const Attention = lazy(() => import('./Attention'));

// Scene Director is the project's master agent. You talk to it; what it decides is done at once: it creates modules
// and sends instructions to their agents. Only a module agent's priced plan waits for your approval (on its card).
type Asset = { id: number; name: string; kind: string };
type Task = {
  module: number;
  name: string;
  instruction: string;
  plan?: number | string;
  status: string;
  reply?: string;
  cost?: number;
  steps?: string[];
  done?: number;
  result?: number;
  kind?: string;
  manual?: boolean;
  paused?: boolean;
};
type Message = { question: string; reply: string; cost: number };
type Run = {
  id: string;
  brief: string;
  status: string;
  modules: Task[];
  events: string[];
  chatCost?: number;
  chat?: Message[];
};
type Snapshot = { run: Run | null; assets: Asset[]; history: { id: string; brief: string; status: string }[] };
const labels: Record<string, string> = {
  idle: 'Ready',
  queued: 'Queued',
  planning: 'Planning',
  review: 'Approve plan',
  ready: 'Plan ready',
  running: 'Working',
  done: 'Done',
  failed: 'Failed',
  input: 'Needs input',
  paused: 'Paused',
  stopped: 'Stopped',
  pilot: 'Waiting',
  manual: 'Manual',
  launch: 'Starting',
};
const status = (m: Task) => (m.manual ? 'manual' : m.paused ? 'paused' : m.status);

// The Director's own model and effort, picked as in the agent's model menu (its Chat tab) and kept on this device; until
// one is picked, Pro's model and effort (Opus 5.5 at medium), as the agent's.
type AgentStatus = {
  online: boolean;
  model?: string;
  models?: string[];
  prices?: Record<string, number>;
  by_tokens?: string[];
  efforts?: Record<string, { levels: string[]; default: string | null }>;
  hosted?: { id: string; name: string }[];
};
type Choice = { model?: string; effort?: Record<string, string> };
/** Named anew on 26 Dec 2026 (Task 17): a choice kept under the old name is ignored and removed, so it starts on Pro. */
const CHOICE = 'scene-director-model-v2';
const OLD_CHOICE = 'scene-director-model';
/** Also Home's mode button (Task 25): a mode picked there is this choice, kept on this device. */
export function useDirectorModel() {
  const { data, isPending } = useQuery({
    queryKey: ['director-agent-status'],
    queryFn: () => api<AgentStatus>('/api/agent/status'),
    staleTime: 120000,
  });
  const [choice, setChoice] = useState<Choice>(() => {
    try {
      localStorage.removeItem(OLD_CHOICE);
      return JSON.parse(localStorage.getItem(CHOICE) || '{}') as Choice;
    } catch {
      return {};
    }
  });
  const list = (data?.online ? data.models || [] : []).filter(offeredModel); // never a Fable model
  const pro = presetChoice(PRO, list);
  const current = choice.model && list.includes(choice.model) ? choice.model : pro?.name || data?.model || null;
  useEffect(() => {
    try {
      localStorage.setItem(CHOICE, JSON.stringify(choice));
    } catch {
      // no storage: the choice lasts until the page is left
    }
  }, [choice]);
  const services = Object.fromEntries((data?.hosted || []).map((h) => [h.id, h.name]));
  const shown = (name: string) => {
    const [sid, ...rest] = name.split('/');
    if (sid === 'claude' && rest.length) return claudeLabel(name); // "Opus 5.5"
    return rest.length && services[sid] ? `${rest.join('/')} · ${services[sid]}` : name;
  };
  const efforts = data?.efforts || {};
  const effortsOf = (name: string | null) => (name && efforts[name]) || { levels: [] as string[], default: null };
  const effortOf = (name: string | null) => {
    const { levels, default: recommended } = effortsOf(name);
    const picked = (name && choice.effort?.[name]) || '';
    if (levels.includes(picked)) return picked;
    if (pro && name === pro.name && levels.includes(pro.effort)) return pro.effort; // Pro's effort, not the model's own
    return recommended && levels.includes(recommended) ? recommended : '';
  };
  const chat: ChatModels = {
    models: { list, current, prices: data?.prices || {}, byTokens: data?.by_tokens || [], efforts, shown },
    effortsOf,
    effortOf,
    setModel: (name: string) => setChoice((prev) => ({ ...prev, model: name })),
    // after setModel when a level of another model is picked: the updates run in order
    setEffort: (level: string) =>
      setChoice((prev) => {
        const name = prev.model && list.includes(prev.model) ? prev.model : current;
        return name ? { ...prev, model: name, effort: { ...prev.effort, [name]: level } } : prev;
      }),
    priceText: (name: string | null) =>
      name && data?.prices?.[name]
        ? `${shownCredits(data.prices[name])} cr a message`
        : name && data?.by_tokens?.includes(name)
          ? 'Charged by tokens'
          : 'Free',
  };
  // settled: the studio said which models it offers (or could not): a message sent now goes with the right model
  return { chat, model: current, effort: effortOf(current), settled: !isPending };
}

function ModelButton({ chat }: { chat: ChatModels }) {
  const button = useRef<HTMLButtonElement>(null);
  const { models } = chat;
  const effort = chat.effortOf(models.current);
  if (!models.list.length) return null;
  const label =
    `Director model: ${models.shown(models.current || '')}` +
    (effort ? `, effort ${EFFORT_NAMES[effort] || effort}` : '');
  return (
    <button
      ref={button}
      type="button"
      className={cx(cs['agent-model-btn'], s.model)}
      aria-haspopup="menu"
      title={label}
      onClick={() =>
        button.current &&
        popover(button.current, (close) => <ChatMenu chat={chat} close={close} />, cx(cs['pin-pop'], cs['model-pop']), {
          around: button.current.closest<HTMLElement>(`.${s.composer}`),
        })
      }
    >
      {/* named by what it shows, "Director model" first for a screen reader (label in name, Task 23's axe run) */}
      <span className="sr-only">Director model: </span>
      <span className={cs['agent-model-name']}>{models.shown(models.current || '')}</span>
      {effort && <span className={cs['agent-model-effort']}>{EFFORT_NAMES[effort] || effort}</span>}
      <Icon name="down" />
    </button>
  );
}

export function useDirector(project: number, enabled: boolean) {
  const client = useQueryClient();
  const url = '/api/director/' + project;
  const query = useQuery({
    queryKey: ['director', project],
    queryFn: () => api<Snapshot>(url),
    enabled,
    refetchInterval: (q) => (q.state.data?.run?.status === 'running' ? 2200 : false),
  });
  const run = query.data?.run;
  const changes = run?.modules.map((m) => m.module + ':' + m.result).join(',');
  useEffect(() => {
    if (changes) void client.invalidateQueries({ queryKey: ['library', 'project'] });
  }, [changes, client]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [open, setOpen] = useState(true);
  const request = async <T,>(fn: () => Promise<T>) => {
    setBusy(true);
    setError('');
    try {
      return await fn();
    } catch (e) {
      setError((e as Error).message);
      setOpen(true);
    } finally {
      setBusy(false);
    }
  };
  const act = async (action: string, module?: number) => {
    if (!run) return;
    if (
      action === 'stop' &&
      !(await ask({
        title: 'Stop all modules?',
        message: 'No new work will start. Jobs already queued may finish and incur charges.',
        confirm: 'Stop all',
        danger: true,
      }))
    )
      return;
    return request(async () => {
      await api(url + '/control', {
        method: 'POST',
        json: {
          id: run.id,
          action,
          module,
          reviewed:
            action === 'approve'
              ? run.modules
                  .filter((m) => m.status === 'review' && !m.manual && !m.paused && (!module || module === m.module))
                  .map((m) => m.plan)
              : undefined,
        },
      });
      await query.refetch();
      return true;
    });
  };
  return { url, run, busy, error, open, setOpen, request, act, query, project };
}
type Control = ReturnType<typeof useDirector>;

export function DirectorBar({ d }: { d: Control }) {
  const { run, busy, act } = d;
  const working = run?.modules.filter((m) => !['idle', 'stopped'].includes(m.status)) || [];
  const done = working.filter((m) => m.status === 'done').length;
  const outputs = run?.modules.filter((m) => m.result) || [];
  if (!run || !working.length) return null;
  return (
    <div className={s.bar}>
      <div className="row">
        <button className="btn" aria-expanded={d.open} onClick={() => d.setOpen(!d.open)}>
          <Icon name="gem" className={s.mark} /> Scene Director
        </button>
        <span className="muted small">
          {done}/{working.length} modules done
        </span>
        <span className="grow" />
        {run.status === 'running' && (
          <button className="btn small quiet" disabled={busy} onClick={() => void act('stop')}>
            Stop all
          </button>
        )}
        {outputs.length > 0 && (
          <a className="btn small" href={d.url + '/' + run.id + '/download'} download>
            Download results
          </a>
        )}
      </div>
      <progress max={working.length} value={done} aria-label="Completed modules" />
    </div>
  );
}

// A module's state under its card, while the Director has given it work.
export function TaskInfo({ d, id }: { d: Control; id: number }) {
  const m = d.run?.modules.find((v) => v.module === id);
  if (!m || m.status === 'idle') return null;
  return (
    <div className={s.task} onClick={(e) => e.stopPropagation()}>
      <div className="row">
        <b className={s.badge} data-status={status(m)}>
          {labels[status(m)] || m.status}
        </b>
        <span className="grow" />
        {m.steps?.length ? (
          <small>
            {m.done || 0}/{m.steps.length} {m.steps.length === 1 ? 'task' : 'tasks'}
          </small>
        ) : null}
      </div>
      {m.steps?.length ? <progress value={m.done || 0} max={m.steps.length} aria-label="Completed tasks" /> : null}
      <div className="row">
        {m.status === 'review' && !m.manual && !m.paused && d.run?.status !== 'stopped' && (
          <button className="btn small primary" disabled={d.busy} onClick={() => void d.act('approve', id)}>
            Approve · {shownCredits(m.cost)} cr
          </button>
        )}
        {m.result && (
          <a className="btn small" href={'/api/library/' + m.result + '/file?download=true'} download>
            Download
          </a>
        )}
        {m.result && m.kind === 'video' && (
          <button className="btn small" onClick={() => openPremiere(m.result!, m.name)}>
            Premiere XML
          </button>
        )}
      </div>
    </div>
  );
}

/** `brief`: a message handed over from Home's slate (Task 25), sent once as if typed here; it stays in the box when it
 *  could not be sent. `onHanded`: told when it is taken, so a reload does not send it again. */
export function DirectorPanel({
  d,
  onOpen,
  brief,
  onHanded,
}: {
  d: Control;
  onOpen: (id: number, query?: string) => void;
  brief?: string;
  onHanded?: () => void;
}) {
  const { run, busy, request } = d;
  const [text, setText] = useState(brief ?? '');
  const [pending, setPending] = useState<Message[]>([]); // answers kept only here (no module was touched)
  const [width, resize] = useState(392);
  const scroll = useRef<HTMLDivElement>(null);
  const brain = useDirectorModel();
  const chat = [...(run?.chat || []), ...pending];
  const send = (question: string) =>
    request(async () => {
      const answer = await api<{ reply: string; cost: number; run: boolean }>(d.url + '/message', {
        method: 'POST',
        json: { brief: question, model: brain.model, effort: brain.effort },
      });
      if (answer.run) {
        setPending([]);
        await d.query.refetch();
      } else setPending((list) => [...list, { question, reply: answer.reply, cost: answer.cost }]);
      setText('');
    });
  useEffect(() => {
    if (scroll.current) scroll.current.scrollTop = scroll.current.scrollHeight;
  }, [chat.length]);
  // The brief from Home goes once the Director's model is known, as the person would send it.
  const handed = useRef(false);
  useEffect(() => {
    if (!brief || handed.current || !brain.settled) return;
    handed.current = true;
    onHanded?.();
    void send(brief);
    // sent once, with the model chosen then; `send` is a new function each time
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [brief, brain.settled]);
  const submit = () => {
    const value = text.trim();
    if (!busy && value) void send(value);
  };
  const working = run?.modules.filter((m) => m.status !== 'idle') || [];
  const modulesBox = useRef<HTMLDetailsElement>(null);
  const toCard = () => {
    // a plan waiting for Approve in the Director's production: its card, under "Modules at work"
    if (!modulesBox.current) return;
    modulesBox.current.open = true;
    modulesBox.current.scrollIntoView({ block: 'nearest' });
  };
  return (
    <aside hidden={!d.open} className={s.panel} style={{ width }} aria-label="Scene Director">
      <div
        className={s.handle}
        onPointerDown={(e) => {
          e.currentTarget.setPointerCapture(e.pointerId);
        }}
        onPointerMove={(e) => {
          if (e.currentTarget.hasPointerCapture(e.pointerId)) resize(Math.max(320, Math.min(520, width - e.movementX)));
        }}
      />
      <div className={s.head}>
        <b>
          <Icon name="gem" className={s.mark} /> Scene Director
        </b>
        <span className="grow" />
        <button className="icon-btn" aria-label="Close Director" onClick={() => d.setOpen(false)}>
          <Icon name="close" />
        </button>
      </div>
      <div ref={scroll} className={s.body}>
        {d.query.error ? (
          <p role="alert" className="error">
            {d.query.error.message}
          </p>
        ) : null}
        {/* only while the panel shows: a closed panel is still mounted (hidden), and asks nothing */}
        {d.open && (
          <Suspense fallback={null}>
            <Attention
              project={d.project}
              version={working.map((m) => m.module + ':' + m.status).join(',')}
              onOpen={(id, query) => onOpen(id, query)}
              onDirector={toCard}
            />
          </Suspense>
        )}
        {!chat.length && (
          <div className={s.intro}>
            <h3>Direct your modules</h3>
            <p>
              Tell Scene Director what you need. It creates modules and gives their agents instructions, and tells you
              how they are doing.
            </p>
            <div className={s.prompts}>
              <button disabled={busy} onClick={() => void send('Where are we?')}>
                Where are we?
              </button>
            </div>
          </div>
        )}
        {chat.map((entry, i) => (
          <div key={i} className={s.turn}>
            <p>{entry.question}</p>
            <div>{entry.reply}</div>
          </div>
        ))}
        {working.length > 0 && (
          <details ref={modulesBox} open={working.some((m) => !['done', 'stopped'].includes(m.status))}>
            <summary>Modules at work · {working.length}</summary>
            {working.map((m) => (
              <div key={m.module} className={s.box}>
                <div className="row">
                  <b className="grow">{m.name}</b>
                  <span className={s.badge} data-status={status(m)}>
                    {labels[status(m)] || m.status}
                  </span>
                </div>
                {m.reply && <p>{m.reply}</p>}
                <div className="row">
                  {m.status === 'review' && !m.manual && !m.paused && (
                    <button
                      className="btn small primary"
                      disabled={busy}
                      onClick={() => void d.act('approve', m.module)}
                    >
                      Approve · {shownCredits(m.cost)} cr
                    </button>
                  )}
                  <button className="btn small quiet" onClick={() => onOpen(m.module)}>
                    Open module <Icon name="open" />
                  </button>
                </div>
              </div>
            ))}
          </details>
        )}
      </div>
      {d.error && (
        <p role="alert" className={'error ' + s.alert}>
          {d.error}
        </p>
      )}
      <div className={s.composer}>
        <textarea
          rows={2}
          aria-label="Message to Scene Director"
          data-keep-typed=""
          maxLength={4000}
          placeholder="Tell Scene Director what you need…"
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              submit();
            }
          }}
        />
        <div className={s.actions}>
          <span className="grow" />
          <ModelButton chat={brain.chat} />
          <button
            className="send-btn"
            disabled={busy || !text.trim()}
            title="Send to Scene Director"
            aria-label="Send to Scene Director"
            onClick={submit}
          >
            <Icon name="arrowup" />
          </button>
        </div>
      </div>
    </aside>
  );
}
