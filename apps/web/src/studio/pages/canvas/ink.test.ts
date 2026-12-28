import { describe, expect, it } from 'vitest';
import {
  MAX_POINTS,
  MAX_WIDTH,
  fitInk,
  inkBox,
  jsonBytes,
  moved,
  newId,
  onStroke,
  pathOf,
  readInk,
  readInks,
  simplify,
  simplifyToFit,
  type StrokeMark,
  type TextMark,
} from './ink';

const text = (extra: Partial<TextMark> = {}): TextMark => ({
  type: 'text',
  x: 10,
  y: 20,
  w: 0,
  text: 'नमस्ते ₹500',
  size: 40,
  font: 'devanagari',
  color: '#ffffff',
  z: 1,
  at: 1,
  ...extra,
});
const stroke = (points: number[], extra: Partial<StrokeMark> = {}): StrokeMark => ({
  type: 'stroke',
  points,
  color: '#ff453a',
  width: 10,
  z: 1,
  at: 1,
  ...extra,
});

describe('a text or a stroke as it is kept', () => {
  it('keeps the words as words, Hindi and ₹ too, and drops unknown fields', () => {
    expect(readInk('t1', { ...text({ text: '<script>alert(1)</script>' }), html: '<b>' })).toEqual(
      text({ text: '<script>alert(1)</script>' }),
    );
    expect(readInk('t1', text())).toEqual(text());
  });

  it('sizes from 8 to 500, fonts from the list, colours as #rrggbb, at most 5,000 characters', () => {
    expect(readInk('t', text({ size: 8 }))).not.toBeNull();
    expect(readInk('t', text({ size: 500 }))).not.toBeNull();
    expect(readInk('t', text({ size: 7 }))).toBeNull();
    expect(readInk('t', text({ size: 501 }))).toBeNull();
    expect(readInk('t', text({ font: 'Comic Sans' }))).toBeNull();
    expect(readInk('t', text({ color: 'red' }))).toBeNull();
    expect(readInk('t', text({ color: '#FFFFFF' }))).toBeNull();
    expect(readInk('t', text({ text: 'a'.repeat(5000) }))).not.toBeNull();
    expect(readInk('t', text({ text: 'a'.repeat(5001) }))).toBeNull();
    expect(readInk('bad id!', text())).toBeNull();
    expect(readInk('t', text({ x: Number.NaN }))).toBeNull();
  });

  it('a stroke: pairs of finite numbers and a thickness', () => {
    expect(readInk('s', stroke([0, 0, 10, 10]))).toEqual(stroke([0, 0, 10, 10]));
    expect(readInk('s', stroke([0, 0, 10]))).toBeNull();
    expect(readInk('s', stroke([0, 0, Infinity, 1]))).toBeNull();
    expect(readInk('s', stroke([0, 0], { width: 0 }))).toBeNull();
    expect(readInks({ a: stroke([1, 2]), b: { type: 'nonsense' } })).toEqual({ a: stroke([1, 2]) });
  });

  it('ids made in the page are new each time and fit the pattern', () => {
    const ids = new Set(Array.from({ length: 200 }, newId));
    expect(ids.size).toBe(200);
    for (const id of ids) expect(readInk(id, text())).not.toBeNull();
  });
});

describe('drawing', () => {
  it('simplifies a stroke and keeps its shape', () => {
    const line = Array.from({ length: 50 }, (_, i) => [i, i * 0.001]).flat(); // nearly straight
    expect(simplify(line)).toEqual([0, 0, 49, 0]);
    const corner = [0, 0, 5, 0, 10, 0, 10, 5, 10, 10];
    expect(simplify(corner)).toEqual([0, 0, 10, 0, 10, 10]);
  });

  it('draws a smooth path, a dot for one point', () => {
    expect(pathOf([1, 2])).toBe('M1 2h0.01');
    expect(pathOf([0, 0, 10, 10])).toBe('M0 0L10 10');
    expect(pathOf([0, 0, 10, 0, 10, 10])).toContain('Q10 0');
  });

  it('knows when a point is on the line, its thickness and some slack counted', () => {
    const s = stroke([0, 0, 100, 0], { width: 10 });
    expect(onStroke(s, 50, 4)).toBe(true);
    expect(onStroke(s, 50, 8)).toBe(false);
    expect(onStroke(s, 50, 8, 4)).toBe(true);
    expect(onStroke(s, 120, 0)).toBe(false);
  });

  it('moves a text and a stroke', () => {
    expect(moved(text(), 8, -8)).toMatchObject({ x: 18, y: 12 });
    expect(moved(stroke([0, 0, 1, 1]), 8, -8)).toMatchObject({ points: [8, -8, 9, -7] });
  });
});

describe('kept within the limits, never dropped', () => {
  it('a very long stroke is simplified until it fits, keeping its ends', () => {
    // a long wiggly line drawn close up: far more than MAX_POINTS numbers after a fine simplify
    const long = Array.from({ length: 20000 }, (_, i) => [i, Math.sin(i / 3) * 40]).flat();
    expect(simplify(long, 0.1).length).toBeGreaterThan(MAX_POINTS);
    const kept = simplifyToFit(long, 0.1);
    expect(kept.length).toBeLessThanOrEqual(MAX_POINTS);
    expect(kept.slice(0, 2)).toEqual([0, 0]);
    expect(kept[kept.length - 2]).toBe(19999);
    expect(readInk('s', { ...stroke(kept) })).not.toBeNull();
    expect((fitInk(stroke(long)) as StrokeMark).points.length).toBeLessThanOrEqual(MAX_POINTS);
  });

  it('a text dragged too wide, sized too big or too long is brought within them', () => {
    const fitted = fitInk(text({ w: 99999, size: 900, text: 'अ'.repeat(6000) })) as TextMark;
    expect(fitted).toMatchObject({ w: MAX_WIDTH, size: 500 });
    expect(fitted.text.length).toBe(5000);
    expect(readInk('t', fitted)).not.toBeNull();
    expect(fitInk(text({ size: 2 }))).toMatchObject({ size: 8 });
  });

  it('a mark has its real box; sizes are counted in UTF-8 bytes, as the studio counts them', () => {
    expect(inkBox(text({ text: 'ab\ncd', size: 40, w: 0 }))).toMatchObject({ x: 10, y: 20, h: 100 });
    expect(inkBox(text({ w: 300 })).w).toBe(300);
    expect(inkBox(stroke([0, 0, 100, 50], { width: 10 }))).toEqual({ x: -5, y: -5, w: 110, h: 60 });
    expect(jsonBytes('नम')).toBe(8); // two letters of 3 bytes and the quotes
    expect(jsonBytes('ab')).toBe(4);
  });
});
