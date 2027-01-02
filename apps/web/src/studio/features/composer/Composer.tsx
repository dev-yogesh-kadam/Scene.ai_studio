// The quick composer on Home and in the Canvas panel: a prompt, the few settings that matter most, and Generate.
// Everything else uses the workflow's own defaults; the Create page has the full form.

import { shownCredits } from '../../../common/format';
import {
  AskForMore,
  limitStopOf,
  priceProblem,
  priceWords,
  quoteStop,
  useLimitsRev,
  type LimitStop,
} from '../credits/credits';
import { useQueryClient } from '@tanstack/react-query';
import { forwardRef, useCallback, useEffect, useImperativeHandle, useRef, useState } from 'react';
import { Link } from 'react-router';
import { api } from '../../../common/api';
import { ask } from '../../../common/components/Dialog';
import type { Item } from '../../../common/media/item';
import { JOBS } from '../../live';
import { useUser } from '../../session';
import {
  byRole,
  jobSettings,
  withStartFrame,
  lengthChoices,
  loadCatalog,
  noneLeft,
  needCredits,
  loadWorkflow,
  newForm,
  optionsShown,
  pickerEntries,
  submitJob,
  GENERATOR,
  warningsOf,
  type JobForm,
  type Quote,
  type Catalog,
  type WorkflowRow,
} from '../jobs/jobForm';
import { LockedButton, LockedOptions, useModelsRev } from '../jobs/LockedModel';
import { useGenerationQuote } from '../jobs/useGenerationQuote';
import { newSubmission, submitGeneration } from '../jobs/submitGeneration';
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/components/Shared3.module.css';
import css1 from './Composer.module.css';
import { userPrefs } from '../../userPrefs';
const css = classesOf(css0, css1);

const KIND_LABEL: Record<string, string> = { video: 'Video', image: 'Image', audio: 'Audio' };
const FADED = { opacity: 0.45 }; // an older price while the new one is worked out: never shown as the price

export type ComposerHandle = {
  focus: () => void;
  setPrompt: (text: string) => void;
  setWorkflow: (id: string) => void; // a starter prompt picks the workflow it was priced with
};

type Props = {
  startFrom?: Item | null; // the library item a new video should start on (the canvas selection)
  projectId?: number | null; // the project new work is filed under
  onQueued?: () => void; // a job was added to the queue
  initialPrompt?: string; // put into the prompt box once the first workflow is loaded (Home's waiting first prompt)
};

export const Composer = forwardRef<ComposerHandle, Props>(function Composer(
  { startFrom = null, projectId = null, onQueued = () => {}, initialPrompt = '' },
  ref,
) {
  const client = useQueryClient();
  const credits = useUser().credits;
  const [catalog, setCatalog] = useState<WorkflowRow[]>([]);
  const [listed, setListed] = useState<Catalog | null>(null); // the whole answer: the locked models' words (Task 34)
  const [form, setForm] = useState<JobForm | null>(null);
  const [useStart, setUseStart] = useState(true);
  const [seenStart, setSeenStart] = useState(startFrom);
  const [note, setNote] = useState('');
  const [stopped, setStopped] = useState<LimitStop | null>(null); // the limit a refused Generate named (Ask for more)
  const [sending, setSending] = useState(false);
  const press = useRef(newSubmission()).current; // one press of Generate, one job (Task 41)
  const [off, setOff] = useState(false);
  const promptBox = useRef<HTMLTextAreaElement>(null);
  const modelBox = useRef<HTMLSelectElement>(null);
  // What is typed is the box's own: it stays when the workflow changes, and can be typed before one is loaded.
  const [text, setText] = useState(initialPrompt);
  const prompt = form && byRole(form.wf, 'prompt');
  if (seenStart !== startFrom) {
    setSeenStart(startFrom); // a new selection: offer to start on it again
    setUseStart(true);
  }
  const firstFrame = form && form.wf.refs.find((r) => r.id === form.wf.slots.first_frame);

  const select = useCallback(async (id: string) => {
    setForm(newForm(await loadWorkflow(id)));
    setNote('');
  }, []);

  const modelsRev = useModelsRev(); // an organization's model choice changed: the list again (Task 34)
  useEffect(() => {
    loadCatalog(projectId)
      .then((list) => {
        const usable = list.workflows.filter((w) => !w.error && KIND_LABEL[w.kind]); // an upscaler has no prompt to type here
        setCatalog(usable);
        setListed(list);
        setOff(false);
        if (!usable.some((w) => !w.locked)) {
          setOff(true);
          setNote(
            (usable.length ? needCredits(list, userPrefs.studio().kind || 'video') : '') || // the kind used last (Task 34)
              noneLeft(list, 'video') ||
              'No models yet. An admin adds a provider key in the console, then reload.',
          );
          return;
        }
        // The workflow the user picked last (or the studio's default, when one is set). With neither, none is picked
        // for them: they choose it in the Workflow cell.
        const kind = userPrefs.studio().kind || 'video';
        const last = userPrefs.studio().workflows[kind] || list.default || '';
        if (usable.some((w) => w.id === last && !w.locked)) return select(last); // never a locked one (Task 34)
      })
      .catch((e: Error) => setNote(e.message));
  }, [select, projectId, modelsRev]);

  useImperativeHandle(ref, () => ({
    focus: () => promptBox.current?.focus(),
    setPrompt: setText,
    setWorkflow: (id: string) => void select(id).catch((e: Error) => setNote(e.message)),
  }));

  // The job: the form, what is typed in the prompt box, and the project new work is filed under.
  const settingsOf = useCallback(
    (f: JobForm): JobForm => {
      const box = byRole(f.wf, 'prompt');
      return { ...f, projectId: projectId ?? null, values: box ? { ...f.values, [box.id]: text } : f.values };
    },
    [projectId, text],
  );

  // The price, after every change and when the balance changes: each answer belongs to the settings it was asked
  // for (useGenerationQuote, Task 41).
  const limitsRev = useLimitsRev(); // a module's credit limit changed: priced again (Task 14)
  const startItem = useStart && firstFrame ? startFrom : null; // the frame it starts on, made a reference on Generate
  const pricedSettings = (f: JobForm) =>
    startItem && firstFrame ? withStartFrame(jobSettings(settingsOf(f)), firstFrame.id, startItem.name) : jobSettings(settingsOf(f));
  // the settings are the price's identity; a new balance or limit asks again for the same settings (a press waiting
  // for the price goes on with the new answer)
  const key = form && JSON.stringify(pricedSettings(form));
  const pricing = useGenerationQuote<Quote>(
    key,
    (k, signal) => api<Quote>('/api/estimate', { method: 'POST', json: JSON.parse(k) as unknown, signal }),
    undefined,
    JSON.stringify([credits, limitsRev]),
  );
  const quote = pricing.state === 'failed' ? null : pricing.quote;
  const ready = pricing.state === 'ready';
  const shownNote = note || (pricing.state === 'failed' ? pricing.error : ready && quote ? priceProblem(quote) : '');

  const short = ready && quote ? !!priceProblem(quote) : false;
  const generate = async () => {
    // no models (none set up, or the list failed): the note already says why
    if (off || !catalog.length) return;
    setNote('');
    setStopped(null);
    if (!form) {
      // never picked for them: point at the Model cell
      setNote('Choose a model first.');
      modelBox.current?.focus();
      return;
    }
    if (short || sending) return;
    if (pricing.state === 'failed') return pricing.retry(); // no price: asked again, nothing sent
    if (prompt && !text.trim()) return setNote('Write a prompt first.');
    const item = useStart && firstFrame ? startFrom : null;
    if (form.wf.refs.some((r) => !r.optional && !(item && r.id === firstFrame?.id))) {
      return setNote('This model needs reference files. Add them on the Create page.');
    }
    const hits = warningsOf({ ...form, clips: 1 });
    if (
      hits.length &&
      !(await ask({
        title: 'Generate anyway?',
        confirm: 'Generate',
        message: hits.map((h) => h.message).join('\n') + `\n\nEstimated time: ${quote?.text || 'unknown'}`,
      }))
    )
      return;
    if (press.busy) return; // a double click: the first press is on its way (and owns "sending")
    setSending(true);
    try {
      const priced = settingsOf(form);
      const made = await submitGeneration({
        slot: press,
        key: JSON.stringify({ settings: pricedSettings(form), start: item ? item.id : null }),
        // Generate while pricing waits for the price; after a failure it asks again and sends nothing
        price: async () => {
          const q = await pricing.settled();
          const problem = q ? priceProblem(q) : '';
          if (problem) throw new Error(problem);
          return q ? q.credits : null;
        },
        send: async (extra) => {
          let job = priced;
          if (item && firstFrame) {
            const ref = await api<{ comfy_name: string; name: string }>(`/api/library/${item.id}/reference`, {
              method: 'POST',
            });
            job = { ...job, refs: { [firstFrame.id]: { existing: ref.comfy_name, name: ref.name } } };
          }
          return submitJob(job, extra, GENERATOR);
        },
      });
      if (made) {
        void client.invalidateQueries({ queryKey: JOBS });
        onQueued();
      }
    } catch (e) {
      setNote((e as Error).message);
      setStopped(limitStopOf(e));
    }
    setSending(false);
  };

  // `priced`: "resolution" or "quality", for a choice that changes the price: each option then says what it costs.
  const cell = (
    name: string,
    choices: { id: string | number; label: string }[],
    current: unknown,
    onPick: (value: string) => void,
    priced?: 'resolution' | 'quality',
  ) => {
    const prices = (priced && quote?.choices?.[priced]) || {};
    return (
      <label key={name} className={css('cell')}>
        <span>{name}</span>
        <select value={String(current)} onChange={(e) => onPick(e.target.value)}>
          {choices.map((c) => (
            <option key={String(c.id)} value={String(c.id)}>
              {c.label + (prices[String(c.id)] != null ? ` · ${shownCredits(prices[String(c.id)])} cr` : '')}
            </option>
          ))}
        </select>
      </label>
    );
  };

  // The Workflow cell: every model, each a workflow of its own.
  const cells = [
    catalog.length > 0 && (
      <label key="Workflow" className={css('cell model')}>
        <span>Model</span>
        <select
          ref={modelBox}
          value={form ? form.wf.id : ''}
          onChange={(e) => e.target.value && void select(e.target.value).catch((err: Error) => setNote(err.message))}
        >
          {!form && (
            <option value="" disabled>
              Choose a model…
            </option>
          )}
          {pickerEntries(
            catalog.filter((w) => !w.locked),
            (w) => `${KIND_LABEL[w.kind] || w.kind} · ${w.title}`,
          ).map((e) => (
            <option key={e.value} value={e.value}>
              {e.label}
            </option>
          ))}
          <LockedOptions
            rows={catalog}
            label={(w) => `${KIND_LABEL[w.kind] || w.kind} · ${w.title}`}
            need={catalog.some((w) => !w.locked) ? '' : needCredits(listed, userPrefs.studio().kind || 'video')}
          />
        </select>
      </label>
    ),
    catalog.some((w) => w.locked) && (
      <div key="Locked" className={css('cell')}>
        <LockedButton rows={catalog} list={listed} project={projectId} />
      </div>
    ),
  ];
  if (form) {
    const wf = form.wf;
    const set = (patch: Partial<JobForm>) => setForm({ ...form, ...patch });
    const sizes = wf.resolutions.map((r) => ({ id: r, label: r + 'p' }));
    if (wf.size) {
      cells.push(cell('Resolution', sizes, form.resolution, (r) => set({ resolution: Number(r) }), 'resolution'));
      cells.push(
        cell(
          'Orientation',
          ['landscape', 'portrait', 'square'].map((o) => ({ id: o, label: o[0].toUpperCase() + o.slice(1) })),
          form.orientation,
          (o) => set({ orientation: o }),
        ),
      );
    }
    const res = byRole(wf, 'resolution');
    if (res)
      cells.push(
        cell(
          'Resolution',
          sizes,
          form.values[res.id],
          (r) => set({ values: { ...form.values, [res.id]: Number(r) } }),
          'resolution',
        ),
      );
    const dur = byRole(wf, 'duration');
    if (dur) {
      const lengths = lengthChoices(Number(form.values[dur.id]), wf.seconds);
      cells.push(
        cell(
          'Length',
          lengths.map((d) => ({ id: d, label: d + ' s' })),
          form.values[dur.id],
          (d) => set({ values: { ...form.values, [dur.id]: Number(d) } }),
        ),
      );
    }
    for (const o of optionsShown(form)) {
      cells.push(
        cell(
          o.label,
          o.choices,
          form.options[o.id],
          (id) => set({ options: { ...form.options, [o.id]: id } }),
          o.id === 'quality' ? 'quality' : o.id === 'resolution' ? 'resolution' : undefined,
        ),
      );
    }
  }

  return (
    <div className={css('composer' + (off ? ' off' : ''))} role="group" aria-label="Composer">
      <div className={css('composer-start')}>
        {startFrom && firstFrame && (
          <label className="check">
            <input type="checkbox" checked={useStart} onChange={(e) => setUseStart(e.target.checked)} />
            {(startFrom.kind === 'video' ? 'Continue from the end of ' : 'Start on ') + startFrom.name}
          </label>
        )}
      </div>
      <textarea
        ref={promptBox}
        rows={2}
        aria-label="Prompt"
        placeholder="Describe the shot"
        data-keep-typed=""
        value={text}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) void generate();
        }}
      />
      <div className={css('composer-foot')}>
        <div className={css('readout')}>
          {cells}
          {form && (
            <Link className={css('cell link')} to="/create" title="Open the full form on the Create page">
              <span>More</span>
              All settings
            </Link>
          )}
        </div>
        <button
          className="btn generate"
          title={`${quote?.text ? quote.text + ' · ' : ''}Generate (Ctrl or ⌘ + Enter)`}
          disabled={short || sending}
          onClick={() => void generate()}
        >
          <span>{sending ? 'Sending…' : 'Generate'}</span>
          <span className="cost" style={ready ? undefined : FADED}>
            {quote ? priceWords(quote) : ''}
          </span>
        </button>
      </div>
      <p className="error notice" data-testid="composer-note">
        {shownNote}{' '}
        {!note && pricing.state === 'failed' && (
          <button className="btn small quiet" onClick={pricing.retry}>
            Try again
          </button>
        )}
        <AskForMore
          stop={
            !shownNote ? null : (stopped ?? (quote && shownNote === priceProblem(quote) ? quoteStop(quote) : null))
          }
        />
      </p>
    </div>
  );
});
