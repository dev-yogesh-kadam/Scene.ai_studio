// Earlier versions of a canvas (Task 40B), from the canvas's tools: the window is loaded only when it is opened, so it
// costs nothing on the first load (bundle-budget.json).

/** Opens the list of a project's earlier canvases. `onRestored`: the new versions of the boards a restore wrote. */
export function openVersions(project: number, onRestored: (revs: Record<string, number>) => void) {
  void import('./Versions').then((found) => found.versionsDialog(project, onRestored));
}
