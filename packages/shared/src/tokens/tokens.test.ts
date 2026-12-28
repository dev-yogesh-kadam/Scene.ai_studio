// The theme's colours stay legible (Task 23, B1): WCAG 2 contrast, the maths of the UI review's schemes.js. Relative
// luminance of sRGB, then (lighter + 0.05) / (darker + 0.05). A ground with alpha (rgba) is laid over what it sits on.
import { describe, expect, it } from 'vitest';
import tokens from '../../tokens/tokens.json';

type Rgb = [number, number, number];

function parse(colour: string): { rgb: Rgb; alpha: number } {
  const hex = /^#([0-9a-f]{6})$/i.exec(colour.trim());
  if (hex) return { rgb: [0, 2, 4].map((i) => parseInt(hex[1].slice(i, i + 2), 16)) as Rgb, alpha: 1 };
  const rgba = /^rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)\s*(?:,\s*([\d.]+)\s*)?\)$/i.exec(colour.trim());
  if (rgba) return { rgb: [Number(rgba[1]), Number(rgba[2]), Number(rgba[3])], alpha: rgba[4] ? Number(rgba[4]) : 1 };
  throw new Error(`Not a colour: ${colour}`);
}

/** The colour laid over what is under it (its alpha mixes the two). */
function over(colour: string, under: Rgb): Rgb {
  const { rgb, alpha } = parse(colour);
  return rgb.map((c, i) => c * alpha + under[i] * (1 - alpha)) as Rgb;
}

/** The colour as seen: laid over an opaque ground when it has alpha. */
function seen(colour: string, ground?: string): Rgb {
  const { rgb, alpha } = parse(colour);
  if (alpha >= 1) return rgb;
  if (!ground) throw new Error(`${colour} has alpha: say what it lies on`);
  return over(colour, seen(ground));
}

function luminance([r, g, b]: Rgb) {
  const lin = (c: number) => {
    const v = c / 255;
    return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
}

/** The contrast of words `fg` on `bg` (`bg` laid over `ground` when it has alpha, and `fg` over that when it has). */
function contrast(fg: string, bg: string, ground?: string) {
  const under = seen(bg, ground);
  const [a, b] = [luminance(over(fg, under)), luminance(under)].sort((x, y) => x - y);
  return (b + 0.05) / (a + 0.05);
}

/** A theme with every value that is only another token (`var(--accent)`) read as that token's value. */
function resolved(theme: Record<string, string>): Record<string, string> {
  const value = (v: string, depth = 0): string => {
    const ref = /^var\(--([a-z0-9-]+)\)$/.exec(v.trim());
    return ref && theme[ref[1]] !== undefined && depth < 8 ? value(theme[ref[1]], depth + 1) : v;
  };
  return Object.fromEntries(Object.entries(theme).map(([k, v]) => [k, value(v)]));
}

// The light theme names only what differs from the dark one (tokens.css lays it over the dark values).
const THEMES: [string, Record<string, string>][] = [
  ['dark', resolved(tokens.web.dark)],
  ['light', resolved({ ...tokens.web.dark, ...tokens.web.light })],
];

describe.each(THEMES)('the %s theme', (_name, theme) => {
  it('keeps text, muted and faint words at 4.5:1 or more on bg, surface and raised', () => {
    for (const fg of ['text', 'muted', 'faint'])
      for (const bg of ['bg', 'surface', 'raised']) {
        const ratio = contrast(theme[fg], theme[bg]);
        expect(ratio, `${fg} on ${bg}: ${ratio.toFixed(2)}:1`).toBeGreaterThanOrEqual(4.5);
      }
  });

  it('keeps the label of a filled button at 4.5:1 or more', () => {
    for (const [fg, bg] of [
      ['on-brand', 'brand'],
      ['on-primary', 'primary'],
      // an accent fill is the brand blue; accent and agent themselves are the accent as text
      ['on-accent', 'brand'],
      ['on-agent', 'brand'],
      // a danger button and the yellow "viewing as" bar (Task 26 Part 3, B4)
      ['on-bad', 'bad-fill'],
      ['on-warning', 'status-warning'],
    ]) {
      const ratio = contrast(theme[fg], theme[bg]);
      expect(ratio, `${fg} on ${bg}: ${ratio.toFixed(2)}:1`).toBeGreaterThanOrEqual(4.5);
    }
  });

  // Over pictures and on the viewer's dark stage (Task 26 Part 3, B4). A picture can be anything, so a chip or shade
  // with alpha is checked over a white picture, the worst case for white words; the light pill over a black one.
  it('keeps words and marks over pictures and on the viewer stage at 4.5:1 or more', () => {
    for (const [fg, bg, picture] of [
      ['on-media', 'media-chip', '#ffffff'],
      ['on-media', 'media-chip-strong', '#ffffff'],
      ['on-media', 'media-shade', '#ffffff'],
      ['on-media-soft', 'media-shade', '#ffffff'],
      ['on-media-ok', 'media-chip-strong', '#ffffff'],
      ['on-media-bad', 'media-chip-strong', '#ffffff'],
      ['on-media-pill', 'media-pill', '#000000'],
      ['on-media', 'stage', undefined],
      ['on-media-soft', 'stage', undefined],
      ['media-accent', 'stage', undefined],
    ] as const) {
      const ratio = contrast(theme[fg], theme[bg], picture);
      expect(ratio, `${fg} on ${bg}: ${ratio.toFixed(2)}:1`).toBeGreaterThanOrEqual(4.5);
    }
  });

  it('keeps the stage dark and its accent the dark theme accent, in both themes', () => {
    expect(theme.stage).toBe(tokens.web.dark.stage);
    expect(theme['media-accent']).toBe(tokens.web.dark.accent);
    expect(theme['on-media']).toBe('#ffffff');
  });

  it('keeps the accent legible on a selected row of a panel (the soft wash over surface)', () => {
    for (const [fg, bg] of [
      ['accent', 'accent-soft'],
      ['agent', 'agent-soft'],
    ]) {
      const ratio = contrast(theme[fg], theme[bg], theme.surface);
      expect(ratio, `${fg} on ${bg}: ${ratio.toFixed(2)}:1`).toBeGreaterThanOrEqual(4.5);
    }
  });
});

it('tells a failing pair from a passing one', () => {
  expect(contrast('#ffffff', '#8fabff')).toBeLessThan(4.5); // the old request badge: about 2.2:1 (B5)
  expect(contrast('#ffffff', '#0071e3')).toBeGreaterThan(4.6); // 4.7:1, as the review says
  expect(contrast('#ffffff', '#0071e3')).toBeLessThan(4.8);
});
