// The saver of one canvas board (reliableSave.ts) for a React page. One saver per user, project and board in this tab
// (a registry), kept while the page is open: it goes on saving after the canvas closes, and the canvas takes the same
// saver again when it reopens, so two savers never fight over one board. Kept in the browser while unsaved
// (canvasCopy.ts, a copy per tab), copies put back when the canvas opens, listening to the window while the canvas is
// open (online, tab shown, leaving, "Leave site?"), and asked to save before any sign-out. None for a viewer.

import { useEffect, useMemo, useRef, useState } from 'react';
import { getBoard, putBoard } from '@scene/shared/api/canvas';
import { saveBeforeSignOut } from '../../idle';
import { openTabs, tabId } from '../../tabs';
import { attachBoards, boardsUser, setBoardsUser as setSignedIn } from './boards';
import {
  CopyKeeper,
  browserCopies,
  forgetPutBack,
  removeBoardCopies,
  restoreCopies,
  type CopyStore,
  type PutBack,
  type Tabs,
} from './canvasCopy';
import { ReliableSaver, realClock, type Clock, type Saved } from './reliableSave';

type Who = { user: number; project: number; kind: string };
type Fns<T> = {
  read: (data: unknown) => T;
  merge: (base: T, mine: T, theirs: T) => T;
  same: (a: T, b: T) => boolean;
  prepare?: (data: T) => T;
  putBack?: (copyBase: T, page: T, copyNow: T) => T;
};
/** Where a saver saves and keeps (the studio and IndexedDB; a fake studio and a Map in tests). */
export type BoardIO<T> = {
  put?: (data: T, rev: number, keepalive: boolean) => Promise<{ rev?: number }>;
  load?: () => Promise<Saved<T>>;
  store?: CopyStore;
  clock?: Clock;
  tab?: () => string;
  /** Which tabs are still open (their copies are their own to save): tabs.ts's openTabs. */
  open?: (tabs: string[]) => Promise<Set<string>>;
};

export type BoardEntry<T> = {
  key: string;
  who: Who;
  saver: ReliableSaver<T>;
  keeper: CopyKeeper<T>;
  store: CopyStore;
  /** Canvases showing it now. */
  mounts: number;
  /** Copies put back, deleted once the studio has them. */
  back: PutBack[];
  /** Stops asking it to save before a sign-out and watching it to leave the registry (null: not set up now). */
  off: (() => void) | null;
  /** This tab's id and which tabs are open, for the copies it may take or drop. */
  tabs: () => Tabs;
};

const entries = new Map<string, BoardEntry<unknown>>();

const idle = (entry: BoardEntry<unknown>) =>
  !entry.mounts && !entry.saver.snapshot().unsaved && entry.saver.snapshot().state === 'saved';

function drop(entry: BoardEntry<unknown>) {
  if (entries.get(entry.key) === entry) entries.delete(entry.key);
  entry.off?.();
  entry.off = null;
}

/** In the registry, asked to save before a sign-out, and watched to leave it once all is saved (again after it left:
 *  a canvas reopened, or drawn twice in development). */
function enlist(entry: BoardEntry<unknown>) {
  if (entries.get(entry.key) !== entry) entries.set(entry.key, entry);
  if (entry.off) return;
  const stopAsking = saveBeforeSignOut(() => entry.saver.settle());
  const unsubscribe = entry.saver.subscribe(() => {
    if (idle(entry)) drop(entry);
  });
  entry.off = () => {
    stopAsking();
    unsubscribe();
  };
}

/** Who is signed in now (session.tsx, through boards.ts); another user's savers stop for good. null: nobody. */
export function setBoardsUser(user: number | null) {
  setSignedIn(user);
  applyUser(user);
}

function applyUser(user: number | null) {
  for (const entry of [...entries.values()])
    if (entry.who.user !== user) {
      entry.saver.dispose();
      void entry.keeper.flush(); // its unsaved changes stay in the browser, for that user's next sign-in
      entry.keeper.close();
      drop(entry);
    }
}

const signedOut = () => Object.assign(new Error('Signed out.'), { status: 401 });

/** This tab's saver of a board: the one there is, or a new one. */
export function boardSaver<T>(who: Who, fns: Fns<T>, io: BoardIO<T> = {}): BoardEntry<T> {
  const key = `${who.user}:${who.project}:${who.kind}`;
  const found = entries.get(key) as BoardEntry<T> | undefined;
  if (found && !found.saver.signedOut) return found;
  if (found) drop(found as BoardEntry<unknown>); // stopped by a sign-out: a new one for this session
  const store = io.store ?? browserCopies();
  const keeper = new CopyKeeper<T>(store, who, io.clock ?? realClock, io.tab ?? tabId);
  const sendPut =
    io.put ??
    ((data: T, rev: number, keepalive: boolean) => putBoard(who.kind, who.project || null, data, keepalive, rev));
  const sendLoad =
    io.load ??
    (() => getBoard<unknown>(who.kind, who.project).then((got) => ({ data: fns.read(got.data), rev: got.rev ?? 0 })));
  // never under another user's session: then it is as if signed out (it stops; the copy stays)
  // the user signed in in this tab: a saver of anyone else never sends (a session of another user would carry it)
  const mine = () => boardsUser() === null || boardsUser() === who.user;
  const put = (data: T, rev: number, keepalive: boolean) =>
    mine() ? sendPut(data, rev, keepalive) : Promise.reject(signedOut());
  const load = () => (mine() ? sendLoad() : Promise.reject(signedOut()));
  const tabs = (): Tabs => ({ own: (io.tab ?? tabId)(), open: io.open ?? ((list) => openTabs(list)) });
  const entry = { key, who, keeper, store, mounts: 0, back: [] as PutBack[], off: null, tabs } as BoardEntry<T>;
  entry.saver = new ReliableSaver<T>({
    put,
    load,
    merge: fns.merge,
    same: fns.same,
    prepare: fns.prepare,
    putBack: fns.putBack,
    clock: io.clock,
    onUnsaved: (base, now) => keeper.write(base, now),
    onSaved: () => {
      void keeper.clear();
      const back = entry.back;
      entry.back = [];
      if (back.length) void forgetPutBack(store, back);
    },
    onDiscarded: () => void removeBoardCopies(store, who, tabs()),
  });
  // gone from the registry once nobody shows it and all is saved (a stopped saver stays: the canvas shows it again)
  enlist(entry as BoardEntry<unknown>);
  return entry;
}

/** A canvas shows this board now. */
export function mountBoard<T>(entry: BoardEntry<T>) {
  enlist(entry as BoardEntry<unknown>);
  entry.mounts += 1;
}

/** The canvas closed: the saver stops listening to the window and goes on saving what is left; once all is saved,
 *  it leaves the registry. */
export function unmountBoard<T>(entry: BoardEntry<T>) {
  entry.mounts = Math.max(0, entry.mounts - 1);
  entry.saver.detach();
  void entry.keeper.flush();
  if (idle(entry as BoardEntry<unknown>)) drop(entry as BoardEntry<unknown>);
}

/** Copies put back on this board: deleted at once when the studio already has them, else with the next save. */
export function putBackDone<T>(entry: BoardEntry<T>, back: PutBack[]) {
  if (!back.length) return;
  if (entry.saver.snapshot().unsaved) entry.back.push(...back);
  else void forgetPutBack(entry.store, back);
}

/** Whether any canvas board of this tab has changes the studio doesn't have yet. */
export const anyUnsavedBoard = () => [...entries.values()].some((entry) => entry.saver.snapshot().unsaved);

/** Every saver of this tab tries once now; resolves when they are answered, or after `ms`. True: something unsaved. */
export async function settleBoards(ms = 2500) {
  let timer: ReturnType<typeof setTimeout> | undefined;
  const all = Promise.allSettled([...entries.values()].map((entry) => entry.saver.settle()));
  await Promise.race([all, new Promise((done) => (timer = setTimeout(done, ms)))]);
  clearTimeout(timer);
  return anyUnsavedBoard();
}

/** A sign-out: every saver stops for good, nothing more is sent from this tab. `keep`: what is not saved is written
 *  to the browser first (an idle sign-out, or one from another tab: put back at the next sign-in); a sign-out chosen
 *  here deletes the copies next, so nothing more is written. */
export function closeAllBoards({ keep = false } = {}) {
  for (const entry of [...entries.values()]) {
    entry.saver.dispose();
    if (keep) void entry.keeper.flush();
    entry.keeper.close(); // nothing written after this
    drop(entry);
  }
}

attachBoards({ applyUser, closeAllBoards, settleBoards });

// ------------------------------------------------------------------ the hook

export function useBoardSaver<T>({
  user,
  project,
  kind,
  readOnly,
  loaded,
  read,
  merge,
  same,
  prepare,
  restoreMerge,
  onRebased,
  onPutBack,
}: {
  user: number;
  project: number;
  kind: string;
  readOnly: boolean;
  /** The kept board as loaded (null until it is). */
  loaded: Saved<T> | null;
  read: (data: unknown) => T;
  merge: (base: T, mine: T, theirs: T) => T;
  same: (a: T, b: T) => boolean;
  prepare?: (data: T) => T;
  /** How a copy kept in the browser goes on top of the page (reliableSave's putBack). */
  restoreMerge?: (copyBase: T, page: T, copyNow: T) => T;
  onRebased: (merged: T, theirs: Saved<T>) => void;
  /** Changes kept in this browser were put back. */
  onPutBack?: () => void;
}) {
  const rebased = useRef(onRebased);
  const putBack = useRef(onPutBack);
  useEffect(() => {
    rebased.current = onRebased;
    putBack.current = onPutBack;
  });
  // read, merge, same and prepare are module functions (readLayout, mergeMarks...): the same on every render
  const made = useMemo(
    () =>
      readOnly ? null : boardSaver<T>({ user, project, kind }, { read, merge, same, prepare, putBack: restoreMerge }),
    [user, project, kind, readOnly, read, merge, same, prepare, restoreMerge],
  );

  useEffect(() => {
    if (!made) return;
    const { saver, keeper } = made;
    mountBoard(made);
    saver.setOnRebased((merged, theirs) => rebased.current(merged, theirs));
    const detach = saver.attach();
    const write = () => void keeper.flush(); // the page is going: the copy is written now, not in a moment
    window.addEventListener('pagehide', write);
    return () => {
      window.removeEventListener('pagehide', write);
      detach();
      unmountBoard(made);
    };
  }, [made]);

  // The page's changes go to the saver only once it was started, or taken again with its unsaved changes shown:
  // before that, the board as loaded would replace what a saver that lived on still has to save.
  const [readyFor, setReadyFor] = useState<object | null>(null);
  const shown = useRef(made);
  useEffect(() => {
    shown.current = made;
  }, [made]);
  useEffect(() => {
    if (!made || !loaded) return;
    const { saver } = made;
    const fresh = saver.reopen(loaded);
    void Promise.resolve().then(() => setReadyFor(made));
    if (!fresh) return;
    void restoreCopies<T>(
      made.store,
      { user, project, kind, viewer: readOnly },
      // null: this canvas moved on (another project) meanwhile: the copies stay for next time
      (base, now) => (shown.current === made ? saver.restore(base, now) : null),
      Date.now(),
      () => saver.snapshot().unsaved,
      made.tabs(),
    ).then((back) => {
      if (!back.length) return;
      putBackDone(made, back);
      putBack.current?.();
    });
  }, [made, loaded, user, project, kind, readOnly]);

  return { saver: made?.saver ?? null, ready: !!made && readyFor === made };
}
