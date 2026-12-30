// Two frames side by side (Task 57), from the canvas's selection menu: Compare is loaded only when it is opened, so it
// costs nothing on the canvas page's first load (bundle-budget.json), like the Versions window (openVersions.ts).

import type { Item } from './item';

/** Opens Compare for two pictures or two videos. `onChanged`: an approval was set from inside it. */
export function openCompare(pair: [Item, Item], options: { role?: string; onChanged?: () => void } = {}) {
  void import('./Compare').then((found) => found.openCompare(pair, options));
}
