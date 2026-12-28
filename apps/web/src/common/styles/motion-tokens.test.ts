// Every stylesheet moves on the four motion tokens (Task 27, G1): a transition's or an animation's duration is
// var(--quick-ms), var(--snappy-ms) or var(--smooth-ms) (or var(--quick-out-ms) for something leaving), and its easing
// the token of the same name. Each part of a transition names its easing (none left to the browser's default). A new
// 0.2s, ease or cubic-bezier() fails here, with the file, line and value.
//
//   --quick 150 ms: hover, press, colour · --snappy (a spring): switches, segmented thumbs, menus opening
//   --smooth (a softer spring): panels, sheets, page content entering · --quick-out 140 ms: what opened, leaving
//   gestures (drags, flings, the canvas pan) move by common/motion/spring.ts, not by CSS
import { describe, expect, it } from 'vitest';

// every stylesheet of the app (src/), as text: Vite reads them for the test, the build never sees this
const RAW = import.meta.glob<string>('/src/**/*.css', { query: '?raw', import: 'default', eager: true });
const SHEETS = Object.entries(RAW).map(([path, text]) => ({ path: path.replace(/^\/src\//, ''), text }));

const TOKENS = ['quick', 'quick-out', 'snappy', 'smooth'];
const DURATION = new RegExp(`^var\\(--(${TOKENS.join('|')})-ms\\)$`);
const EASING = new RegExp(`^var\\(--(${TOKENS.join('|')})\\)$`);

// Folders that keep motion of their own, and why.
const FOLDERS = [
  'common/landing/', // the landing page and the sign-in pages: their own cinematic timing (Task 24's lane)
  'studio/pages/landing/', // the same landing page
];

// Declarations that keep times of their own, each with its reason: loops that are content (they run as long as what
// they show lasts, and calm motion stops every one of them), and one signal. A file and the start of the value.
const LOOPS: { file: string; starts: string; why: string }[] = [
  {
    file: 'common/components/Film/Film.module.css',
    starts: 'run-sheen ',
    why: 'the sheen drifting over a frame being made',
  },
  { file: 'common/components/Film/Film.module.css', starts: 'flight-bob ', why: 'the paper plane bobbing as it flies' },
  { file: 'common/components/Film/Film.module.css', starts: 'clapper-snap ', why: 'the clapperboard snapping' },
  { file: 'common/components/Film/Film.module.css', starts: 'reel-next ', why: 'the frame of the reel being made' },
  { file: 'common/components/Shared.module.css', starts: 'live-pulse ', why: 'the live dot breathing' },
  { file: 'common/components/Shared3.module.css', starts: 'slide ', why: 'the sliding bar of work under way' },
  { file: 'common/components/Shared3.module.css', starts: 'cell-step ', why: 'the queue mark stepping' },
  { file: 'console/sections/shared/Console.module.css', starts: 'cell-step ', why: 'the running pill stepping' },
  { file: 'common/components/States.module.css', starts: 'spin ', why: 'the spinner' },
  { file: 'common/components/States.module.css', starts: 'bone-breathe ', why: 'a skeleton breathing while it loads' },
  { file: 'studio/features/agent/Message.module.css', starts: 'think ', why: "the agent's thinking dots" },
  { file: 'studio/features/agent/Message.module.css', starts: '0.15s', why: 'the second thinking dot, a beat later' },
  { file: 'studio/features/agent/Message.module.css', starts: '0.3s', why: 'the third thinking dot, a beat later' },
  { file: 'studio/features/agent/Message.module.css', starts: 'shimmer ', why: "the agent's shimmering word" },
  { file: 'studio/features/agent/ResultGrid.module.css', starts: 'shimmer ', why: 'a result tile being made' },
  { file: 'studio/features/agent/Results.module.css', starts: 'live-pulse ', why: 'the dot of a running step' },
  { file: 'studio/features/agent/Results.module.css', starts: 'glow-drift ', why: 'the glow over a running result' },
  { file: 'studio/features/agent/Results.module.css', starts: 'phase-breathe ', why: 'the words of a running result' },
  { file: 'studio/pages/canvas/Frame.module.css', starts: 'grain ', why: 'the grain of a frame being developed' },
  {
    file: 'studio/pages/canvas/Frame.module.css',
    starts: 'spotlight ',
    why: 'the ring that stays 1.8 s round what the conversation points at: a signal, not a change of place',
  },
  { file: 'studio/pages/home/Screening.module.css', starts: 'home-hero-drift ', why: "Home's still drifting in" },
  { file: 'studio/pages/home/Welcome.module.css', starts: 'home-wall-down ', why: 'the wall of takes drifting' },
  { file: 'studio/pages/home/Welcome.module.css', starts: '84s', why: 'its other columns, at their own pace' },
];

const PROPERTIES = new Set([
  'transition',
  'transition-duration',
  'transition-timing-function',
  'transition-delay',
  'animation',
  'animation-duration',
  'animation-timing-function',
  'animation-delay',
]);

/** The words of a value at its top level, per comma-separated part: 'a 1s var(--x, 2), b' -> [['a','1s','var(--x, 2)'],['b']]. */
function parts(value: string): string[][] {
  const out: string[][] = [[]];
  let word = '';
  let depth = 0;
  const end = () => {
    if (word) out[out.length - 1].push(word);
    word = '';
  };
  for (const ch of value) {
    if (ch === '(') depth++;
    if (ch === ')') depth--;
    if (depth === 0 && ch === ',') {
      end();
      out.push([]);
    } else if (depth === 0 && /\s/.test(ch)) end();
    else word += ch;
  }
  end();
  return out.filter((p) => p.length);
}

const isTime = (w: string) => /^-?[\d.]+m?s$/.test(w);
const isZero = (w: string) => /^-?0+(\.0+)?m?s$/.test(w);
const isEasing = (w: string) =>
  /^(ease|ease-in|ease-out|ease-in-out|linear|step-start|step-end)$/.test(w) ||
  /^(cubic-bezier|steps|linear)\(/.test(w);

/** What is wrong with a declaration, or '' when it keeps to the tokens. */
function fault(property: string, value: string): string {
  const v = value.replace(/!important/, '').trim();
  if (/^(none|initial|inherit|unset|revert)$/.test(v)) return '';
  const shorthand = property === 'transition' || property === 'animation';
  for (const words of parts(v)) {
    if (words.length === 1 && /^(none|initial|inherit|unset|revert)$/.test(words[0])) continue;
    let durations = 0;
    let easings = 0;
    for (const w of words) {
      if (DURATION.test(w)) durations++;
      else if (EASING.test(w)) easings++;
      else if (isTime(w)) {
        if (!isZero(w)) return `a time of its own (${w})`;
      } else if (isEasing(w)) return `an easing of its own (${w})`;
      else if (/^var\(/.test(w)) return `not a motion token (${w})`;
    }
    if (shorthand && durations && !easings) return 'a duration with no easing';
    if (shorthand && easings && !durations) return 'an easing with no duration';
  }
  return '';
}

/** Every transition or animation declaration of a stylesheet that is off the tokens, as "line: property: value". */
function offTokens(css: string): { at: string; value: string }[] {
  const text = css.replace(/\/\*[\s\S]*?\*\//g, (c) => c.replace(/[^\n]/g, ' ')); // comments out, lines kept
  const found: { at: string; value: string }[] = [];
  const declaration = /(^|[;{\s])((?:transition|animation)(?:-[a-z]+)*)\s*:\s*([^;{}]+)/g;
  for (let m = declaration.exec(text); m; m = declaration.exec(text)) {
    const [, before, property, raw] = m;
    if (!PROPERTIES.has(property)) continue;
    const value = raw.trim().replace(/\s+/g, ' ');
    const why = fault(property, value);
    if (why) {
      const line = text.slice(0, m.index + before.length).split('\n').length;
      found.push({ at: `${line}: ${property}: ${value} (${why})`, value });
    }
  }
  return found;
}

describe('the motion tokens', () => {
  it('reads durations and easings the way a browser does', () => {
    const ok = (css: string) => expect(offTokens(css).map((f) => f.at)).toEqual([]);
    ok('a { transition: background var(--quick-ms) var(--quick), scale var(--quick-ms) var(--quick) }');
    ok(
      'a { transition:\n  opacity var(--quick-out-ms) var(--quick-out),\n  display var(--snappy-ms) var(--snappy) allow-discrete; }',
    );
    ok(
      'a { animation: page-in var(--smooth-ms) var(--smooth) backwards; transition: none; animation: none !important }',
    );
    ok(
      'a { animation-name: x; transition-property: opacity; transition-behavior: allow-discrete; animation-delay: 0s }',
    );
    expect(offTokens('a {\n  transition: opacity 0.2s var(--ease);\n}').map((f) => f.at)).toEqual([
      '2: transition: opacity 0.2s var(--ease) (a time of its own (0.2s))',
    ]);
    expect(offTokens('a { transition: color var(--quick-ms) }')[0].at).toMatch(/a duration with no easing/);
    expect(offTokens('a { transition: color var(--quick-ms) ease-out }')[0].at).toMatch(/an easing of its own/);
    expect(offTokens('a { animation: spin 1s linear infinite }')[0].at).toMatch(/a time of its own \(1s\)/);
    expect(offTokens('a { transition: color var(--quick-ms) var(--ease) }')[0].at).toMatch(/not a motion token/);
    expect(offTokens('a { transition-duration: 150ms }')[0].at).toMatch(/a time of its own/);
    expect(offTokens('a { transition: width var(--snappy-ms) cubic-bezier(0, 0, 1, 1) }')[0].at).toMatch(/easing/);
    expect(offTokens('/* transition: opacity 2s */ a { color: red }')).toEqual([]);
  });

  it('every stylesheet outside the landing page keeps to them (the loops that are content are named, with why)', () => {
    expect(SHEETS.length).toBeGreaterThan(50);
    const used = new Set<(typeof LOOPS)[number]>();
    const off = SHEETS.filter(({ path }) => !FOLDERS.some((folder) => path.startsWith(folder))).flatMap(
      ({ path, text }) =>
        offTokens(text)
          .filter(({ value }) => {
            const loop = LOOPS.find((l) => l.file === path && value.startsWith(l.starts));
            if (loop) used.add(loop);
            return !loop;
          })
          .map(({ at }) => `${path}:${at}`),
    );
    expect(
      off,
      'durations and easings off the motion tokens: use --quick, --snappy, --smooth (or --quick-out)',
    ).toEqual([]);
    // a loop named here that no stylesheet has any more: take it off the list
    expect(LOOPS.filter((l) => !used.has(l)).map((l) => `${l.file}: ${l.starts}`)).toEqual([]);
  });

  it('every loop that is content stops with calm motion', () => {
    // each stylesheet with an endless animation outside the landing also says what calm motion does to it
    const endless = SHEETS.filter(
      ({ path, text }) => !FOLDERS.some((folder) => path.startsWith(folder)) && /\binfinite\b/.test(text),
    );
    expect(endless.length).toBeGreaterThan(5);
    const silent = endless
      .filter(({ text }) => !/:root\[data-motion='calm'\][^{]*\{[^}]*(animation:\s*none|display:\s*none)/.test(text))
      .map(({ path }) => path);
    expect(silent, 'an endless animation with no calm rule beside it').toEqual([]);
  });
});
