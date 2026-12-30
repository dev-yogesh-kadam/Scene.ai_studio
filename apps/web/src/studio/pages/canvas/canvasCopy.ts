// A copy in this browser of canvas changes the studio doesn't have yet (Task 40A, point 2): kept in IndexedDB while a
// board's change is not saved (who, project, board, the version and data it started from, the data now, when), written
// shortly after each change and deleted once the server has it; one per tab. When the canvas opens and finds copies for
// this user and project (of any tab), each is put on top of what the server has, a later change by someone else
// winning over it, and saved. Never for a viewer. Copies
// older than 7 days, and anyone else's at a sign-in, are deleted; a sign-out the user chose deletes them all (after one
// try to save, session.tsx). A browser with no IndexedDB (or one that refuses it) keeps nothing, and all else works.

import { realClock, type Clock, type Saved } from './reliableSave';

export type Copy<T = unknown> = {
  user: number;
  project: number;
  kind: string;
  tab?: string; // the tab that kept it (each tab its own copy)
  baseRev: number;
  base: T;
  now: T;
  at: number; // ms
};

/** Where copies are kept: IndexedDB in a browser, a Map in tests. Every call resolves, whatever happens. */
export type CopyStore = {
  get: (key: string) => Promise<Copy | null>;
  put: (key: string, copy: Copy) => Promise<void>;
  remove: (key: string) => Promise<void>;
  all: () => Promise<[string, Copy][]>;
};

export const KEEP_MS = 7 * 86_400_000;
const WRITE_AFTER = 300;

/** The key of a tab's copy of a board (`tab` '': the board's prefix, and copies kept before tabs had their own). */
export const copyKey = (user: number, project: number, kind: string, tab = '') =>
  `${user}:${project}:${kind}` + (tab ? ':' + tab : '');

/** A store kept in memory (tests, and a browser with no IndexedDB). */
export function memoryStore(): CopyStore & { map: Map<string, Copy> } {
  const map = new Map<string, Copy>();
  return {
    map,
    get: async (key) => map.get(key) ?? null,
    put: async (key, copy) => {
      map.set(key, structuredClone(copy));
    },
    remove: async (key) => {
      map.delete(key);
    },
    all: async () => [...map.entries()],
  };
}

const nothing: CopyStore = {
  get: async () => null,
  put: async () => {},
  remove: async () => {},
  all: async () => [],
};

const DB = 'scene-canvas';
const STORE = 'copies';

function idbStore(): CopyStore {
  let opened: Promise<IDBDatabase | null> | null = null;
  const open = () =>
    (opened ??= new Promise<IDBDatabase | null>((resolve) => {
      try {
        const asked = indexedDB.open(DB, 1);
        asked.onupgradeneeded = () => {
          if (!asked.result.objectStoreNames.contains(STORE)) asked.result.createObjectStore(STORE);
        };
        asked.onsuccess = () => resolve(asked.result);
        asked.onerror = () => resolve(null);
        asked.onblocked = () => resolve(null);
      } catch {
        resolve(null);
      }
    }));
  function run<R>(mode: IDBTransactionMode, work: (store: IDBObjectStore) => IDBRequest | null, empty: R) {
    return open().then(
      (db) =>
        new Promise<R>((resolve) => {
          if (!db) return resolve(empty);
          try {
            const tx = db.transaction(STORE, mode);
            const asked = work(tx.objectStore(STORE));
            tx.oncomplete = () => resolve(asked ? ((asked.result as R) ?? empty) : empty);
            tx.onerror = () => resolve(empty);
            tx.onabort = () => resolve(empty);
          } catch {
            resolve(empty);
          }
        }),
    );
  }
  return {
    get: (key) => run<Copy | null>('readonly', (s) => s.get(key), null),
    put: (key, copy) => run<void>('readwrite', (s) => s.put(copy, key), undefined),
    remove: (key) => run<void>('readwrite', (s) => s.delete(key), undefined),
    all: async () => {
      const keys = await run<IDBValidKey[]>('readonly', (s) => s.getAllKeys(), []);
      const values = await run<Copy[]>('readonly', (s) => s.getAll(), []);
      // getAllKeys and getAll list in the same (key) order
      return keys.length === values.length ? keys.map((k, i) => [String(k), values[i]] as [string, Copy]) : [];
    },
  };
}

let shared: CopyStore | null = null;

/** This browser's copies: IndexedDB when there is one, else nothing is kept. */
export function browserCopies(): CopyStore {
  if (shared) return shared;
  let has = false;
  try {
    has = typeof indexedDB !== 'undefined' && !!indexedDB;
  } catch {
    // a browser that refuses it: nothing kept
  }
  shared = has ? idbStore() : nothing;
  return shared;
}

/** Keeps one board's copy, of this tab, current: written a moment after each unsaved change, deleted once saved. Each
 *  tab has its own copy, so one tab's save never deletes another tab's unsaved changes. */
export class CopyKeeper<T> {
  private timer: unknown = null;
  private waiting: Copy<T> | null = null;
  private chain: Promise<void> = Promise.resolve();
  private written = new Set<string>();
  private closed = false;

  constructor(
    private store: CopyStore,
    private who: { user: number; project: number; kind: string },
    private clock: Clock = realClock,
    private tab: () => string = () => '',
  ) {}

  /** This tab's key now (a duplicated tab gets a new id soon after it opens: idle.ts). */
  get key() {
    return copyKey(this.who.user, this.who.project, this.who.kind, this.tab());
  }

  /** Something unsaved: `base` is what it started from. */
  write(base: Saved<T>, now: T) {
    if (this.closed) return;
    this.waiting = { ...this.who, tab: this.tab(), baseRev: base.rev, base: base.data, now, at: this.clock.now() };
    if (this.timer != null) return;
    this.timer = this.clock.set(() => {
      this.timer = null;
      void this.flush();
    }, WRITE_AFTER);
  }

  /** Written now (the page is going away). */
  flush() {
    if (this.timer != null) this.clock.clear(this.timer);
    this.timer = null;
    const copy = this.waiting;
    this.waiting = null;
    if (copy && !this.closed) {
      const key = this.key;
      this.written.add(key);
      this.chain = this.chain.then(() => this.store.put(key, copy as Copy));
    }
    return this.chain;
  }

  /** Signed out: nothing more is written (a canvas closing after the copies were deleted never writes one again). */
  close() {
    this.closed = true;
    if (this.timer != null) this.clock.clear(this.timer);
    this.timer = null;
    this.waiting = null;
  }

  /** All saved: this tab's copy goes (after any write still on its way, so it never comes back). */
  clear() {
    if (this.timer != null) this.clock.clear(this.timer);
    this.timer = null;
    this.waiting = null;
    const keys = new Set([...this.written, this.key]);
    this.written.clear();
    this.chain = this.chain.then(async () => {
      for (const key of keys) await this.store.remove(key);
    });
    return this.chain;
  }
}

/** A copy that was put back: deleted once the studio has it, unless its tab wrote a newer one meanwhile. */
export type PutBack = { key: string; at: number };

const ofBoard = (copy: Copy | null, who: { user: number; project: number; kind: string }) =>
  !!copy && copy.project === who.project && copy.kind === who.kind;
const keyOfBoard = (key: string, who: { user: number; project: number; kind: string }) =>
  key === copyKey(who.user, who.project, who.kind) || key.startsWith(copyKey(who.user, who.project, who.kind) + ':');

/** Which tabs' copies a page may take: its own, and those of tabs that are gone (closed); never one of a tab still
 *  open, whose changes are its own to save. */
export type Tabs = {
  own: string;
  /** Which of these tabs are open now (they answer); a crashed tab's beat may still be fresh, but it never answers. */
  open: (tabs: string[]) => Promise<Set<string>>;
};
const anyTab: Tabs = { own: '', open: async () => new Set() };

/** A page may take a copy that is its own, of a tab that is not open, or kept before tabs had ids. */
async function takeableBy(copies: (Copy | null)[], tabs: Tabs) {
  const others = [...new Set(copies.map((c) => c?.tab).filter((t): t is string => !!t && t !== tabs.own))];
  const open = others.length ? await tabs.open(others) : new Set<string>();
  return (copy: Copy | null) => !copy?.tab || copy.tab === tabs.own || !open.has(copy.tab);
}

/** Every copy kept for this user, project and board (this tab's, and those of tabs that are gone), put on top of what
 *  the page has, the newest first: each change goes only where the page doesn't have a later one, so of two copies
 *  that changed the same thing the newest wins (`apply`: the saver's restore; true when it changed anything, false
 *  when there was nothing to put back, null when it couldn't be tried: the canvas moved on to another project, so the
 *  copies stay). Never for a viewer. A copy of another user, or older than 7 days, is deleted; one that changes
 *  nothing is deleted too, unless the page has an unsaved change of its own (`unsaved`). Returns the copies put back:
 *  they stay until the studio has them. */
export async function restoreCopies<T>(
  store: CopyStore,
  who: { user: number; project: number; kind: string; viewer: boolean },
  apply: (base: T, now: T) => boolean | null,
  now = Date.now(),
  unsaved: () => boolean = () => false,
  tabs: Tabs = anyTab,
): Promise<PutBack[]> {
  if (who.viewer) return [];
  const found = (await store.all())
    .filter(([key, copy]) => keyOfBoard(key, who) || (ofBoard(copy, who) && copy.user === who.user))
    .sort(([, a], [, b]) => (b?.at ?? 0) - (a?.at ?? 0));
  const takeable = await takeableBy(
    found.map(([, copy]) => copy),
    tabs,
  );
  const back: PutBack[] = [];
  for (const [key, raw] of found) {
    const copy = raw as Copy<T> | null;
    if (!copy || copy.user !== who.user || !ofBoard(copy, who) || now - copy.at > KEEP_MS) {
      await store.remove(key);
      continue;
    }
    if (!takeable(copy)) continue; // a tab still open saves its own
    const done = apply(copy.base, copy.now);
    if (done === null) break; // not tried: kept for the next time the canvas opens
    if (done) back.push({ key, at: copy.at });
    else if (!unsaved()) await store.remove(key); // nothing to put back
  }
  return back;
}

/** The copies put back go, now that the studio has them: each only while it is still the one put back. */
export async function forgetPutBack(store: CopyStore, back: PutBack[]) {
  for (const { key, at } of back) {
    const copy = await store.get(key);
    if (copy && copy.at === at) await store.remove(key);
  }
}

/** Discard: this tab's copy of the board goes, and those of tabs that are gone; a tab still open keeps its own. */
export async function removeBoardCopies(
  store: CopyStore,
  who: { user: number; project: number; kind: string },
  tabs: Tabs = anyTab,
) {
  const mine = (await store.all()).filter(
    ([key, copy]) => keyOfBoard(key, who) || (ofBoard(copy, who) && copy?.user === who.user),
  );
  const takeable = await takeableBy(
    mine.map(([, copy]) => copy),
    tabs,
  );
  for (const [key, copy] of mine) if (takeable(copy)) await store.remove(key);
}

/** At a sign-in (`user`): anyone else's copies, and any older than 7 days, go. A sign-out chosen (no `user`): all. */
export async function purgeCopies(store: CopyStore = browserCopies(), user?: number, now = Date.now()) {
  for (const [key, copy] of await store.all())
    if (user === undefined || !copy || copy.user !== user || now - copy.at > KEEP_MS) await store.remove(key);
}
