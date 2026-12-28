// The cover of a project with nothing in it yet (Task 25, I7): the studio's frame mark on a colour of its own, taken
// from the project's name, so two empty projects side by side look different without reading two initials.

import type { CSSProperties } from 'react';
import s from './ProjectCover.module.css';

/** A hue (0-359) from a name: the same name always gets the same colour. */
export function hueOf(name: string) {
  let hue = 7;
  for (const char of name.trim().toLowerCase()) hue = (hue * 31 + (char.codePointAt(0) ?? 0)) % 360;
  return hue;
}

/** Fills the cover box it is put in (position: relative there). */
export function EmptyCover({ name }: { name: string }) {
  return (
    <span className={s.empty} style={{ '--hue': hueOf(name) } as CSSProperties} aria-hidden="true">
      <svg viewBox="0 0 48 48" className={s.mark}>
        <path d="M6 16V8a2 2 0 0 1 2-2h8M32 6h8a2 2 0 0 1 2 2v8M42 32v8a2 2 0 0 1-2 2h-8M16 42H8a2 2 0 0 1-2-2v-8" />
        <circle cx="24" cy="24" r="3" />
      </svg>
    </span>
  );
}
