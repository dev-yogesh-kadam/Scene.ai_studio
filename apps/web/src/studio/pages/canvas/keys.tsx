// Delete on the canvas: it asks first, saying how many library items go, then moves the selected frames' items to
// Recently deleted (Task 55: restored for 30 days; the note offers Undo), and the selected texts and strokes with them. The sheet listing every key is features/shortcuts/shortcutSheet.

import type { QueryClient } from '@tanstack/react-query';
import { api } from '../../../common/api';
import { ask } from '../../../common/components/Dialog';
import type { Item } from '../../../common/media/item';
import { isApproved } from '../../../common/media/approval';
import { canvasKeys } from './useCanvasLayout';

/** Delete the chosen frames' items, once the user says so; `say` tells how it went. `also`: texts and strokes selected
 *  with them (`notes` of them), taken away by `then` once the user says yes. */
export async function removeItems(
  selected: Item[],
  project: number,
  client: QueryClient,
  say: (text: string, error?: boolean, stay?: boolean, action?: { label: string; run: () => void }) => void,
  also?: { notes: number; then: () => void },
) {
  if (!selected.length) return;
  // approved work is locked (Task 57): it stays, and the question says so; the server refuses it anyway
  const locked = selected.filter(isApproved);
  if (locked.length === selected.length && !also?.notes) {
    say(
      `${locked.length === 1 ? `"${locked[0].name}" is` : `These ${locked.length} are`} approved, so locked. A Manager or above sets another state first.`,
      true,
    );
    return;
  }
  const chosen = selected.filter((item) => !isApproved(item));
  const one = chosen.length === 1;
  const notes = also?.notes ?? 0;
  const sure = await ask({
    title: one ? `Delete "${chosen[0].name}"?` : `Delete ${chosen.length} library items?`,
    message:
      `${one ? 'This library item is' : `These ${chosen.length} library items are`} deleted from the library and this ` +
      `canvas. You can restore ${one ? 'it' : 'them'} for 30 days from Recently deleted in the Library.` +
      (notes ? ` The ${notes === 1 ? 'text or drawing' : `${notes} texts and drawings`} selected go too.` : '') +
      (locked.length
        ? ` ${locked.length === 1 ? `"${locked[0].name}" is` : `${locked.length} others are`} approved, so ${locked.length === 1 ? 'it stays' : 'they stay'}: approved work is locked.`
        : ''),
    confirm: 'Delete',
    danger: true,
  });
  if (!sure) return;
  also?.then();
  const failed: string[] = [];
  const refused: string[] = []; // approved meanwhile (locked) or another answer the server gave
  const gone: number[] = [];
  for (const item of chosen)
    await api('/api/library/' + item.id, { method: 'DELETE' }).then(
      () => gone.push(item.id),
      (e: { status?: number; message?: string }) =>
        e?.status === 409 ? refused.push(e.message ?? item.name) : failed.push(item.name),
    );
  await client.invalidateQueries({ queryKey: canvasKeys.items(project) });
  // Undo puts them back (POST /api/trash/items/{id}/restore): the same ids, back on the canvas by its placing rules
  const undo = {
    label: 'Undo',
    run: () => {
      void Promise.all(
        gone.map((id) => api('/api/trash/items/' + id + '/restore', { method: 'POST' }).catch(() => undefined)),
      ).then(() => {
        say('Back from Recently deleted.');
        return client.invalidateQueries({ queryKey: canvasKeys.items(project) });
      });
    },
  };
  if (refused.length) say(`Not deleted. ${refused.join(' ')}`, true);
  else if (failed.length) say(`Not deleted: ${failed.join(', ')}. Only your own work can be deleted.`, true);
  else say('Moved to Recently deleted.', false, false, gone.length ? undo : undefined);
}
