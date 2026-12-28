// Delete on the canvas: it asks first, saying how many library items go, then deletes the selected frames' items from
// the library (and so from the canvas), and the selected texts and strokes with them. The sheet listing every key is features/shortcuts/shortcutSheet.

import type { QueryClient } from '@tanstack/react-query';
import { api } from '../../../common/api';
import { ask } from '../../../common/components/Dialog';
import type { Item } from '../../../common/media/item';
import { canvasKeys } from './useCanvasLayout';

/** Delete the chosen frames' items, once the user says so; `say` tells how it went. `also`: texts and strokes selected
 *  with them (`notes` of them), taken away by `then` once the user says yes. */
export async function removeItems(
  chosen: Item[],
  project: number,
  client: QueryClient,
  say: (text: string, error?: boolean) => void,
  also?: { notes: number; then: () => void },
) {
  if (!chosen.length) return;
  const one = chosen.length === 1;
  const notes = also?.notes ?? 0;
  const sure = await ask({
    title: one ? `Delete "${chosen[0].name}"?` : `Delete ${chosen.length} library items?`,
    message:
      `${one ? 'This library item is' : `These ${chosen.length} library items are`} deleted from the library and this ` +
      `canvas, for good. This can't be undone.` +
      (notes ? ` The ${notes === 1 ? 'text or drawing' : `${notes} texts and drawings`} selected go too.` : ''),
    confirm: 'Delete',
    danger: true,
  });
  if (!sure) return;
  also?.then();
  const failed: string[] = [];
  for (const item of chosen)
    await api('/api/library/' + item.id, { method: 'DELETE' }).catch(() => failed.push(item.name));
  await client.invalidateQueries({ queryKey: canvasKeys.items(project) });
  if (failed.length) say(`Not deleted: ${failed.join(', ')}. Only your own work can be deleted.`, true);
  else say(one ? 'Deleted.' : `${chosen.length} items deleted.`);
}
