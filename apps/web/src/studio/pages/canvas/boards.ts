// The small part of the canvas's saving (Task 40A) that every Studio page needs, kept out of the canvas's own code so
// the first load stays small: who is signed in for the savers, closing them at a sign-out, and asking them to save.
// The savers themselves (useBoardSaver.ts) load with the canvas and attach here; before that there are none.

export type Boards = {
  /** Stops every saver of a user other than `user` (null: everyone's). */
  applyUser: (user: number | null) => void;
  closeAllBoards: (options?: { keep?: boolean }) => void;
  /** Every saver tries once; true when something is still unsaved. */
  settleBoards: (ms?: number) => Promise<boolean>;
};

let boards: Boards | null = null;
let signedIn: number | null = null;

/** The savers' registry, once the canvas's code has loaded (useBoardSaver.ts). */
export function attachBoards(found: Boards) {
  boards = found;
  boards.applyUser(signedIn);
}

/** Who is signed in now (null: nobody, or not known). */
export const boardsUser = () => signedIn;

/** Who is signed in now (session.tsx); another user's savers stop for good. */
export function setBoardsUser(user: number | null) {
  signedIn = user;
  boards?.applyUser(user);
}

/** A sign-out: every saver stops for good (`keep`: what is unsaved is written to the browser first). */
export function closeAllBoards(options?: { keep?: boolean }) {
  boards?.closeAllBoards(options);
}

/** Every saver tries once now; true when something is still unsaved. No canvas opened yet: nothing to save. */
export function settleBoards(ms?: number) {
  return boards ? boards.settleBoards(ms) : Promise.resolve(false);
}

/** At a sign-in (`user`) or a chosen sign-out (none): canvas copies kept in this browser go (canvasCopy.ts, loaded
 *  only now). */
export function purgeCanvasCopies(user?: number) {
  return import('./canvasCopy').then(
    (copies) => copies.purgeCopies(undefined, user),
    () => {}, // not loaded (offline): purged at the next sign-in
  );
}

// ------------------------------------------------------------------ another tab signing out (saveEverywhere.ts)

export const SAVE_CHANNEL = 'scene.canvas.save';
export type SaveMessage = { type: 'save' | 'heard' | 'done'; id: string; from?: string; unsaved?: boolean };

/** This tab answers other tabs' "save now" (`settle`: this tab's savers try once; true when something is unsaved).
 *  Returns the way to stop. */
export function answerSaveRequests(settle: () => Promise<boolean> = () => settleBoards(2500), name = SAVE_CHANNEL) {
  let channel: BroadcastChannel;
  try {
    channel = new BroadcastChannel(name);
  } catch {
    return () => {};
  }
  const me = Math.random().toString(36).slice(2);
  channel.onmessage = (e: MessageEvent) => {
    const m = e.data as SaveMessage | null;
    if (m?.type !== 'save') return;
    channel.postMessage({ type: 'heard', id: m.id, from: me } satisfies SaveMessage);
    void settle().then(
      (unsaved) => channel.postMessage({ type: 'done', id: m.id, from: me, unsaved } satisfies SaveMessage),
      () => channel.postMessage({ type: 'done', id: m.id, from: me, unsaved: true } satisfies SaveMessage),
    );
  };
  return () => channel.close();
}
