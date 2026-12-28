// Colours come from the tokens (Task 26 Part 3, B4): a stylesheet names a colour as var(--token), never as a typed
// #hex, rgb(), rgba(), hsl(), hsla(), white or black. A new one fails here with its file, line and value: add the
// colour to packages/shared/tokens/tokens.json for both themes (npm run tokens), or use a token that is already there.
//
// Over pictures and on the viewer's dark stage, the media tokens: --on-media, --on-media-soft, --media-chip,
// --media-shade, --media-line, --media-edge, --stage, --media-accent (the same in both themes).
import { describe, expect, it } from 'vitest';

// every stylesheet of the app (src/), as text: Vite reads them for the test, the build never sees this
const RAW = import.meta.glob<string>('/src/**/*.css', { query: '?raw', import: 'default', eager: true });
const SHEETS = Object.entries(RAW).map(([path, text]) => ({ path: path.replace(/^\/src\//, ''), text }));

// Stylesheets that keep colours of their own, and why.
const SKIPPED = [
  'common/styles/tokens.css', // the tokens themselves, made from tokens.json
  'common/styles/themes.css', // the theme's own rules (scrollbars, selection, reduced transparency)
  'common/landing/', // the landing page: its own palette by design (Task 24's lane)
  'studio/pages/landing/', // the same landing page
];

// A typed colour allowed in one stylesheet: [file, the literal, why]. Keep this short.
const ALLOWED: [string, string, string][] = [];

const LITERAL = /#[0-9a-f]{3,8}\b|\b(?:rgba?|hsla?)\(|(?<![\w-])(?:white|black)(?![\w-])/gi;

/** Every typed colour of a stylesheet, as "line: property: literal". Comments, url()s and masks are left out: a mask's
 *  gradient is only its alpha (#000 there is "opaque", not a colour anyone sees). */
function typedColours(css: string): string[] {
  const text = css.replace(/\/\*[\s\S]*?\*\//g, (c) => c.replace(/[^\n]/g, ' ')); // comments out, lines kept
  const found: string[] = [];
  const declaration = /(?:^|[;{\s])(-{0,2}[a-z][a-z0-9-]*)\s*:\s*([^;{}]+)/gi;
  for (let m = declaration.exec(text); m; m = declaration.exec(text)) {
    const [, property, raw] = m;
    if (/^(-webkit-)?mask(-image)?$/i.test(property)) continue;
    const value = raw.replace(/url\([^)]*\)/gi, (u) => ' '.repeat(u.length));
    const start = m.index + m[0].indexOf(raw);
    for (const hit of value.matchAll(LITERAL)) {
      const line = text.slice(0, start + (hit.index ?? 0)).split('\n').length;
      const literal = hit[0].endsWith('(')
        ? (value.slice(hit.index).match(/^[a-z]+\([^)]*\)/i)?.[0] ?? hit[0])
        : hit[0];
      found.push(`${line}: ${property}: ${literal}`);
    }
  }
  return found;
}

describe('colours only from tokens', () => {
  it('finds typed colours the way they are written', () => {
    expect(
      typedColours('a { color: var(--text); background: color-mix(in srgb, var(--bad) 20%, transparent) }'),
    ).toEqual([]);
    expect(typedColours('a {\n  color: #fff;\n  box-shadow:\n    0 1px 2px rgba(0, 0, 0, 0.3);\n}')).toEqual([
      '2: color: #fff',
      '4: box-shadow: rgba(0, 0, 0, 0.3)',
    ]);
    expect(typedColours('a { color: white; border: 1px solid hsl(0 0% 50%); --x: #123456 }')).toEqual([
      '1: color: white',
      '1: border: hsl(0 0% 50%)',
      '1: --x: #123456',
    ]);
    // not colours: comments, white-space, a url's #fragment, a mask's alpha, the Home cover's oklch formula
    expect(
      typedColours(
        '/* #fff */ a { white-space: nowrap; background: url(#grain); mask: linear-gradient(#000, transparent); ' +
          '-webkit-mask-image: linear-gradient(#000 65%, transparent); background: oklch(0.7 0.1 var(--hue)) }',
      ),
    ).toEqual([]);
  });

  it('every stylesheet outside the tokens and the landing page names its colours by token', () => {
    const typed = SHEETS.filter(({ path }) => !SKIPPED.some((skip) => path.startsWith(skip))).flatMap(
      ({ path, text }) =>
        typedColours(text)
          .filter((hit) => !ALLOWED.some(([file, literal]) => file === path && hit.endsWith(': ' + literal)))
          .map((hit) => `${path}:${hit}`),
    );
    expect(typed, 'Use a token (packages/shared/tokens/tokens.json) instead of:\n' + typed.join('\n')).toEqual([]);
  });

  it('reads the stylesheets (the glob found them)', () => {
    expect(SHEETS.length).toBeGreaterThan(50);
    expect(SHEETS.some(({ path }) => path === 'common/media/Viewer.module.css')).toBe(true);
  });
});
