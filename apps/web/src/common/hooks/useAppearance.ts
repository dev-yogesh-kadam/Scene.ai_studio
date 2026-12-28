// Light, dark or the computer's own ('system'), and the Motion setting: 'full', 'calm' (Less), or 'system' (Auto: what
// the computer asks for). Kept in this browser for the next visit; public/theme.js applies both before the page paints.
// Nothing kept: the studio moves in full (Task 27, G4: its owner's computer asks for less motion and wants it), the
// console follows the computer.

import { useState, useSyncExternalStore } from 'react';
import type { Choice } from '../components/Segmented';
import { prefs } from '../prefs';

export type Theme = 'light' | 'dark' | 'system';
export type Motion = 'full' | 'calm' | 'system';

export const THEMES: Choice<Theme>[] = [
  { id: 'light', label: 'Light' },
  { id: 'dark', label: 'Dark' },
  { id: 'system', label: 'Auto', hint: 'Same as this computer' },
];
export const MOTIONS: Choice<Motion>[] = [
  { id: 'full', label: 'Full' },
  { id: 'calm', label: 'Less', hint: 'Nothing moves by itself' },
  { id: 'system', label: 'Auto', hint: 'Same as this computer' },
];

declare global {
  interface Window {
    sceneMotion?: () => void; // set by public/theme.js
  }
}

export function applyTheme(theme: Theme) {
  if (theme === 'system') delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = theme;
  prefs.set('scene.theme', theme);
}

/** Keeps the choice (Auto too: with nothing kept the studio moves in full) and applies it at once (theme.js). */
export function applyMotion(choice: Motion) {
  prefs.set('scene.motion', choice);
  window.sceneMotion?.();
}

const MOTION_KEPT = new Set<string>(['full', 'calm', 'system']);
const isStudio = () => document.documentElement.dataset.app === 'studio';

export const themeChoice = () => (prefs.get('scene.theme') || 'system') as Theme;
export const motionChoice = (): Motion => {
  const kept = prefs.get('scene.motion');
  return MOTION_KEPT.has(kept) ? (kept as Motion) : isStudio() ? 'full' : 'system';
};

/** Calm motion (the Motion setting, or the computer's own on Auto) puts every animation at its end at once. */
export const reducedMotion = () => document.documentElement.dataset.motion === 'calm';

// data-motion on <html> changes when the setting does (theme.js), or the computer's wish on Auto
function watchMotion(changed: () => void) {
  if (typeof MutationObserver === 'undefined') return () => {};
  const watch = new MutationObserver(changed);
  watch.observe(document.documentElement, { attributes: true, attributeFilter: ['data-motion'] });
  return () => watch.disconnect();
}

/** Calm motion now, and again whenever it changes: for what moves by itself from code (a loop, a slideshow). */
export function useCalm() {
  return useSyncExternalStore(watchMotion, reducedMotion, () => false);
}

export function useAppearance() {
  const [theme, setTheme] = useState<Theme>(themeChoice);
  const [motion, setMotion] = useState<Motion>(motionChoice);
  return {
    theme,
    motion,
    setTheme: (t: Theme) => {
      applyTheme(t);
      setTheme(t);
    },
    setMotion: (m: Motion) => {
      applyMotion(m);
      setMotion(m);
    },
  };
}
