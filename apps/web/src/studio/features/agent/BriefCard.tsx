// Task 51: the brief, one quiet line at the top of the agent chat ("Brief: 30 s · 9:16 · Hindi · Premium") that opens to
// its fields. Empty: "Add a brief" (for those who may edit). It never opens by itself and never asks. The project's
// brief is kept once; in a module a field may be kept for this module only ("Only in this module", with a way back).
// Creators and above edit; viewers read. A brief someone else saved meanwhile is said, never written over in silence.
// Not shown in the project's Assets.

import { useEffect, useState } from 'react';
import { ApiError } from '@scene/shared/api/client';
import { briefRead, briefSave, type BriefView } from '@scene/shared/api/brief';
import { cx } from '../../../common/cx';
import s from './Brief.module.css';

/** The fields the card edits, in order (backend brief.FIELDS): "make" is How to make it (Task 51B). */
export const BRIEF_FIELDS = [
  'goal',
  'audience',
  'platform',
  'shape',
  'length',
  'language',
  'tone',
  'must_have',
  'avoid',
  'budget',
  'make',
] as const;
const MAKE_LABELS: Record<string, string> = { draft: 'Draft', standard: 'Standard', final: 'Final' };
const LONG = new Set(['goal', 'must_have', 'avoid']);
const CLOSED_LINE = ['length', 'shape', 'language', 'tone'];
const CONFLICT = 'Someone else saved this brief a moment ago. Their version is shown; make your change again.';

const asText = (value: unknown) =>
  value == null
    ? ''
    : Array.isArray(value)
      ? value.join('\n')
      : typeof value === 'object'
        ? JSON.stringify(value)
        : String(value);

/** The closed line: length, shape, language and tone, or the first other field, cut short; "" for an empty brief. */
export function briefLine(fields: Record<string, unknown>) {
  const bits = CLOSED_LINE.map((k) => asText(fields[k]).trim()).filter(Boolean);
  const made = MAKE_LABELS[String(fields.make || '')];
  if (made && made !== 'Standard') bits.push(made); // Task 51B: Draft or Final said on the line, Standard not
  if (bits.length) return bits.map((b) => (b.length > 30 ? b.slice(0, 29) + '…' : b)).join(' · ');
  const first = Object.keys(fields).find((k) => asText(fields[k]).trim());
  if (!first) return '';
  const text = asText(fields[first]).trim();
  return text.length > 60 ? text.slice(0, 59) + '…' : text;
}

/** A typed value as it is saved: a list stays a list (one line each), a budget a number, empty text nothing. */
function fromText(key: string, text: string, before: unknown): unknown {
  const t = text.trim();
  if (!t) return null;
  if (key === 'budget') return Number(t.replace(/,/g, ''));
  if (Array.isArray(before) || (LONG.has(key) && key !== 'goal' && t.includes('\n')))
    return t
      .split('\n')
      .map((x) => x.trim())
      .filter(Boolean);
  return t;
}

type Draft = { values: Record<string, string>; only: Record<string, boolean> };

function draftOf(view: BriefView): Draft {
  const values: Record<string, string> = {};
  const only: Record<string, boolean> = {};
  for (const k of BRIEF_FIELDS) {
    values[k] = asText(view.fields[k]);
    only[k] = view.own.includes(k);
  }
  return { values, only };
}

/** What the card saves: {project, module} fields, each null when it is unchanged. In a module a field goes to the
 *  project's brief unless "Only in this module" is ticked; a field un-ticked goes back to the project's. */
export function briefChanges(view: BriefView, draft: Draft) {
  const inModule = view.where === 'module';
  const project: Record<string, unknown> = { ...view.project };
  const module: Record<string, unknown> = { ...view.module };
  for (const k of BRIEF_FIELDS) {
    const value = fromText(k, draft.values[k] ?? '', view.fields[k]);
    if (inModule && draft.only[k]) module[k] = value;
    else {
      if (inModule) delete module[k];
      if (asText(value) !== asText(view.fields[k])) project[k] = value;
    }
  }
  const clean = (o: Record<string, unknown>) =>
    Object.fromEntries(Object.entries(o).filter(([, v]) => v !== null && v !== '' && !(Array.isArray(v) && !v.length)));
  const p = clean(project);
  const m = clean(module);
  const same = (a: Record<string, unknown>, b: Record<string, unknown>) =>
    JSON.stringify(a) === JSON.stringify(clean(b));
  return {
    project: same(p, view.project) ? null : p,
    module: inModule && !same(m, view.module) ? m : null,
  };
}

export function BriefCard({ project }: { project: number }) {
  const [view, setView] = useState<BriefView | null>(null);
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [saving, setSaving] = useState(false);
  const [problem, setProblem] = useState('');
  useEffect(() => {
    let live = true; // a new project mounts a new card (AgentPanel's key): nothing to reset here
    if (project)
      briefRead(project)
        .then((found) => live && setView(found))
        .catch(() => live && setView(null));
    return () => {
      live = false;
    };
  }, [project]);
  if (!view || view.where === 'assets') return null;
  const line = briefLine(view.fields);
  if (!line && !view.can_edit) return null;
  const editing = open && view.can_edit && draft;
  const others = Object.keys(view.fields).filter((k) => !(BRIEF_FIELDS as readonly string[]).includes(k));

  const toggle = () => {
    setProblem('');
    setDraft(draftOf(view));
    setOpen(!open);
  };
  const save = async () => {
    if (!draft) return;
    const changes = briefChanges(view, draft);
    setSaving(true);
    setProblem('');
    try {
      let now = view;
      if (changes.project) now = await briefSave(project, 'project', changes.project, view.versions.project);
      if (changes.module) now = await briefSave(project, 'module', changes.module, now.versions.module);
      setView(now);
      setDraft(draftOf(now));
      setOpen(false);
    } catch (e) {
      const current = e instanceof ApiError ? (e.body as { current?: BriefView } | null)?.current : null;
      if (e instanceof ApiError && e.status === 409 && current) {
        setView(current);
        setDraft(draftOf(current));
        setProblem(CONFLICT);
      } else setProblem((e as Error).message || 'The brief could not be saved.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className={cx(s.brief, open && s.open)} data-brief="">
      <button type="button" className={s.line} aria-expanded={open} onClick={toggle}>
        {line ? (
          <>
            <span className={s.label}>Brief:</span> <span className={s.words}>{line}</span>
          </>
        ) : (
          <span className={s.label}>Add a brief</span>
        )}
      </button>
      {open && (
        <div className={s.fields}>
          {BRIEF_FIELDS.map((k) => {
            const own = view.own.includes(k);
            const label = view.labels[k] || k;
            if (!editing)
              return view.fields[k] == null ? null : (
                <div key={k} className={s.field}>
                  <span className={s.name}>
                    {label}
                    {own && view.where === 'module' && <em className={s.only}>Only in this module</em>}
                  </span>
                  <span className={s.value}>
                    {k === 'make'
                      ? MAKE_LABELS[asText(view.fields[k])] || asText(view.fields[k])
                      : asText(view.fields[k])}
                  </span>
                </div>
              );
            const value = draft.values[k] ?? '';
            const set = (v: string) => setDraft({ ...draft, values: { ...draft.values, [k]: v } });
            return (
              <label key={k} className={s.field}>
                <span className={s.name}>
                  {label}
                  {view.where === 'module' && draft.only[k] && <em className={s.only}>Only in this module</em>}
                </span>
                {k === 'make' ? (
                  <select value={value} onChange={(e) => set(e.target.value)}>
                    <option value="">Standard (as usual)</option>
                    <option value="draft">Draft: quick and cheap, stills first</option>
                    <option value="final">Final: highest resolution, every shot checked</option>
                  </select>
                ) : LONG.has(k) ? (
                  <textarea rows={2} value={value} onChange={(e) => set(e.target.value)} />
                ) : (
                  <input
                    type={k === 'budget' ? 'number' : 'text'}
                    min={k === 'budget' ? 0 : undefined}
                    value={value}
                    onChange={(e) => set(e.target.value)}
                  />
                )}
                {view.where === 'module' && (
                  <span className={s.scope}>
                    {own && draft.only[k] ? (
                      <button
                        type="button"
                        className="btn small quiet"
                        onClick={() =>
                          setDraft({
                            values: { ...draft.values, [k]: asText(view.project[k]) },
                            only: { ...draft.only, [k]: false },
                          })
                        }
                      >
                        Use the project's
                      </button>
                    ) : (
                      <span className={s.check}>
                        <input
                          type="checkbox"
                          checked={!!draft.only[k]}
                          onChange={(e) => setDraft({ ...draft, only: { ...draft.only, [k]: e.target.checked } })}
                        />
                        Only in this module
                      </span>
                    )}
                  </span>
                )}
              </label>
            );
          })}
          {others.length > 0 && (
            <div className={s.field}>
              <span className={s.name}>Also in this brief</span>
              <span className={s.value}>{others.map((k) => `${k}: ${asText(view.fields[k])}`).join(' · ')}</span>
            </div>
          )}
          {problem && (
            <p className="notice small" role="alert">
              {problem}
            </p>
          )}
          {editing && (
            <span className="row">
              <button type="button" className="btn small quiet" onClick={() => setOpen(false)}>
                Cancel
              </button>
              <button type="button" className="btn small primary" disabled={saving} onClick={() => void save()}>
                Save
              </button>
            </span>
          )}
        </div>
      )}
    </div>
  );
}
