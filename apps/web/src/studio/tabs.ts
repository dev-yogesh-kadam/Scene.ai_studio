// Each Studio tab's id (in sessionStorage, so it outlives the sign-in in the same tab) and its beat in localStorage, so
// the typed text (typedText.ts) and the canvas copies (canvasCopy.ts) of a tab that is gone can go to the next one, and
// those of a tab still open are left to it (Task 40A). Loaded after the first load (session.tsx starts the beat).

import { readLocal, writeLocal } from './idle';

export const TAB_KEY = 'scene.idle.tab'; // sessionStorage: this tab's id, for its kept text
export const BEAT_KEY = 'scene.idle.beat'; // + ':' + tab: when that tab last said it is open (localStorage)
const BEAT_EVERY = 10_000;
/** A tab not heard of for this long is gone (closed); a hidden tab's timers run at least once a minute. */
export const GONE_AFTER = 90_000;

let ownTab: string | null = null;

/** This tab's id for its kept text: kept in sessionStorage, so the same tab has it again after signing in. */
export function tabId() {
  if (ownTab) return ownTab;
  let id: string | null = null;
  try {
    id = sessionStorage.getItem(TAB_KEY);
  } catch {
    // no sessionStorage: a new id
  }
  if (!id) {
    id = Math.random().toString(36).slice(2, 10);
    try {
      sessionStorage.setItem(TAB_KEY, id);
    } catch {
      // a browser that keeps nothing: this page's id only
    }
  }
  ownTab = id;
  return id;
}

/** Says, every few seconds, that this tab is open (its kept text is then not another tab's to take). Returns the way to
 *  stop; a tab closed says so at once. */
export function startTabBeat(tab?: string) {
  const key = () => BEAT_KEY + ':' + (tab ?? tabId()); // the id may be renewed (a duplicated tab)
  const beat = () => writeLocal(key(), String(Date.now()));
  const gone = () => {
    try {
      localStorage.removeItem(key());
    } catch {
      // nothing kept
    }
  };
  beat();
  const timer = setInterval(beat, BEAT_EVERY);
  window.addEventListener('pagehide', gone);
  window.addEventListener('pageshow', beat); // back from the back-forward cache: open again
  const unwatch = tab ? () => {} : watchDuplicateTab(tabId, () => (renewTabId(), beat()));
  return () => {
    clearInterval(timer);
    unwatch();
    window.removeEventListener('pagehide', gone);
    window.removeEventListener('pageshow', beat);
  };
}

/** A new id for this tab (it was a duplicate of another, whose sessionStorage it was given). */
export function renewTabId() {
  ownTab = null;
  try {
    sessionStorage.removeItem(TAB_KEY);
  } catch {
    // nothing kept
  }
  return tabId();
}

export const TABS_CHANNEL = 'scene.idle.tabs';

/** A duplicated tab is given the sessionStorage of the one it copies, so the same id: on opening, a tab says its id
 *  to the others (BroadcastChannel); an open tab with that id answers, and the newcomer takes a new id (`renew`).
 *  It also answers "who is open?" (openTabs) with its id.
 *  Returns the way to stop listening. A browser with no BroadcastChannel: nothing (rare: they share one id). */
export function watchDuplicateTab(id: () => string, renew: () => void, name = TABS_CHANNEL) {
  let channel: BroadcastChannel;
  try {
    channel = new BroadcastChannel(name);
  } catch {
    return () => {};
  }
  const me = Math.random().toString(36).slice(2);
  channel.onmessage = (e: MessageEvent) => {
    const m = e.data as { type?: string; id?: string; from?: string; to?: string } | null;
    if (m?.type === 'hello' && m.id === id() && m.from !== me)
      channel.postMessage({ type: 'taken', id: m.id, to: m.from });
    if (m?.type === 'ping' && m.from !== me) channel.postMessage({ type: 'here', tab: id(), to: m.from });
    if (m?.type === 'taken' && m.to === me && m.id === id()) {
      renew();
      channel.postMessage({ type: 'hello', id: id(), from: me });
    }
  };
  channel.postMessage({ type: 'hello', id: id(), from: me });
  return () => channel.close();
}

/** Which of `tabs` are open now: those that answer over BroadcastChannel within `ms`. A tab that crashed or was killed
 *  has a fresh beat for up to 90 seconds but never answers, so its copies are not left waiting for it. With no
 *  BroadcastChannel: those whose beat is fresh. */
export function openTabs(tabs: string[], ms = 500, name = TABS_CHANNEL): Promise<Set<string>> {
  const fresh = tabs.filter((tab) => !isGone(tab));
  if (!fresh.length) return Promise.resolve(new Set());
  let channel: BroadcastChannel;
  try {
    channel = new BroadcastChannel(name);
  } catch {
    return Promise.resolve(new Set(fresh));
  }
  const me = Math.random().toString(36).slice(2);
  const open = new Set<string>();
  return new Promise((resolve) => {
    const done = () => {
      clearTimeout(timer);
      channel.close();
      resolve(open);
    };
    const timer = setTimeout(done, ms);
    channel.onmessage = (e: MessageEvent) => {
      const m = e.data as { type?: string; tab?: string; to?: string } | null;
      if (m?.type !== 'here' || m.to !== me || !m.tab || !fresh.includes(m.tab)) return;
      open.add(m.tab);
      if (open.size === fresh.length) done();
    };
    channel.postMessage({ type: 'ping', from: me });
  });
}

/** Whether a tab is gone (closed, or not heard of for 90 seconds); null: kept before tabs had ids. */
export const isGone = (tab: string | null) =>
  !tab || Date.now() - (Number(readLocal(BEAT_KEY + ':' + tab)) || 0) > GONE_AFTER;
