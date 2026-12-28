// One library item opened large in Studio's own viewer, by its id, wherever it is (on this canvas or not): the chat's
// cards, a result's picture, a name in a reply whose frame is not on the canvas (Task 29 Fix 4).

import { oneItem } from '@scene/shared/api/items';
import { ApiError } from '../api';
import type { Item } from './item';
import { openViewer, type ViewerOptions } from './Viewer';

let fetching = false; // a second press while the item is fetched opens nothing twice

export const GONE = 'That one is no longer in the library.';
export const NOT_OPENED = 'Could not open it. Try again.';

/** Fetches the item and opens it. onFail: told in plain words why it could not be opened. True when it opened. */
export async function openLarge(
  id: number | null | undefined,
  options: ViewerOptions & { onFail?: (why: string) => void } = {},
): Promise<boolean> {
  if (!id || fetching) return false;
  const { onFail, ...viewer } = options;
  fetching = true;
  try {
    openViewer(await oneItem<Item>(id), viewer);
    return true;
  } catch (error) {
    const status = error instanceof ApiError ? error.status : 0;
    onFail?.(status === 404 || status === 403 ? GONE : NOT_OPENED);
    return false;
  } finally {
    fetching = false;
  }
}
