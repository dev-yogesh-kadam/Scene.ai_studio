// Report a bug, from the canvas's toolbar or the account menu: the form is loaded only when it is opened, so it costs
// nothing on the first load (bundle-budget.json).

/** Opens the form. `projectId`: the canvas it is sent from, whose items the report counts (the server checks it). */
export function openBugReport(projectId?: number) {
  void import('./BugReport').then((found) => found.bugReportDialog(projectId || undefined));
}
