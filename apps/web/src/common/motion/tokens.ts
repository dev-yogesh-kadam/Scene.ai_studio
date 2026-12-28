// The motion tokens (Task 27, G1) for an animation started from code (Element.animate): the same duration and easing
// the stylesheets use, read from tokens.css, so code and CSS never drift apart. With calm motion the springs read as
// --quick (base.css). Drags and flings keep spring.ts.

export type MotionToken = 'quick' | 'quick-out' | 'snappy' | 'smooth';

// what tokens.json says, for where no stylesheet is loaded (the unit tests' DOM)
const KEPT: Record<MotionToken, { duration: number; easing: string }> = {
  quick: { duration: 150, easing: 'cubic-bezier(0.2, 0.8, 0.2, 1)' },
  'quick-out': { duration: 140, easing: 'cubic-bezier(0.4, 0, 1, 1)' },
  snappy: { duration: 450, easing: 'cubic-bezier(0.2, 0.8, 0.2, 1)' },
  smooth: { duration: 675, easing: 'cubic-bezier(0.2, 0.8, 0.2, 1)' },
};

/** A time as CSS writes it, in ms: '150ms', or '.45s' (the build writes the shortest). NaN when it is not one. */
export function cssMs(time: string): number {
  const m = /^\s*(-?[\d.]+)(ms|s)\s*$/.exec(time);
  // rounded: 0.14 s is 140 ms, not 140.00000000000003
  return m ? Math.round(Number(m[1]) * (m[2] === 's' ? 1000 : 1) * 1000) / 1000 : NaN;
}

/** { duration, easing } of a motion token, as Element.animate() takes them. */
export function motion(token: MotionToken): { duration: number; easing: string } {
  try {
    const style = getComputedStyle(document.documentElement);
    const ms = cssMs(style.getPropertyValue(`--${token}-ms`));
    const easing = style.getPropertyValue(`--${token}`).trim();
    if (Number.isFinite(ms) && easing) return { duration: ms, easing };
  } catch {
    // no styles to read
  }
  return KEPT[token];
}
