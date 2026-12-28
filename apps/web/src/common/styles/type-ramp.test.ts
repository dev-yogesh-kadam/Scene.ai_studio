// Every stylesheet keeps to the type ramp (Task 26, D2): a font size is one of the nine named styles' sizes, or a
// --t-* token, or inherited. A new font-size or font: outside the ramp fails here, with the file, line and value.
//
//   --t-large 30 · --t-title1 22 · --t-title2 17 · --t-title3 15 · --t-headline 13 · --t-body 13 · --t-reading 14
//   --t-callout 12 · --t-caption 11            (common/styles/tokens.css; nothing below 11 px)
import { describe, expect, it } from 'vitest';

// every stylesheet of the app (src/), as text: Vite reads them for the test, the build never sees this
const RAW = import.meta.glob<string>('/src/**/*.css', { query: '?raw', import: 'default', eager: true });
const SHEETS = Object.entries(RAW).map(([path, text]) => ({ path: path.replace(/^\/src\//, ''), text }));
const RAMP = new Set([11, 12, 13, 14, 15, 17, 22, 30]);

// Stylesheets that keep sizes of their own, and why.
const ALLOWED = [
  'common/landing/', // the landing page: its own type (Archivo, sizes that follow the window), Task 24's lane
  'studio/pages/landing/', // the same landing page
  'studio/pages/home/', // Home (Task 25's lane): to be brought onto the ramp in that lane, then this line goes
];

/** The size a font-size or font: value sets: '13px', 'var(--t-body)', 'inherit', or what it is when none of those. */
function sizeOf(property: 'font-size' | 'font', value: string): string {
  const v = value.trim().replace(/\s+/g, ' ');
  if (/^var\(--t-[a-z0-9]+\)$/.test(v) || /^(inherit|initial|unset|revert|0)$/.test(v)) return v;
  if (property === 'font-size') return v;
  // the shorthand: [style] [weight] size[/line-height] family; the size is the first length, calc() and all
  const words: string[] = [];
  let word = '';
  let depth = 0;
  for (const ch of v) {
    if (ch === '(') depth++;
    if (ch === ')') depth--;
    if (depth === 0 && (ch === ' ' || ch === '/' || ch === ',')) {
      if (word) words.push(word);
      word = '';
    } else word += ch;
  }
  if (word) words.push(word);
  const size = words.find((w) => /^[\d.]+(px|em|rem|%|vw|vh)$/.test(w) || /^(calc|clamp|min|max)\(/.test(w));
  return size ?? v;
}

/** True when the size is on the ramp: a token, inherited, or a ramp size in px (also as the base of a calc()). */
function onRamp(size: string): boolean {
  if (/^var\(--t-[a-z0-9]+\)$/.test(size) || /^(inherit|initial|unset|revert|0)$/.test(size)) return true;
  const px = /^([\d.]+)px$/.exec(size);
  if (px) return RAMP.has(Number(px[1]));
  // a canvas label that grows with the zoom: calc(12px * var(--inv, 1)): its base must be on the ramp
  const scaled = /^calc\(\s*([\d.]+)px\s*\*\s*(?:var|min)\(/.exec(size);
  if (scaled) return RAMP.has(Number(scaled[1]));
  return false;
}

/** Every font-size and font: declaration of a stylesheet that is off the ramp, as "line: property: value". */
function offRamp(css: string): string[] {
  const text = css.replace(/\/\*[\s\S]*?\*\//g, (c) => c.replace(/[^\n]/g, ' ')); // comments out, lines kept
  const found: string[] = [];
  const declaration = /(?:^|[;{\s])(font-size|font)\s*:\s*([^;{}]+)/g;
  for (let m = declaration.exec(text); m; m = declaration.exec(text)) {
    const [, property, value] = m;
    const size = sizeOf(property as 'font-size' | 'font', value);
    if (!onRamp(size)) {
      const line = text.slice(0, m.index + m[0].indexOf(property)).split('\n').length;
      found.push(`${line}: ${property}: ${value.trim().replace(/\s+/g, ' ')}`);
    }
  }
  return found;
}

describe('the type ramp', () => {
  it('reads the sizes the way a browser does', () => {
    expect(offRamp('a { font: var(--t-body); font-size: 13px; font: 600 12px/16px var(--sans) }')).toEqual([]);
    expect(
      offRamp('a { font: 600 calc(12px * var(--inv, 1))/1.3 var(--sans); font-size: inherit; font: inherit }'),
    ).toEqual([]);
    expect(offRamp('a {\n  font-size: 16px;\n}\nb { font: 650 18px/1.3 var(--display) }')).toEqual([
      '2: font-size: 16px',
      '4: font: 650 18px/1.3 var(--display)',
    ]);
    expect(offRamp('a { font-size: 10px } /* font-size: 9px */')).toEqual(['1: font-size: 10px']);
    expect(offRamp('a { font: 500 12.5px/1 var(--sans) }')).toEqual(['1: font: 500 12.5px/1 var(--sans)']);
  });

  it('every stylesheet outside the landing page keeps to it', () => {
    expect(SHEETS.length).toBeGreaterThan(50);
    const off = SHEETS.filter(({ path }) => !ALLOWED.some((allowed) => path.startsWith(allowed))).flatMap(
      ({ path, text }) => offRamp(text).map((at) => `${path}:${at}`),
    );
    expect(off, 'font sizes off the ramp: use a --t-* token or a ramp size (11 12 13 14 15 17 22 30)').toEqual([]);
  });
});
