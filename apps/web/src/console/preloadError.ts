// A console tab opened before the studio was built again asks for a section's file the new build no longer has: load the
// new build, once (a second failure within a minute is a real one, and shows), as the studio does (studio/main.tsx).
// Only when the person opened something: a section fetched ahead because the pointer rested on its menu item
// (sectionList.preload) that fails is let go quietly, so a form being filled in is never lost to a reload; the
// section is asked for again when it is opened, and that failure reloads.

import { onlyPreloading } from './sectionList';

export function onPreloadError(e: Event) {
  if (onlyPreloading()) return; // not prevented: the fetch ahead fails, and is caught there
  try {
    const last = Number(sessionStorage.getItem('scene.console.reloaded') || 0);
    if (Date.now() - last < 60_000) return;
    sessionStorage.setItem('scene.console.reloaded', String(Date.now()));
  } catch {
    // no storage: reload anyway
  }
  e.preventDefault();
  window.location.reload();
}
