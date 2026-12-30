// Signing out after 2 hours away (Task 36, 33-auto-logout.md). The server decides (api/deps.session_user: a session
// whose last activity ping is older than idle_minutes is deleted); the page keeps the same clock so it can warn first.
//
// Activity is a person at the keyboard: a mouse move, click, key, scroll or touch in any Studio tab of this browser.
// Background requests, the live connection, a running generation or an agent turn never count. While someone is
// active, one tab sends POST /api/auth/active at most every few minutes; the time of the last ping that worked is kept
// in localStorage, so every tab counts from the same moment, and a sign-out in one is seen by all (OUT_KEY).
//
// The page counts from the moment a ping was *sent*, the server from when it arrived: the page's two hours always end
// first, so its warning comes before the server refuses anything.

import type { Me } from '@scene/shared/types/api';
import { PAGES } from './pages';
import { returnAddress } from './links';

export const ACTIVE_KEY = 'scene.idle.active'; // ms: the last activity ping that worked, for every tab
export const OUT_KEY = 'scene.idle.out'; // {at, reason}: a tab signed out; every other one follows
export const KEPT_KEY = 'scene.idle.kept'; // + ':' + page + '#' + tab: text being typed when the idle sign-out came

const MINUTE = 60_000;
/** The warning comes this long before the end: 5 minutes of 2 hours (a short test setting gets a quarter of its time). */
export const warnBefore = (idleMs: number) => Math.min(5 * MINUTE, idleMs / 4);
/** The most often an activity ping is sent while someone is active: every 3 minutes (an eighth of a short setting). */
export const pingEvery = (idleMs: number) => Math.min(3 * MINUTE, idleMs / 8);
/** Shortly before the end the page's saves are sent (saveBeforeSignOut), while the session still holds. */
export const saveBefore = (idleMs: number) => Math.min(15_000, idleMs / 8);
const RETRY_AFTER = 10_000; // a ping that failed (no connection) is tried again on the next activity after this

export type SignOutReason = 'idle' | 'manual';
export type IdleState = { warning: boolean; left: number }; // left: ms until the sign-out

/** localStorage, or nothing in a browser that keeps nothing. */
export function readLocal(key: string) {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

export function writeLocal(key: string, value: string) {
  try {
    localStorage.setItem(key, value);
  } catch {
    // a browser that keeps nothing: this tab still counts on its own
  }
}

const TAB = Math.random().toString(36).slice(2); // this tab: it doesn't follow its own sign-out

/** Tells every Studio tab of this browser that this one signed out (the tab itself acts on its own). */
export function announceSignOut(reason: SignOutReason, tab = TAB) {
  writeLocal(OUT_KEY, JSON.stringify({ at: Date.now(), reason, tab }));
}

const savers = new Set<() => unknown>();

/** Something to save before an idle sign-out leaves the page (the agent's conversation): asked shortly before the end,
 *  and waited for (at most a few seconds) before the page goes to sign-in. Returns the way to take it off again. */
export function saveBeforeSignOut(save: () => unknown) {
  savers.add(save);
  return () => {
    savers.delete(save);
  };
}

/** Runs every save registered, and resolves when they are done or after `ms`, whichever is first. */
export function saveAll(ms = 5000) {
  const all = Promise.allSettled([...savers].map((save) => Promise.resolve().then(save)));
  return Promise.race([all, new Promise((done) => setTimeout(done, ms))]);
}

/** Whether an event is a person at the keyboard: sent by the browser for real input (not by a script), and a mouse
 *  move that moved. Scrolling is never counted itself (the page scrolls the chat by itself); the wheel and keys are. */
export function isPersonEvent(e: Pick<Event, 'isTrusted' | 'type'> & { movementX?: number; movementY?: number }) {
  if (!e.isTrusted) return false;
  if (e.type === 'mousemove') return !!(e.movementX || e.movementY);
  return true;
}

type Options = {
  idleMs: number;
  /** ms the server said are left (Me.idle_left): where the clock starts when no tab knows better. */
  leftMs: number;
  /** POST /api/auth/active: true when it worked. */
  ping: () => Promise<boolean>;
  onState: (state: IdleState) => void;
  /** Time's up here (`fromOtherTab` false: this tab tells the others), or another tab signed out. */
  onSignOut: (reason: SignOutReason, fromOtherTab: boolean) => void;
  /** Which tab this is (the tests' two tabs in one page); a real tab is itself. */
  tab?: string;
};

/** Whether the clock of this tab says the person has been away the whole time (a 401 then is the idle sign-out). */
export const awayNow = () => !!IdleClock.running && IdleClock.running.awayFor() >= IdleClock.running.idleMs;

export class IdleClock {
  /** This tab's clock while it runs. */
  static running: IdleClock | null = null;
  readonly idleMs: number;
  private options: Options;
  private started = 0;
  private timer: ReturnType<typeof setInterval> | undefined;
  private tried = 0;
  private sending = false;
  private stopped = false;
  private base = 0;
  private saved = false;

  constructor(options: Options) {
    this.options = options;
    this.idleMs = options.idleMs;
  }

  start() {
    const now = Date.now();
    this.started = now;
    this.base = now - Math.max(0, this.idleMs - this.options.leftMs);
    if (this.base > (Number(readLocal(ACTIVE_KEY)) || 0)) writeLocal(ACTIVE_KEY, String(this.base));
    this.timer = setInterval(() => this.tick(), 1000);
    window.addEventListener('storage', this.onStorage);
    IdleClock.running = this;
    this.tick();
    return this;
  }

  stop() {
    this.stopped = true;
    clearInterval(this.timer);
    window.removeEventListener('storage', this.onStorage);
    if (IdleClock.running === this) IdleClock.running = null;
  }

  private onStorage = (e: StorageEvent) => {
    if (e.key === ACTIVE_KEY || e.key === OUT_KEY) this.tick();
  };

  /** The last moment someone was active, in any tab. */
  last() {
    return Math.max(Number(readLocal(ACTIVE_KEY)) || 0, this.base);
  }

  awayFor() {
    return Date.now() - this.last();
  }

  /** A person did something (or chose Stay signed in, `now`): a ping when the last one is old enough. */
  activity(now = false) {
    if (this.stopped || this.sending) return;
    const at = Date.now();
    if (at - this.last() >= this.idleMs) return this.tick(); // too late: the time ran out before this
    if (!now && at - this.last() < pingEvery(this.idleMs)) return;
    if (!now && at - this.tried < RETRY_AFTER) return;
    this.tried = at;
    this.sending = true;
    this.options.ping().then(
      (ok) => {
        this.sending = false;
        if (ok && at > this.last()) writeLocal(ACTIVE_KEY, String(at));
        this.tick();
      },
      () => {
        this.sending = false;
      },
    );
  }

  tick() {
    if (this.stopped) return;
    try {
      const out = JSON.parse(readLocal(OUT_KEY) || 'null') as {
        at?: number;
        reason?: SignOutReason;
        tab?: string;
      } | null;
      if (out && typeof out.at === 'number' && out.at >= this.started && out.tab !== (this.options.tab ?? TAB)) {
        this.stop();
        return this.options.onSignOut(out.reason === 'idle' ? 'idle' : 'manual', true);
      }
    } catch {
      // not ours
    }
    const away = this.awayFor();
    if (away >= this.idleMs) {
      this.stop();
      announceSignOut('idle', this.options.tab);
      return this.options.onSignOut('idle', false);
    }
    const left = this.idleMs - away;
    if (left <= saveBefore(this.idleMs) && !this.saved) {
      this.saved = true;
      void saveAll();
    } else if (left > saveBefore(this.idleMs)) this.saved = false;
    this.options.onState({ warning: left <= warnBefore(this.idleMs), left });
  }
}

/** "2 hours", "90 minutes". */
export function awayWords(minutes: number) {
  if (minutes % 60 === 0) return `${minutes / 60} hour${minutes === 60 ? '' : 's'}`;
  return `${minutes} minute${minutes === 1 ? '' : 's'}`;
}

/** "4:59": the countdown. */
export function countdown(ms: number) {
  const s = Math.max(0, Math.ceil(ms / 1000));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
}

/** Where a tab signed out for being away goes: /signin, saying why, with the page it was on to come back to. */
export function signedOutAddress(minutes: number, path: string, search = '') {
  const next = backTo(path + search);
  return '/signin?away=' + minutes + (next ? '&next=' + encodeURIComponent(next) : '');
}

const STUDIO_PAGES = new Set([
  ...PAGES.map((p) => p.path),
  '/settings/team',
  '/settings/organization',
  '/settings/plan',
]);
const AGENT = /^\?agent=AGT[A-Za-z0-9]{13}$/;

/** The page inside the studio a `next` names, or null: a page of the studio's own (or a project's place, a shared
 *  video: links.returnAddress), never another site, a full address, a backslash or the sign-in page. */
export function backTo(next: string | null | undefined): string | null {
  if (!next || !next.startsWith('/') || next.startsWith('//') || /[\\\s]/.test(next)) return null;
  const [path, query = ''] = next.split(/(?=\?)/);
  const place = returnAddress(path, query);
  if (place) return place;
  const clean = path.length > 1 ? path.replace(/\/+$/, '') : path;
  if (/^\/project\/PRJ[A-Za-z0-9]{13}\/assets$/.test(clean)) return clean;
  if (!STUDIO_PAGES.has(clean)) return null;
  return clean + (AGENT.test(query) ? query : '');
}

/** What the sign-in page says and where it goes after, from its address (?away=, ?next=). */
export function awayOf(search: string) {
  const q = new URLSearchParams(search);
  const minutes = Number(q.get('away'));
  return {
    note: Number.isInteger(minutes) && minutes > 0 ? `You were signed out after ${awayWords(minutes)} away.` : '',
    next: backTo(q.get('next')),
  };
}

// ---------------------------------------------------------------- text being typed

// The text itself is kept and put back by typedText.ts, each tab's id and beat are in tabs.ts (both loaded when needed).
// Here: only whether any is kept (Task 40A part 2).

/** Whether any typed text is kept in this browser (a page then loads typedText.ts to put it back). */
export function hasKeptText() {
  try {
    for (let i = 0; i < localStorage.length; i++) if (localStorage.key(i)?.startsWith(KEPT_KEY + ':')) return true;
  } catch {
    // nothing kept
  }
  return false;
}

/** Whether this user's page runs the idle clock: not in an admin's read-only view, not when the studio turned it off. */
export const watchesIdle = (user: Me) => !user.viewing && (user.idle_minutes ?? 0) > 0;
