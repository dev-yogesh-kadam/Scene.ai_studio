// Text being typed when the idle sign-out came (Task 36; Task 40A part 2), kept in this browser to put back after
// signing in. Loaded only when needed (an idle sign-out, a sign-in, a chosen sign-out), so the first load stays small.
// Only boxes marked `data-keep-typed` are kept (the agent's message, the prompt boxes, notes on the canvas and a plan
// card, the brief): never a search or an address box. Each tab keeps its own (its id in sessionStorage, idle.ts): after
// signing in a tab takes its own text first, and the text of a tab that is gone (closed) goes to the first tab opened
// on that page.

import { KEPT_KEY, readLocal as read, writeLocal as write } from './idle';
import { BEAT_KEY, isGone, openTabs, tabId } from './tabs';

type KeptField = { key: string; text: string };
type Kept = { user: number; at: number; fields: KeptField[] };
const KEEP_DAYS = 7;
const FIELDS =
  'textarea, input:not([type]), input[type="text"], input[type="search"], input[type="url"], [contenteditable="true"]';

function fieldsOf(root: ParentNode) {
  const seen = new Map<string, number>();
  return Array.from(root.querySelectorAll<HTMLElement>(FIELDS))
    .filter(
      (el) =>
        !!el.closest('[data-keep-typed]') &&
        !el.closest('[data-idle-skip]') &&
        !(el as HTMLInputElement).disabled &&
        !(el as HTMLInputElement).readOnly,
    )
    .map((el) => {
      const name =
        el.getAttribute('aria-label') ||
        el.getAttribute('name') ||
        el.getAttribute('placeholder') ||
        el.getAttribute('data-placeholder') ||
        el.id ||
        '';
      const kind = el.tagName.toLowerCase() + '|' + name;
      const n = seen.get(kind) ?? 0;
      seen.set(kind, n + 1);
      return { el, key: kind + '#' + n };
    });
}

/** The words a box starts with (an example ready to send: Home's first film), which are not typed: never kept, and
 *  written over by text put back. */
const exampleOf = (el: HTMLElement) => el.getAttribute('data-keep-typed-example') ?? '';
const typed = (el: HTMLElement) => {
  const text = textOf(el);
  return text.trim() && text !== exampleOf(el) ? text : '';
};

const textOf = (el: HTMLElement) =>
  el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement
    ? el.value
    : (el.innerText ?? el.textContent ?? '');

/** The key of a page's kept text in one tab (one per page and tab: tabs signing out together don't overwrite). */
export const keptKey = (path: string, tab = tabId()) => KEPT_KEY + ':' + path + '#' + tab;

/** A kept key's page and tab (null: kept before tabs had ids). */
function keyParts(key: string) {
  const rest = key.slice(KEPT_KEY.length + 1);
  const at = rest.lastIndexOf('#');
  return at < 0 ? { path: rest, tab: null } : { path: rest.slice(0, at), tab: rest.slice(at + 1) };
}

function keptKeys() {
  try {
    return Array.from({ length: localStorage.length }, (_, i) => localStorage.key(i) ?? '').filter((key) =>
      key.startsWith(KEPT_KEY + ':'),
    );
  } catch {
    return [];
  }
}

function readKept(key: string): Kept | null {
  try {
    const kept = JSON.parse(read(key) || 'null') as Kept | null;
    return kept && typeof kept.user === 'number' && Array.isArray(kept.fields) ? kept : null;
  } catch {
    return null;
  }
}

/** Forgets one kept key, or (none named) every page's kept text. */
function forget(key?: string) {
  try {
    if (key) return localStorage.removeItem(key);
    for (const one of keptKeys()) localStorage.removeItem(one);
  } catch {
    // nothing kept
  }
}

/** Keeps what is typed in this page's marked boxes (the agent's message, a prompt, a note) in this browser, for this
 *  user and this tab only, before the idle sign-out takes the page away. A message sent, a canvas moved, are saved by
 *  the studio already; only words not sent yet live in the page alone. Nothing is kept on a sign-out the person
 *  chose. */
export function keepTypedText(user: number, path: string, root: ParentNode = document, tab = tabId()) {
  const fields = fieldsOf(root)
    .map(({ el, key }) => ({ key, text: typed(el).slice(0, 20_000) }))
    .filter((f) => f.text.trim())
    .slice(0, 20);
  if (fields.length) write(keptKey(path, tab), JSON.stringify({ user, at: Date.now(), fields } satisfies Kept));
}

/** Puts `text` into a box as typing does (React sees it); false when the box holds something already. */
function fill(el: HTMLElement, text: string) {
  if (el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement) {
    if (typed(el)) return false; // something typed is there already: never written over
    const proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    Object.getOwnPropertyDescriptor(proto, 'value')?.set?.call(el, text); // as typing does, so React sees it
    el.dispatchEvent(new Event('input', { bubbles: true }));
    return true;
  }
  if (typed(el)) return false;
  el.focus();
  if (!document.execCommand?.('insertText', false, text)) {
    el.textContent = text;
    el.dispatchEvent(new Event('input', { bubbles: true }));
  }
  return true;
}

/** Empties a box that was filled with kept text (Discard), as typing does; only while it still holds just that. */
export function unfill(el: HTMLElement, text: string) {
  if (!el.isConnected || textOf(el) !== text) return;
  if (el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement) {
    const proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    Object.getOwnPropertyDescriptor(proto, 'value')?.set?.call(el, '');
    el.dispatchEvent(new Event('input', { bubbles: true }));
    return;
  }
  el.focus();
  const range = document.createRange();
  range.selectNodeContents(el);
  const sel = window.getSelection();
  sel?.removeAllRanges();
  sel?.addRange(range);
  if (!document.execCommand?.('delete')) {
    el.textContent = '';
    el.dispatchEvent(new Event('input', { bubbles: true }));
  }
}

/** This tab's kept text for a page: its own, else (none of its own) that of a tab that is gone, taken over now so no
 *  other tab takes it too. Text of another user is thrown away, every page of it. */
/** The tabs with text kept for a page that are open now (they answer: tabs.openTabs). A crashed tab's beat may still be
 *  fresh, but it never answers: its text goes to the next tab at once. */
export function openKeptTabs(path: string, ms = 500) {
  const tabs = keptKeys()
    .map((key) => keyParts(key))
    .filter((parts) => parts.path === path && parts.tab)
    .map((parts) => parts.tab as string);
  return openTabs(tabs, ms);
}

function claim(user: number, path: string, tab: string, open?: Set<string>): Kept | null {
  const own = keptKey(path, tab);
  const keys = keptKeys().filter((key) => keyParts(key).path === path);
  for (const key of keys) {
    const kept = readKept(key);
    if (kept && kept.user !== user) {
      forget();
      return null;
    }
  }
  const mine = readKept(own);
  if (mine) return mine;
  for (const key of keys) {
    const parts = keyParts(key);
    const gone = isGone(parts.tab) || (!!open && !!parts.tab && !open.has(parts.tab));
    if (key === own || !gone) continue;
    const theirs = readKept(key);
    if (!theirs) continue;
    write(own, JSON.stringify(theirs));
    forget(key);
    return theirs;
  }
  return null;
}

/** Puts back the text kept for this page, into the marked boxes that are there now: those it finds; a box that isn't
 *  open any more gets nothing. Returns how many fields were still waiting (not there, or there and empty). Text of
 *  another user is thrown away, every page of it. `keep`: the kept text stays, to be put back again should the page
 *  draw its boxes anew while it loads (IdleWatch drops it once the boxes have kept it a moment). `filled`: told of each
 *  box given its text. */
export function restoreTypedText(
  user: number,
  path: string,
  root: ParentNode = document,
  keep = false,
  {
    tab = tabId(),
    filled,
    open,
  }: {
    tab?: string;
    filled?: (el: HTMLElement, text: string) => void;
    /** The tabs known to be open now (openKeptTabs); without it, a tab is open while its beat is fresh. */
    open?: Set<string>;
  } = {},
) {
  const kept = claim(user, path, tab, open);
  if (!kept) return 0;
  const key = keptKey(path, tab);
  if (Date.now() - kept.at > KEEP_DAYS * 86_400_000) {
    forget(key);
    return 0;
  }
  const here = new Map(fieldsOf(root).map((f) => [f.key, f.el]));
  let empty = 0;
  const left = kept.fields.filter((f) => {
    const el = here.get(f.key);
    if (!el) return true;
    if (!typed(el)) empty += 1;
    if (fill(el, f.text)) filled?.(el, f.text);
    return false;
  });
  if (keep) return left.length + empty;
  if (left.length) write(key, JSON.stringify({ ...kept, fields: left }));
  else forget(key);
  return left.length;
}

/** On a shared computer, nothing typed by someone else waits here: at every sign-in (`user`: who signed in) the kept
 *  text of anyone else, and any older than 7 days, is thrown away; on a sign-out the person chose (no `user`), all
 *  of it. */
export function purgeKeptText(user?: number) {
  try {
    for (const key of keptKeys()) {
      const kept = readKept(key);
      if (user === undefined || !kept || kept.user !== user || Date.now() - kept.at > KEEP_DAYS * 86_400_000)
        localStorage.removeItem(key);
    }
    // the beats of tabs closed long ago (a browser that ended without saying so)
    const beats = Array.from({ length: localStorage.length }, (_, i) => localStorage.key(i) ?? '');
    for (const key of beats)
      if (key.startsWith(BEAT_KEY + ':') && Date.now() - (Number(read(key)) || 0) > 86_400_000)
        localStorage.removeItem(key);
  } catch {
    // nothing kept
  }
}

/** Drops this tab's kept text of a page (put back, discarded, or not found in time). */
export const dropTypedText = (path: string, tab = tabId()) => forget(keptKey(path, tab));
