// What plays on the canvas, in one place (Task 13): the frame pinned by its play button (it goes on until it is paused,
// ends, or another is pinned) and the one the pointer rests on (it stops when the pointer leaves). Never two sounds at
// once: while something pinned is heard, a hovered video plays silent and a hovered sound doesn't play. Sound on for
// hovered videos is the person's choice for this visit only (every visit starts silent). Whether hover may start at
// all is the page's to say (setHoverGate: not while dragging, panning, drawing, picking...); a dialog opening, the
// window going to the background or losing focus stops it at once; a board that moved under a resting pointer never
// starts one (the pointer itself has to move). At most three videos are kept ready after they stop; any other is
// unloaded (its download stopped).

export type Player = {
  el: HTMLMediaElement;
  stop: () => void; // the hovered one stops (and its poster is back)
  pause: () => void; // the pinned one pauses (and is no longer pinned)
  audible: () => boolean; // it is heard now
};

export const playing: { pinned: Player | null; hovered: Player | null } = { pinned: null, hovered: null };

export const REST = 250; // ms the pointer rests on a frame before it plays
export const TINY = 1 / 3; // zoom under which a frame (under about 80 px on screen) shows no buttons and plays nothing
const READY = 3; // videos kept loaded after they stop

// Two things frames redraw for: the sound choice (frames with a sound button), sound allowed (a frame that asked).
type Topic = 'sound' | 'allowed';
const listeners: Record<Topic, Set<() => void>> = { sound: new Set(), allowed: new Set() };
const tell = (topic: Topic) => listeners[topic].forEach((fn) => fn());
export const subscribe = (topic: Topic, fn: () => void) => {
  listeners[topic].add(fn);
  return () => void listeners[topic].delete(fn);
};

// Sound on for hovered videos: for this visit only.
let soundOn = false;
export const sound = {
  on: () => soundOn,
  set(on: boolean) {
    if (soundOn === on) return;
    soundOn = on;
    tell('sound');
  },
};

type Activation = { userActivation?: { hasBeenActive: boolean } };
/** Whether the browser lets the page make sound yet: its own answer where it gives one (a click or most keys count;
 *  Ctrl or Esc alone don't), else whether the person has clicked or pressed a key here. */
let pressed = false;
export const soundAllowed = () => {
  const told = (navigator as Navigator & Activation).userActivation;
  return told ? told.hasBeenActive : pressed;
};

let gate: () => boolean = () => false;
let lastPointer = 0; // when the pointer itself last moved
let lastBoard = 0; // when the board last moved (under a pointer that may not have)
let started = false;

/** The page's say on whether hover may play now (and the listeners it needs, once). */
export function setHoverGate(fn: () => boolean) {
  gate = fn;
  if (started || typeof window === 'undefined') return;
  started = true;
  window.addEventListener(
    'pointermove',
    (e) => {
      if (e.pointerType === 'mouse') lastPointer = performance.now();
    },
    true,
  );
  const activate = () => {
    if (pressed) return;
    pressed = true;
    tell('allowed');
  };
  window.addEventListener('pointerdown', activate, true);
  window.addEventListener('keydown', activate, true);
  document.addEventListener('visibilitychange', () => document.visibilityState === 'hidden' && stopHovered());
  window.addEventListener('blur', stopHovered);
  // any dialog opening (the viewer, a question, the shortcut sheet) stops what is hovered at once
  new MutationObserver(() => {
    if (document.querySelector('dialog[open]')) stopHovered();
  }).observe(document.documentElement, { attributes: true, attributeFilter: ['open'], subtree: true });
}

/** Hover may start: the page allows it, the window is in front and has the focus, no dialog is open, and the pointer
 *  moved after the board last did. */
export const mayHover = () =>
  document.visibilityState === 'visible' &&
  document.hasFocus() &&
  lastPointer > lastBoard &&
  !document.querySelector('dialog[open]') &&
  gate();

/** The board moved (a pan, a zoom, a glide, a drop): what was hovered stops, and nothing starts until the pointer
 *  moves. */
export function boardMoved() {
  lastBoard = performance.now();
  stopHovered();
}

export function stopHovered() {
  const was = playing.hovered;
  playing.hovered = null;
  was?.stop();
}

/** Everything stops: the hovered one and the pinned one (the viewer opens: it plays there instead). */
export function stopAll() {
  stopHovered();
  const was = playing.pinned;
  playing.pinned = null;
  was?.pause();
}

/** Something pinned is heard: hovered videos stay silent, hovered sounds don't play. */
export const pinnedHeard = () => !!playing.pinned && playing.pinned.audible();

/** This player is now the hovered one (the one before it stops). */
export function hover(player: Player) {
  if (playing.hovered && playing.hovered.el !== player.el) stopHovered();
  playing.hovered = player;
  forget(player.el);
}

/** This player is now the pinned one: the one pinned before pauses; if it was the hovered one, it no longer is. A
 *  hovered one that would be heard with it goes quiet (never two sounds). */
export function pin(player: Player) {
  const before = playing.pinned;
  playing.pinned = player;
  if (before && before.el !== player.el) before.pause();
  if (playing.hovered?.el === player.el) playing.hovered = null;
  else if (playing.hovered?.audible()) stopHovered();
  forget(player.el);
}

export function unpin(el: HTMLMediaElement) {
  if (playing.pinned?.el === el) playing.pinned = null;
}

/** Stop a media element's download: no source, loaded again (empty). */
export function unload(el: HTMLMediaElement) {
  el.pause();
  el.removeAttribute('src');
  el.load();
}

const ready: HTMLMediaElement[] = [];
/** Not kept ready any more: it plays again, or it is gone from the page. */
export const forget = (el: HTMLMediaElement) => {
  const at = ready.indexOf(el);
  if (at >= 0) ready.splice(at, 1);
};

/** A video stopped: kept ready when it has loaded whole (the last three), else unloaded so its download stops. */
export function leave(el: HTMLMediaElement) {
  el.pause();
  const whole =
    el.buffered.length > 0 && el.duration > 0 && el.buffered.end(el.buffered.length - 1) >= el.duration - 0.1;
  if (!whole) return unload(el);
  forget(el);
  ready.push(el);
  while (ready.length > READY) unload(ready.shift()!);
}

/** Whether a video has a sound track, once it has played a moment (for an item made before Studio kept it): what the
 *  browser says, or null when it can't tell. Kept per address for the visit; a sound once found stays found. */
const heard = new Map<string, boolean>();
export const knownSound = (url: string) => heard.get(url);
export function findSound(url: string, el: HTMLMediaElement) {
  if (heard.get(url) === true) return true;
  const v = el as HTMLMediaElement & {
    mozHasAudio?: boolean;
    webkitAudioDecodedByteCount?: number;
    audioTracks?: { length: number };
  };
  const can = v.mozHasAudio !== undefined || v.webkitAudioDecodedByteCount !== undefined || !!v.audioTracks;
  if (!can) return null;
  const has =
    v.mozHasAudio === true ||
    (v.webkitAudioDecodedByteCount ?? 0) > 0 ||
    (v.audioTracks ? v.audioTracks.length > 0 : false);
  heard.set(url, has);
  return has;
}
