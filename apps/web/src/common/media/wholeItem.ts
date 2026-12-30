// An item's whole record (GET /api/library/{id}): the canvas lists its items light (GET /api/library?view=canvas,
// Task 46B: no prompt, no options), so what shows or uses the rest (the viewer's Prompt and Details, Re-run, Reuse
// seed) asks for the one item and keeps it under the key Create reads it by.

import { useQuery, type QueryClient } from '@tanstack/react-query';
import { oneItem } from '@scene/shared/api/items';
import type { Item } from './item';

/** Where one item's whole record is kept (Create's Re-run reads the same). */
export const itemKey = (id: number) => ['library', 'item', id] as const;

const KEEP_MS = 60_000; // asked again only after this, or when the live connection says the library changed

const wholeQuery = (id: number) => ({
  queryKey: itemKey(id),
  queryFn: () => oneItem<Item>(id),
  staleTime: KEEP_MS,
});

/** The item as it is whole: itself when it already is, else the record once it comes (`pending` until then; `failed`
 *  when it could not be had, so the viewer says so instead of showing no prompt). */
export function useWholeItem(item: Item, enabled = true) {
  const light = !!item.light && enabled;
  const found = useQuery({ ...wholeQuery(item.id), enabled: light });
  return {
    item: light && found.data && found.data.id === item.id ? found.data : item,
    pending: light && !found.data && !found.error,
    failed: light && !found.data && !!found.error,
  };
}

/** Ask for an item's whole record ahead (a frame selected for a moment), unless it is whole or kept already. */
export function fetchAhead(client: QueryClient, item: Item | undefined) {
  if (!item || !item.light) return;
  void client.prefetchQuery(wholeQuery(item.id)).catch(() => {});
}
