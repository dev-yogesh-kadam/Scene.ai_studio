// A paid model shown locked (Task 34, 31-locked-paid-models.md): an organization on "ComfyUI models only" sees the
// paid models in every picker, gray with a lock, after the ones it can use. Choosing one (a click, or Enter) changes
// nothing and opens this window instead: "Purchase credits to use this model", what it is, who can open paid models
// (the Owner: pick a plan and contact the Scene.ai team; the others: ask the Owner), See plans and Close. Nothing can be
// bought online yet, so it never says so. The words are the server's (GET /api/workflows, models.purchase): a picker
// without the catalog in hand (the approval card) asks for it first.

import { useQuery } from '@tanstack/react-query';
import { openDialog, DialogHead } from '../../../common/components/Dialog';
import { Icon } from '../../../common/components/Icon/Icon';
import { classesOf } from '../../../common/cx';
import css0 from '../../../common/components/Shared2.module.css';
import css1 from '../../../common/components/Shared3.module.css';
import { loadCatalog, type Catalog, type PurchaseWords, type WorkflowRow } from './jobForm';
const css = classesOf(css0, css1);

/** The words when the server's can't be had (the list could not be read): for anyone, the Owner too. */
const FALLBACK: PurchaseWords = {
  title: 'Purchase credits to use this model',
  text: '{model} is a paid model. This organization can use ComfyUI models now.',
  ask: 'Paid models open once the organization has purchased credits.',
};

/** Open the window for a locked model. `words`: the catalog's models.purchase, when in hand; else `project` (the
 *  project the picker works in, or none for the organization shown now) says where to ask for them. Resolves false,
 *  with no window, when the list read now has no such words: the model is no longer locked (a card made before the
 *  organization's paid models were opened), so the caller lets it be chosen and the server decides. */
export async function openLocked(model: string | string[], words?: PurchaseWords | null, project?: number | null) {
  let said = words;
  if (!said) {
    try {
      said = (await loadCatalog(project ?? null)).models?.purchase;
      if (!said) return false;
    } catch {
      said = null; // the list can't be read: the window, with words for anyone
    }
  }
  const w = said || FALLBACK;
  const several = Array.isArray(model) && model.length > 1;
  const named = Array.isArray(model) ? model[0] || '' : model;
  await openDialog<void>(
    (close) => (
      <div data-testid="locked-model">
        <DialogHead title={w.title} onClose={() => close()} />
        {several ? (
          <ul data-testid="locked-list">
            {(model as string[]).map((m) => (
              <li key={m}>{m}</li>
            ))}
          </ul>
        ) : null}
        <p>{w.text.replace('{model}', several ? 'Each of these' : named)}</p>
        <p className="muted">{w.ask}</p>
        <div className={css('dialog-buttons')}>
          <button type="button" className="btn" data-testid="locked-close" onClick={() => close()}>
            Close
          </button>
          <a href="/settings/plan" className="btn primary" data-testid="locked-plans" onClick={() => close()}>
            See plans
          </a>
        </div>
      </div>
    ),
    { label: w.title, size: 's' },
  );
  return true;
}

/** The locked models of a native list, after the others: in their own group, disabled (the arrow keys of a closed
 *  list never land on one), gray. With no other model of the kind, the group's label is the line "These need purchased
 *  credits." (the server's `need`). LockedButton, under the list, says why. */
export function LockedOptions({
  rows,
  need,
  label,
}: {
  rows: WorkflowRow[];
  need?: string;
  label?: (w: WorkflowRow) => string;
}) {
  const locked = rows.filter((w) => w.locked && !w.error);
  if (!locked.length) return null;
  return (
    <optgroup label={need || 'Paid models: need purchased credits'} data-testid="locked-options">
      {locked.map((w) => (
        <option key={w.id} value={w.id} disabled data-locked="" className="locked-option">
          {(label ? label(w) : w.title) + ' (locked)'}
        </option>
      ))}
    </optgroup>
  );
}

/** Under a native list with locked models: "Locked models (need purchased credits)", which opens the pop-up naming
 *  them. Nothing when the list has none. */
export function LockedButton({
  rows,
  list,
  project,
}: {
  rows: WorkflowRow[];
  list?: Catalog | null;
  project?: number | null;
}) {
  const locked = rows.filter((w) => w.locked && !w.error);
  if (!locked.length) return null;
  return (
    <button
      type="button"
      className="btn small quiet locked-button"
      data-testid="locked-button"
      onClick={() =>
        void openLocked(
          locked.map((w) => w.title),
          list?.models?.purchase,
          project,
        )
      }
    >
      <Icon name="lock" />
      Locked models (need purchased credits)
    </button>
  );
}

/** Bumped when an organization's settings changed (the live connection's "org_changed": its model choice, a plan that
 *  opened its paid models): an open picker asks for its models again (Task 34, item 8). */
export const MODELS_REV = ['models-rev'];
export const useModelsRev = () =>
  useQuery({ queryKey: MODELS_REV, queryFn: () => 0, enabled: false, initialData: 0 }).data;
