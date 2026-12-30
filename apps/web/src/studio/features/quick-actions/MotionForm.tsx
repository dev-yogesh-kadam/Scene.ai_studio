// The form of one motion template in Quick actions: its fields, the video it is laid over (the one selected on the
// canvas), and Render. Motion graphics are drawn from HTML templates and rendered on the studio's own machine; they are
// priced by the second of video, like everything else that is made.

import { useQueryClient } from '@tanstack/react-query';
import { shownCredits } from '../../../common/format';
import { useRef, useState } from 'react';
import { motionRender, type MotionField, type MotionTemplate } from '@scene/shared/api/make';
import { api } from '../../../common/api';
import { SETTINGS_CHANGED, useGenerationQuote } from '../jobs/useGenerationQuote';
import { newSubmission, submitGeneration } from '../jobs/submitGeneration';
import { Field } from '../../../common/components/AuthForm';
import { Icon } from '../../../common/components/Icon/Icon';
import { cx } from '../../../common/cx';
import type { Item } from '../../../common/media/item';
import { JOBS } from '../../live';
import { AskForMore, limitStopOf, type LimitStop } from '../credits/credits';
import s from './QuickActions.module.css';
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/components/Shared.module.css';
import css1 from '../../../common/components/Shared3.module.css';
const css = classesOf(css0, css1);

const capital = (text: unknown) => String(text)[0].toUpperCase() + String(text).slice(1);

/** What a render would cost, shown on its button ('' while nothing can be priced yet: the form is not filled in), and
 *  the price itself for Render (useGenerationQuote, Task 41: each answer belongs to the body it was asked for). */
export function useMotionCost(body: unknown) {
  const pricing = useGenerationQuote<{ credits: number }>(
    JSON.stringify(body),
    (key, signal) => api<{ credits: number }>('/api/motion/estimate', { method: 'POST', body: key, signal }),
    300,
  );
  const quote = pricing.state === 'failed' ? null : pricing.quote;
  const text = !quote ? '' : quote.credits ? `${shownCredits(quote.credits)} cr` : 'Free';
  return {
    text,
    faded: pricing.state !== 'ready',
    settled: pricing.settled,
    /** why pricing failed ('' when it did not), and Try again */
    error: pricing.error,
    retry: pricing.retry,
  };
}

/** Pricing failed: the reason and Try again, as Quick actions shows it (no number). */
export function PriceFailed({ cost }: { cost: MotionCost }) {
  if (!cost.error) return null;
  return (
    <p className={cx('error notice', s.notice)} data-testid="motion-price-failed">
      {cost.error}{' '}
      <button className="btn small quiet" onClick={cost.retry}>
        Try again
      </button>
    </p>
  );
}
export type MotionCost = ReturnType<typeof useMotionCost>;

/** Sending a render: its button says so, then the note says it will appear on the canvas, or why it didn't go. Never
 *  charged more than the price shown, and one press is one render (submitGeneration, Task 41). */
export function useRender() {
  const client = useQueryClient();
  const [sending, setSending] = useState(false);
  const [note, setNote] = useState({ text: '', ok: false });
  const [stop, setStop] = useState<LimitStop | null>(null); // a limit stopped it: Ask for more beside the words
  const press = useRef(newSubmission()).current;
  const send = async (body: Record<string, unknown>, cost?: MotionCost) => {
    if (press.busy) return; // a double click: the first press is on its way (and owns "sending")
    setNote({ text: '', ok: false });
    setStop(null);
    setSending(true);
    try {
      const made = await submitGeneration({
        slot: press,
        key: JSON.stringify(body),
        price: cost
          ? async () => {
              const q = await cost.settled();
              return q ? q.credits : null;
            }
          : undefined,
        send: (fields) => motionRender({ ...body, ...fields }),
      });
      if (made) {
        void client.invalidateQueries({ queryKey: JOBS });
        setNote({ text: 'Rendering. It will appear on the canvas.', ok: true });
      }
    } catch (e) {
      const said = (e as Error).message;
      // this form's button is Render: the note names it
      setNote({ text: said === SETTINGS_CHANGED ? 'Settings changed while pricing: press Render again.' : said, ok: false });
      setStop(limitStopOf(e));
    }
    setSending(false);
  };
  return { sending, note, setNote, send, stop };
}

export function Sending() {
  return (
    <>
      <i className={css('cell-mark stepping')} /> Sending…
    </>
  );
}

function Input({
  field,
  value,
  onChange,
  onEnter,
}: {
  field: MotionField;
  value: unknown;
  onChange: (v: unknown) => void;
  onEnter: () => void;
}) {
  if (field.type === 'choice')
    return (
      <select aria-label={field.label} value={String(value)} onChange={(e) => onChange(e.target.value)}>
        {(field.choices ?? []).map((c) => (
          <option key={String(c)} value={String(c)}>
            {field.names?.[String(c)] || (typeof c === 'number' ? c + (field.unit || '') : capital(c))}
          </option>
        ))}
      </select>
    );
  return (
    <input
      type="text"
      maxLength={field.max || 200}
      placeholder={field.placeholder || ''}
      value={String(value ?? '')}
      aria-label={field.label}
      onChange={(e) => onChange(e.target.value)}
      onKeyDown={(e) => {
        if (e.key === 'Enter') onEnter();
      }}
    />
  );
}

export function MotionForm({
  template,
  source,
  project,
  onBack,
}: {
  template: MotionTemplate;
  source: Item | null; // the video selected on the canvas, or null
  project: number | null;
  onBack: () => void;
}) {
  const [values, setValues] = useState<Record<string, unknown>>(() =>
    Object.fromEntries(template.fields.map((f) => [f.id, f.default ?? ''])),
  );
  const over = template.needs === 'video' ? (source && source.kind === 'video' ? source : null) : null;
  const cost = useMotionCost({ template: template.id, values, source: over ? over.id : null });
  const render = useRender();
  const blocked = render.sending || (template.needs === 'video' && !over);
  const go = () => {
    if (blocked) return;
    void render.send({ template: template.id, values, source: over ? over.id : null, project_id: project }, cost);
  };
  return (
    <div className={s.quick}>
      <div className={s['quick-head']}>
        <button className="icon-btn" title="Back to quick actions" aria-label="Back to quick actions" onClick={onBack}>
          <Icon name="back" />
        </button>
        <b>{template.title}</b>
      </div>
      <div className={s['quick-body']}>
        <p className="muted small">{template.description}</p>
        {template.needs === 'video' && (
          <div className={cx(s['quick-source'], !over && s.missing)}>
            {over ? (
              <>
                Over <b>{over.name}</b>
              </>
            ) : (
              'Select a video on the canvas. This is laid over it.'
            )}
          </div>
        )}
        {template.fields.map((f) => (
          <Field key={f.id} label={f.label}>
            <Input
              field={f}
              value={values[f.id]}
              onChange={(v) => setValues((was) => ({ ...was, [f.id]: v }))}
              onEnter={go}
            />
          </Field>
        ))}
        <p className={cx(render.note.ok ? 'notice ok' : 'error notice', s.notice, render.note.ok && s.ok)}>
          {render.note.text}
        </p>
        <AskForMore stop={render.stop} />
        {!render.note.text && <PriceFailed cost={cost} />}
      </div>
      <div className={s['quick-foot']}>
        <button className={cx('btn generate', s.generate)} disabled={blocked} onClick={go}>
          <span>{render.sending ? <Sending /> : 'Render'}</span>
          <span className="cost" style={cost.faded ? { opacity: 0.45 } : undefined}>
            {cost.text}
          </span>
        </button>
      </div>
    </div>
  );
}
