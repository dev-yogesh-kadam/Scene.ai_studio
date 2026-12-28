// The motion tokens read from code (Task 27): a CSS time in ms whichever way it is written, and the values kept for
// where no stylesheet is loaded.
import { describe, expect, it } from 'vitest';
import { cssMs, motion } from './tokens';

describe('the motion tokens from code', () => {
  it('reads a CSS time in ms', () => {
    expect(cssMs('150ms')).toBe(150);
    expect(cssMs(' .45s')).toBe(450);
    expect(cssMs('0.14s')).toBe(140);
    expect(cssMs('0.675s')).toBe(675);
    expect(cssMs('')).toBeNaN();
    expect(cssMs('var(--quick-ms)')).toBeNaN();
  });

  it('falls back to what tokens.json says when no stylesheet is loaded', () => {
    expect(motion('quick-out')).toEqual({ duration: 140, easing: 'cubic-bezier(0.4, 0, 1, 1)' });
    expect(motion('smooth').duration).toBe(675);
  });

  it('reads the stylesheet when there is one', () => {
    document.documentElement.style.setProperty('--quick-out-ms', '.14s');
    document.documentElement.style.setProperty('--quick-out', 'ease-in');
    try {
      expect(motion('quick-out')).toEqual({ duration: 140, easing: 'ease-in' });
    } finally {
      document.documentElement.style.removeProperty('--quick-out-ms');
      document.documentElement.style.removeProperty('--quick-out');
    }
  });
});
