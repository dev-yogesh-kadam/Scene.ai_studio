// The Share button of a video, wherever it is (the canvas, the agent's reply, the viewer): the dialog's code is fetched
// the first time one is pressed, not with the page.

/** Opens the Share dialog of a library item. */
export function openVideoShare(item: { id: number; name: string }, publicUrl?: string) {
  void import('./videoShareDialog').then(({ videoShareDialog }) =>
    videoShareDialog({ itemId: item.id, name: item.name, publicUrl }),
  );
}
