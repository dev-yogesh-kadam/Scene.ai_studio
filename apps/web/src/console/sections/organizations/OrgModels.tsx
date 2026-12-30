// The Models section of an organization's page (Task 31): which generation models it may use. One choice of three:
// Both (as before), ComfyUI models only, or Paid API models only. Under it, the models the choice allows right now by
// kind (a model off for the whole Studio stays off: the choice only narrows), and any kind it leaves with no model,
// said before saving. Saving asks first, naming what changes and how many waiting jobs it stops. The server enforces
// it everywhere (backend/scene/model_rules.py); only a Studio admin changes it, here.

import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { api } from '../../../common/api';
import { ask } from '../../../common/components/Dialog';
import { Segmented } from '../../../common/components/Segmented';
import { failed } from '../shared/ui';
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/components/Shared2.module.css';
import css1 from '../shared/Console.module.css';
import css2 from './OrgPage.module.css';
const css = classesOf(css0, css1, css2);

export type ModelSource = 'both' | 'comfyui' | 'paid';
export const SOURCE_WORDS: Record<ModelSource, string> = {
  both: 'Both',
  comfyui: 'ComfyUI models only',
  paid: 'Paid API models only',
};
const CHOICES: { id: ModelSource; label: string }[] = [
  { id: 'both', label: SOURCE_WORDS.both },
  { id: 'comfyui', label: SOURCE_WORDS.comfyui },
  { id: 'paid', label: SOURCE_WORDS.paid },
];

type Model = { id: string; title: string; source: 'comfyui' | 'paid' | null; admins_only: boolean };
type Preview = {
  current: ModelSource;
  choice: ModelSource;
  groups: { group: string; label: string; models: Model[] }[];
  empty: { group: string; words: string }[];
  neither: { id: string; title: string }[];
  waiting: number;
  not_covered: string;
  /** "New organizations start on ComfyUI models only." (Task 34) */
  new_orgs?: string;
};

const TAG: Record<string, string> = { comfyui: 'ComfyUI', paid: 'Paid API' };
const plural = (n: number, one: string, many = one + 's') => `${n} ${n === 1 ? one : many}`;

/** Keyed by the saved choice where it is used, so a saved change starts the draft again from it. */
export function OrgModels({ org }: { org: { ref: string; name: string; model_source: ModelSource } }) {
  const client = useQueryClient();
  const [draft, setDraft] = useState<ModelSource>(org.model_source);
  const [saving, setSaving] = useState(false);
  const preview = (source: ModelSource) => ({
    queryKey: ['console', 'organization-models', org.ref, source],
    queryFn: () => api<Preview>(`/api/admin/organizations/${org.ref}/models?source=${source}`),
  });
  const shown = useQuery(preview(draft));
  const now = useQuery(preview(org.model_source));
  const changed = draft !== org.model_source;

  const save = async () => {
    const after = shown.data;
    const before = now.data;
    if (!after || !before) return;
    const kept = new Set(after.groups.flatMap((g) => g.models.map((m) => m.id)));
    const had = new Set(before.groups.flatMap((g) => g.models.map((m) => m.id)));
    const lost = before.groups.flatMap((g) => g.models).filter((m) => !kept.has(m.id));
    const gained = after.groups.flatMap((g) => g.models).filter((m) => !had.has(m.id));
    const names = (list: Model[]) =>
      list.length > 6 ? `${list.slice(0, 6).map((m) => m.title).join(', ')} and ${list.length - 6} more` : list.map((m) => m.title).join(', ');
    const message = [
      `${SOURCE_WORDS[org.model_source]} → ${SOURCE_WORDS[draft]}.`,
      lost.length ? `No longer allowed: ${names(lost)}.` : '',
      gained.length ? `Allowed again: ${names(gained)}.` : '',
      ...after.empty.map((e) => e.words),
      after.waiting
        ? `${plural(after.waiting, 'waiting job')} will stop, and what ${after.waiting === 1 ? 'it' : 'they'} held goes back to the balance. Jobs already sent finish.`
        : 'No waiting job stops. Jobs already sent finish.',
    ]
      .filter(Boolean)
      .join(' ');
    const yes = await ask({ title: `Change which models ${org.name} may use?`, message, confirm: 'Save' });
    if (!yes) return;
    setSaving(true);
    try {
      await api(`/api/admin/organizations/${org.ref}/models`, {
        method: 'PUT',
        json: { source: draft, was: org.model_source },
      });
      await client.invalidateQueries({ queryKey: ['console', 'organization', org.ref] });
      await client.invalidateQueries({ queryKey: ['console', 'organization-models', org.ref] });
    } catch (e) {
      failed(e);
    } finally {
      setSaving(false);
    }
  };

  const p = shown.data;
  return (
    <div className={css('card')} data-testid="org-models">
      <div className={css('card-head')}>
        <h2>Models</h2>
      </div>
      <p className="muted small" style={{ marginTop: 0 }}>
        Which generation models its people may use, in every place of the Studio. A model off for the whole Studio stays
        off: this choice only narrows.
      </p>
      <p className="muted small" data-testid="org-models-new" style={{ marginTop: 0 }}>
        {/* Task 34: said here, the server's words when it has answered */}
        {now.data?.new_orgs ?? 'New organizations start on ComfyUI models only.'}
      </p>
      <div className="row" style={{ flexWrap: 'wrap', gap: 10 }}>
        <Segmented radio="Which models" choices={CHOICES} current={draft} onPick={setDraft} />
        {changed ? (
          <>
            <button className="btn small primary" disabled={saving || !p || !now.data} onClick={() => void save()}>
              Save
            </button>
            <button className="btn small quiet" disabled={saving} onClick={() => setDraft(org.model_source)}>
              Cancel
            </button>
          </>
        ) : (
          <span className="muted small">Saved: {SOURCE_WORDS[org.model_source]}</span>
        )}
      </div>
      {shown.isError ? <p className="error">{(shown.error as Error).message}</p> : null}
      {p ? (
        <>
          {p.empty.length ? (
            <div className={css('org-warn')} role="status" data-testid="org-models-empty">
              {p.empty.map((e) => (
                <div key={e.group}>{e.words}</div>
              ))}
            </div>
          ) : null}
          {changed && p.waiting ? (
            <p className="small" data-testid="org-models-waiting">
              Saving stops {plural(p.waiting, 'waiting job')} that {p.waiting === 1 ? 'uses' : 'use'} a model this choice
              doesn't allow; {p.waiting === 1 ? 'its' : 'their'} credits come back.
            </p>
          ) : null}
          <div className={css('org-model-groups')}>
            {p.groups.map((g) => (
              <div key={g.group} className={css('org-model-group')} data-testid={'org-models-' + g.group}>
                <div className={css('tile-label')}>
                  {g.label} · {g.models.length}
                </div>
                {g.models.length ? (
                  <ul>
                    {g.models.map((m) => (
                      <li key={m.id} title={m.id}>
                        <span>{m.title}</span>
                        <span className={css('org-model-tag')}>
                          {m.source ? TAG[m.source] : 'Neither'}
                          {m.admins_only ? ' · admins only' : ''}
                        </span>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="muted small">None with this choice.</p>
                )}
              </div>
            ))}
          </div>
          {p.neither.length ? (
            <p className="muted small">
              Neither ComfyUI nor a paid API, so refused for a narrowed organization:{' '}
              {p.neither.map((m) => m.title).join(', ')}.
            </p>
          ) : null}
          <p className="muted small">{p.not_covered}</p>
        </>
      ) : null}
    </div>
  );
}
