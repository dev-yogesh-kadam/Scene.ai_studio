// The safe triangle of the Modules list: a pointer heading for the list keeps it open, one going elsewhere does not.

import { describe, expect, it } from 'vitest';
import { inTriangle } from './ProjectMenu';

describe('inTriangle', () => {
  // the pointer left the Modules row at (100, 160); the list's near side runs from (290, 140) to (290, 400)
  const from = { x: 100, y: 160 };
  const top = { x: 290, y: 140 };
  const bottom = { x: 290, y: 400 };
  it('keeps a pointer heading for the list, straight or diagonally', () => {
    expect(inTriangle({ x: 150, y: 162 }, from, top, bottom)).toBe(true);
    expect(inTriangle({ x: 140, y: 205 }, from, top, bottom)).toBe(true); // over the rows below, towards the last module
    expect(inTriangle({ x: 285, y: 390 }, from, top, bottom)).toBe(true);
  });
  it('lets go of a pointer going down the menu, back, or past the list', () => {
    expect(inTriangle({ x: 100, y: 240 }, from, top, bottom)).toBe(false); // straight down to Manage collaborators
    expect(inTriangle({ x: 60, y: 170 }, from, top, bottom)).toBe(false);
    expect(inTriangle({ x: 200, y: 60 }, from, top, bottom)).toBe(false);
    expect(inTriangle({ x: 320, y: 500 }, from, top, bottom)).toBe(false);
  });
});
