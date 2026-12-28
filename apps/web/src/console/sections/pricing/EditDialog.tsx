// A window for the fields of one row of the Pricing section. A number left empty is sent as null. A field of type
// 'credits' is typed in credits (one decimal; `decimals: 2` for rates) and sent in stored units (Task 8): saved
// unchanged, it sends exactly what was stored.

import { useState, type ReactNode } from 'react';
import { Field } from '../../../common/components/AuthForm';
import { DialogHead, Modal } from '../../../common/components/Dialog';
import { sure } from '../shared/ui';
import { creditsInput, unitsFromTyped } from '../../../common/creditTyping';
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/components/Shared.module.css';
import css1 from '../../../common/components/Shared2.module.css';
import css2 from '../../../common/components/Shared3.module.css';
const css = classesOf(css0, css1, css2);

export type EditField = {
  id: string;
  label: string;
  type: 'text' | 'number' | 'check' | 'choice' | 'credits';
  hint?: string;
  decimals?: 1 | 2; // a 'credits' field: decimals a person may type (two for rates)
  choices?: { id: string; label: string }[];
};
export type Values = Record<string, unknown>;
export type Editing = {
  title: string;
  about?: string | null;
  fields: EditField[];
  values: Values;
  save: (values: Values) => Promise<unknown>;
  remove?: () => Promise<unknown>;
};

export function EditDialog({ editing, onClose }: { editing: Editing; onClose: () => void }) {
  const { title, about, fields, values, save, remove } = editing;
  const [state, setState] = useState<Values>(() =>
    Object.fromEntries(
      fields.map((f) => [
        f.id,
        f.type === 'check'
          ? !!values[f.id]
          : f.type === 'credits'
            ? creditsInput(values[f.id] as number | null | undefined)
            : (values[f.id] ?? ''),
      ]),
    ),
  );
  const [error, setError] = useState('');
  const set = (id: string, value: unknown) => setState((was) => ({ ...was, [id]: value }));
  const credits = (f: EditField) => {
    const found = unitsFromTyped(String(state[f.id]), {
      decimals: f.decimals ?? 1,
      was: values[f.id] as number | null | undefined,
    });
    if (found.error) throw new Error(`${f.label}: ${found.error}`);
    return found.units;
  };
  const read = () =>
    Object.fromEntries(
      fields.map((f) => [
        f.id,
        f.type === 'number'
          ? String(state[f.id]).trim() === ''
            ? null
            : Number(state[f.id])
          : f.type === 'credits'
            ? credits(f)
            : state[f.id],
      ]),
    );
  const run = (work: () => Promise<unknown>) => {
    let started: Promise<unknown>;
    try {
      started = work();
    } catch (e) {
      started = Promise.reject(e as Error);
    }
    return started.then(onClose, (e: Error) => setError(e.message));
  };
  const control = (f: EditField): ReactNode => {
    if (f.type === 'check')
      return (
        <label key={f.id} className="check">
          <input type="checkbox" checked={!!state[f.id]} onChange={(e) => set(f.id, e.target.checked)} />
          {f.label}
        </label>
      );
    return (
      <Field key={f.id} label={f.label}>
        {f.type === 'choice' ? (
          <select value={String(state[f.id])} onChange={(e) => set(f.id, e.target.value)}>
            {f.choices?.map((c) => (
              <option key={c.id} value={c.id}>
                {c.label}
              </option>
            ))}
          </select>
        ) : (
          <input
            {...(f.type === 'credits'
              ? { type: 'text', inputMode: 'decimal' as const }
              : { type: f.type, min: 0, step: 'any' })}
            style={{ width: '100%' }}
            placeholder={f.hint || ''}
            value={String(state[f.id])}
            onChange={(e) => set(f.id, e.target.value)}
          />
        )}
      </Field>
    );
  };
  return (
    <Modal onClose={onClose}>
      <DialogHead title={title} />
      {about && <p className="muted">{about}</p>}
      <div className={css('grid2')}>{fields.filter((f) => f.type !== 'check').map(control)}</div>
      {fields.filter((f) => f.type === 'check').map(control)}
      <p className="error notice">{error}</p>
      <div className={css('dialog-buttons')}>
        {remove && (
          <button
            className="btn quiet danger"
            style={{ marginRight: 'auto' }}
            onClick={() => {
              void sure("Delete this? It can't be undone.").then((yes) => {
                if (yes) void run(remove);
              });
            }}
          >
            Delete
          </button>
        )}
        <button className="btn" onClick={onClose}>
          Cancel
        </button>
        <button className="btn primary" onClick={() => void run(() => save(read()))}>
          Save
        </button>
      </div>
    </Modal>
  );
}
