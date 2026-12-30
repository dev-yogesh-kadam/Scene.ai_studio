// One saver for a canvas board (the layout, useCanvasLayout.ts, and the marks, useCanvasMarks.ts): plain, no React, the
// merge passed in. Task 40A (docs/tasks/2026-12-25/37-canvas-and-typed-text-safe.md, Release A).
//
// - One save on its way at a time. A change made meanwhile replaces the one waiting, so only the newest waits.
// - A retry always sends the newest state at that moment, never the state that failed.
// - A state counts as saved only when the server has answered yes for it.
// - No connection, 502, 503, 504 (and any other unexpected answer): tried again after 2, 5, 15, then every 30 seconds,
//   and at once when the browser is back online or the tab is shown again. It never gives up by itself.
// - 409: the newest copy is loaded, this page's changes put on top, and saved. A load that fails is tried again by the
//   same rule. After a few refusals in a row the user is told, and Try now starts again.
// - 401: stops; the copy in the browser (canvasCopy.ts) stays. 403: not allowed, nothing kept (as before). 400 and 413:
//   the server's words, and nothing more until the next change.
// - An answer that arrives late never sets the version back.

export type Saved<T> = { data: T; rev: number };
export type SaveState = 'saved' | 'saving' | 'failing' | 'stopped';
export type SaverSnapshot = {
  state: SaveState;
  /** The words of a stop (refused, too large, refused too often), '' otherwise. */
  problem: string;
  /** Something on the screen the server doesn't have yet. */
  unsaved: boolean;
  /** Refused as it is (too large, wrong): Discard drops this page's changes and loads the kept board. */
  canDiscard?: boolean;
};

export type Clock = {
  now: () => number;
  set: (run: () => void, ms: number) => unknown;
  clear: (handle: unknown) => void;
};

export const realClock: Clock = {
  now: () => Date.now(),
  set: (run, ms) => setTimeout(run, ms),
  clear: (handle) => clearTimeout(handle as ReturnType<typeof setTimeout>),
};

export type SaverOptions<T> = {
  /** Save `data` started from version `rev`; the answer's `rev` is the version now kept. */
  put: (data: T, rev: number, keepalive: boolean) => Promise<{ rev?: number }>;
  /** The newest kept copy. */
  load: () => Promise<Saved<T>>;
  /** Three-way merge: what this page started from, what it shows now, the newest kept copy. */
  merge: (base: T, mine: T, theirs: T) => T;
  same: (a: T, b: T) => boolean;
  /** A copy kept in the browser put on top of the page (default: merge(copy's base, page, copy now), the page winning
   *  where it was changed later). */
  putBack?: (copyBase: T, page: T, copyNow: T) => T;
  /** What is sent of a state (a place the studio wouldn't keep never goes). */
  prepare?: (data: T) => T;
  /** The page now shows `merged` (a refusal merged with the newest copy, a live merge, a copy put back). */
  onRebased?: (merged: T, theirs: Saved<T>) => void;
  /** Something is not saved: `base` is what it started from (for the copy in the browser). */
  onUnsaved?: (base: Saved<T>, now: T) => void;
  /** All is saved (or nothing is to be kept): the copy in the browser goes. */
  onSaved?: () => void;
  /** Discard was chosen and the kept board loaded: every copy of this board in the browser goes. */
  onDiscarded?: () => void;
  clock?: Clock;
  /** ms after the last change before it is sent. */
  delay?: number;
  /** Refusals (409) in a row that are merged and saved again before the user is told. */
  retries?: number;
};

/** The waits between tries after a failure, in ms: 2, 5, 15, then every 30 seconds. */
export const RETRY_WAITS = [2_000, 5_000, 15_000, 30_000];
/** "Saving…" shows only when a save takes longer than this. */
export const SLOW_AFTER = 1_000;
/** The most bytes a save sent as the page goes away may have (browsers refuse more than about 64 KB). */
export const KEEPALIVE_MAX = 60_000;
export const CONFLICT_WORDS =
  "Your last canvas changes couldn't be saved: someone else keeps changing it. Reload to see theirs, or Try now.";
const SIGNED_OUT_WORDS = 'Not saved: you were signed out. Your changes are kept in this browser.';

/** UTF-8 bytes of a string (what the browser counts for keepalive and the server for its limit). */
export function utf8Bytes(text: string) {
  let n = 0;
  for (let i = 0; i < text.length; i++) {
    const c = text.charCodeAt(i);
    if (c < 0x80) n += 1;
    else if (c < 0x800) n += 2;
    else if (c >= 0xd800 && c <= 0xdbff) {
      n += 4; // a surrogate pair: one letter of 4 bytes
      i++;
    } else n += 3;
  }
  return n;
}

const statusOf = (e: unknown) => {
  const status = (e as { status?: unknown } | null)?.status;
  return typeof status === 'number' ? status : 0;
};
const wordsOf = (e: unknown) => (e instanceof Error && e.message) || 'The canvas could not be saved.';

type Stop = { kind: 'conflict' | 'refused' | 'signed-out'; words: string } | null;

export class ReliableSaver<T> {
  private o: SaverOptions<T>;
  private clock: Clock;
  private base: Saved<T> | null = null;
  private current: T | null = null;
  private dirty = false;
  private going = false;
  private needLoad = false;
  private failures = 0;
  private lastFailed = false;
  private conflicts = 0;
  private stop: Stop = null;
  private timer: unknown = null;
  private timerIsRetry = false;
  private slowTimer: unknown = null;
  private slow = false;
  private started = false;
  private listeners = new Set<() => void>();
  private waiters: (() => void)[] = [];
  private snap: SaverSnapshot = { state: 'saved', problem: '', unsaved: false, canDiscard: false };
  private detachWindow: (() => void) | null = null;
  private closed = false;

  constructor(options: SaverOptions<T>) {
    this.o = options;
    this.clock = options.clock ?? realClock;
  }

  // ------------------------------------------------------------------ what the page reads

  snapshot = () => this.snap;

  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  };

  /** Who is told when the page is to show a merged state (given once the page is drawn). */
  setOnRebased(onRebased: SaverOptions<T>['onRebased']) {
    this.o = { ...this.o, onRebased };
  }

  /** The version and data this page's changes start from (null until loaded). */
  get kept(): Saved<T> | null {
    return this.base;
  }

  /** Stopped because the session ended: never taken again by a canvas (useBoardSaver makes a new one). */
  get signedOut() {
    return this.closed || this.stop?.kind === 'signed-out';
  }

  /** Whether the browser's "Leave site?" question is due: something unsaved, and the last try failed or saving stopped. */
  get leaveQuestion() {
    return (this.dirty || this.going) && (this.lastFailed || !!this.stop);
  }

  private notify() {
    const settled = !this.dirty && !this.going;
    if (settled) {
      this.slow = false;
      if (this.slowTimer != null) this.clock.clear(this.slowTimer);
      this.slowTimer = null;
    }
    const state: SaveState = this.stop
      ? 'stopped'
      : this.lastFailed && !settled
        ? 'failing'
        : this.slow && !settled
          ? 'saving'
          : 'saved';
    const next = {
      state,
      problem: this.stop?.words ?? '',
      unsaved: !settled,
      canDiscard: this.stop?.kind === 'refused',
    };
    if (
      next.state !== this.snap.state ||
      next.problem !== this.snap.problem ||
      next.unsaved !== this.snap.unsaved ||
      next.canDiscard !== this.snap.canDiscard
    ) {
      this.snap = next;
      for (const listener of [...this.listeners]) listener();
    }
  }

  // ------------------------------------------------------------------ what the page tells it

  /** The kept copy as loaded. The first call only; true then (a copy in the browser may be put back now). */
  start(kept: Saved<T>) {
    if (this.started) return false;
    this.started = true;
    this.base = kept;
    if (this.current == null) this.current = kept.data;
    if (this.dirty) this.schedule(0);
    return true;
  }

  /** The canvas opened again on a saver that lived on (useBoardSaver's registry): the board as loaded now is taken
   *  when newer, and the page is shown what this saver has (its changes not saved yet included). */
  reopen(kept: Saved<T>) {
    if (!this.started) return this.start(kept);
    if (!this.rebase(kept) && this.current != null && this.base) this.o.onRebased?.(this.current, this.base);
    return false;
  }

  /** The page shows `data` now. `soon`: sent at once (a stroke ended, a text finished). */
  change(data: T, soon = false) {
    if (this.closed) return;
    this.current = data;
    if (this.base && !this.going && this.o.same(data, this.base.data)) {
      // back to what is kept (an undo): nothing to save
      this.dirty = false;
      this.cancelSoon();
      this.o.onSaved?.();
      this.notify();
      return;
    }
    this.dirty = true;
    if (this.stop?.kind === 'refused') this.stop = null; // too large or wrong: tried again with the next change
    if (this.base) this.o.onUnsaved?.(this.base, data);
    if (!(this.timer != null && this.timerIsRetry)) this.schedule(soon ? 0 : (this.o.delay ?? 400));
    this.notify();
  }

  /** Someone else's newer copy (the live connection): loaded, this page's changes on top. False when it is not newer. */
  rebase(theirs: Saved<T>) {
    if (this.closed || (this.base && theirs.rev <= this.base.rev)) return false;
    this.takeTheirs(theirs);
    return true;
  }

  /** A copy kept in this browser (canvasCopy.ts) put on top of what the page has now. True when it changed anything. */
  restore(copyBase: T, copyNow: T) {
    if (!this.base || this.closed) return false;
    const now = this.current ?? this.base.data;
    // Only what the copy changed since its base, and only where the board still has the base's value: the roles are
    // turned round, so a change made later by someone else (neither the base's nor the copy's) wins over the copy.
    const merged = this.o.putBack ? this.o.putBack(copyBase, now, copyNow) : this.o.merge(copyBase, now, copyNow);
    if (this.o.same(merged, now)) return false;
    this.current = merged;
    this.dirty = true;
    this.o.onRebased?.(merged, this.base);
    this.o.onUnsaved?.(this.base, merged);
    this.schedule(0);
    this.notify();
    return true;
  }

  /** Try now (the button): whatever stopped it, it starts again at once. */
  tryNow() {
    this.conflicts = 0;
    this.stop = null;
    this.cancelTimer();
    this.notify();
    this.attempt();
  }

  /** Back online, or the tab shown again: a failing save is tried at once. */
  wake() {
    if (!this.lastFailed || this.stop || !(this.dirty || this.needLoad)) return;
    this.cancelTimer();
    this.attempt();
  }

  /** The page is going away (closed, left, or the canvas closed): what is not saved is sent now, with keepalive when
   *  it is small enough (60,000 bytes); larger, the usual way (it may not arrive: the copy in the browser is the
   *  safety). */
  leave() {
    if (!this.dirty || !this.base || this.current == null || this.stop?.kind === 'signed-out') return;
    this.cancelTimer();
    const page = this.current;
    const data = this.prepare(page);
    const rev = this.base.rev;
    const small = utf8Bytes(JSON.stringify(data)) <= KEEPALIVE_MAX;
    if (!small && this.going) return; // one on its way already; the copy in the browser keeps the rest
    this.o.put(data, rev, small).then(
      (done) => {
        if (!this.closed) this.saved(page, data, rev, done);
      },
      () => {}, // the page is going away: nothing can be merged now
    );
  }

  /** Tried once now; resolves when that try is answered (or at once when nothing is to be saved). */
  settle() {
    return new Promise<void>((resolve) => {
      if (!this.dirty && !this.going) return resolve();
      this.waiters.push(resolve);
      if (!this.going) {
        this.cancelTimer();
        this.attempt();
      }
      if (!this.going) this.answered(); // nothing could go (not loaded, stopped)
      // else: answered once nothing more goes at once (a refusal's reload and its merged save included)
    });
  }

  /** Listens to the window: back online, tab shown, page hidden, "Leave site?". Returns the way to stop. */
  attach(win: Window = window, doc: Document = document) {
    this.detachWindow?.();
    const online = () => this.wake();
    const shown = () => {
      if (doc.visibilityState === 'visible') this.wake();
    };
    const hide = () => this.leave();
    const unload = (e: BeforeUnloadEvent) => {
      if (!this.leaveQuestion) return;
      e.preventDefault();
      e.returnValue = ''; // older browsers ask only with this
    };
    win.addEventListener('online', online);
    doc.addEventListener('visibilitychange', shown);
    win.addEventListener('pagehide', hide);
    win.addEventListener('beforeunload', unload);
    if (this.dirty && this.timer == null) this.schedule(0);
    const off = () => {
      win.removeEventListener('online', online);
      doc.removeEventListener('visibilitychange', shown);
      win.removeEventListener('pagehide', hide);
      win.removeEventListener('beforeunload', unload);
      if (this.detachWindow === off) this.detachWindow = null;
    };
    this.detachWindow = off;
    return off;
  }

  /** The canvas closed (or its project changed) but the page stays: no more listening to the window; what is unsaved
   *  goes now, and is tried again as usual (the saver lives on, and the canvas takes it again when it reopens). */
  detach() {
    this.detachWindow?.();
    if (this.closed || this.going || !(this.dirty || this.needLoad)) return;
    if (this.timer != null && this.timerIsRetry) return;
    this.cancelTimer();
    this.attempt();
  }

  /** Never again: no tries, and an answer still on its way changes nothing and tells no one (a sign-out). */
  dispose() {
    this.closed = true;
    this.cancelTimer();
    if (this.slowTimer != null) this.clock.clear(this.slowTimer);
    this.slowTimer = null;
    this.detachWindow?.();
    this.answered();
  }

  /** Discard (a refused change): this page's changes go, and the kept board is loaded and shown. */
  discard() {
    if (this.closed) return Promise.resolve(false);
    this.cancelTimer();
    const pressed = this.current; // what is dropped; an edit made while the kept board loads is kept
    return this.o.load().then(
      (theirs) => {
        if (this.closed) return false;
        const later = this.current != null && pressed != null && this.current !== pressed;
        const shown = later ? this.o.merge(pressed as T, this.current as T, theirs.data) : theirs.data;
        this.base = theirs;
        this.current = shown;
        this.needLoad = false;
        this.stop = null;
        this.failures = 0;
        this.lastFailed = false;
        this.conflicts = 0;
        this.o.onSaved?.(); // this tab's copy of what was dropped
        this.o.onDiscarded?.();
        this.dirty = !this.o.same(shown, theirs.data);
        if (this.dirty) {
          this.o.onUnsaved?.(theirs, shown);
          this.schedule(0);
        }
        this.o.onRebased?.(shown, theirs);
        this.notify();
        return true;
      },
      () => false, // not loaded: the state stays, and Discard can be pressed again
    );
  }

  // ------------------------------------------------------------------ inside

  private prepare(data: T) {
    return this.o.prepare ? this.o.prepare(data) : data;
  }

  private cancelTimer() {
    if (this.timer != null) this.clock.clear(this.timer);
    this.timer = null;
    this.timerIsRetry = false;
  }

  private cancelSoon() {
    if (this.timer != null && !this.timerIsRetry) this.cancelTimer();
  }

  private schedule(ms: number, retry = false) {
    this.cancelTimer();
    this.timerIsRetry = retry;
    this.timer = this.clock.set(() => {
      this.timer = null;
      this.timerIsRetry = false;
      this.attempt();
    }, ms);
  }

  private busy() {
    if (this.slowTimer != null || this.slow) return;
    this.slowTimer = this.clock.set(() => {
      this.slowTimer = null;
      this.slow = true;
      this.notify();
    }, SLOW_AFTER);
  }

  private answered() {
    const waiting = this.waiters;
    this.waiters = [];
    for (const resolve of waiting) resolve();
  }

  private attempt() {
    if (this.closed || this.going || !this.base || this.stop) return;
    if (this.needLoad) return this.reload();
    if (!this.dirty || this.current == null) return;
    const page = this.current;
    const data = this.prepare(page);
    const rev = this.base.rev;
    this.going = true;
    this.busy();
    this.notify();
    this.o.put(data, rev, false).then(
      (done) => {
        this.going = false;
        if (this.closed) return;
        this.saved(page, data, rev, done);
        this.next();
      },
      (e: unknown) => {
        this.going = false;
        if (this.closed) return;
        this.refused(e);
        this.next();
      },
    );
  }

  /** The server has `data` (sent as `page`) from version `rev`. */
  private saved(page: T, data: T, rev: number, done: { rev?: number }) {
    const kept = done?.rev ?? rev + 1;
    // never back to an older version: a newer copy may have been merged in meanwhile
    if (!this.base || kept > this.base.rev) this.base = { data, rev: kept };
    this.failures = 0;
    this.lastFailed = false;
    this.conflicts = 0;
    if (this.current === page && !this.needLoad) {
      this.dirty = false;
      this.cancelSoon();
      this.o.onSaved?.();
    }
    this.notify();
  }

  private refused(e: unknown) {
    const status = statusOf(e);
    if (status === 409) {
      this.conflicts += 1;
      this.needLoad = true; // the newest copy first, now or after Try now
      if (this.conflicts > (this.o.retries ?? 3)) {
        this.stop = { kind: 'conflict', words: CONFLICT_WORDS };
        return this.notify();
      }
      return this.notify();
    }
    if (status === 401) {
      this.stop = { kind: 'signed-out', words: SIGNED_OUT_WORDS };
      return this.notify();
    }
    if (status === 403) {
      // not allowed to arrange this canvas (a role changed): nothing more is sent, as before; the copy in the browser
      // is never deleted for it (a refusal is not a save)
      this.dirty = false;
      this.needLoad = false;
      this.lastFailed = false;
      return this.notify();
    }
    if (status === 400 || status === 413) {
      this.stop = { kind: 'refused', words: wordsOf(e) };
      return this.notify();
    }
    this.failed();
  }

  /** No connection or the studio not answering: tried again later, with the newest state then. */
  private failed() {
    if (this.closed) return;
    this.failures += 1;
    this.lastFailed = true;
    this.schedule(RETRY_WAITS[Math.min(this.failures, RETRY_WAITS.length) - 1], true);
    this.notify();
  }

  /** After an answer: the next one goes at once when something is waiting (and no retry is set for later). */
  private next() {
    if (this.closed) return;
    if (!(this.timer != null && this.timerIsRetry) && (this.needLoad || this.dirty)) this.attempt();
    if (!this.going) this.answered();
  }

  private reload() {
    this.going = true;
    this.busy();
    this.notify();
    this.o.load().then(
      (theirs) => {
        this.going = false;
        if (this.closed) return;
        this.needLoad = false;
        this.takeTheirs(theirs);
        this.next();
      },
      (e: unknown) => {
        this.going = false;
        if (this.closed) return;
        const status = statusOf(e);
        if (status === 401 || status === 403) this.refused(e);
        else this.failed();
        this.next();
      },
    );
  }

  /** The newest kept copy with this page's changes on top: shown, and saved when it differs. */
  private takeTheirs(theirs: Saved<T>) {
    const from = this.base;
    const mine = this.current;
    const merged = from && mine != null ? this.o.merge(from.data, mine, theirs.data) : theirs.data;
    this.base = theirs;
    if (this.o.same(merged, theirs.data)) {
      this.current = theirs.data;
      this.dirty = false;
      this.cancelSoon();
      this.o.onSaved?.();
    } else {
      this.current = merged;
      this.dirty = true;
      this.o.onUnsaved?.(theirs, merged);
      if (!this.going && !(this.timer != null && this.timerIsRetry)) this.schedule(0);
    }
    this.o.onRebased?.(this.current as T, theirs);
    this.notify();
  }
}

/** The worst of several savers' states, for the one state shown on the canvas. */
export function together(snaps: SaverSnapshot[]): SaverSnapshot {
  const order: SaveState[] = ['saved', 'saving', 'failing', 'stopped'];
  let state: SaveState = 'saved';
  for (const snap of snaps) if (order.indexOf(snap.state) > order.indexOf(state)) state = snap.state;
  return {
    state,
    problem: snaps.find((snap) => snap.state === state && snap.problem)?.problem ?? '',
    unsaved: snaps.some((snap) => snap.unsaved),
    canDiscard: snaps.some((snap) => snap.state === state && snap.canDiscard),
  };
}
