// Task 8 (1 credit = ₹1): the one display function and the one typing function, with the same cases as Python
// (backend/tests/test_units.py reads credit-cases.json too, so both sides give the same text for the same units).
import { describe, expect, it } from 'vitest';
import cases from './credit-cases.json';
import { creditsText, shortCredits, shownCredits } from './format';
import { creditsInput, unitsFromTyped } from './creditTyping';

describe('credits as people see them', () => {
  it('shows stored units as credits: 1 credit = 10 units', () => {
    expect(shownCredits(0)).toBe('0');
    expect(shownCredits(1)).toBe('0.1');
    expect(shownCredits(5)).toBe('0.5');
    expect(shownCredits(10)).toBe('1');
    expect(shownCredits(13980)).toBe('1,398');
    expect(shownCredits(3029)).toBe('302.9');
    expect(shownCredits(-5)).toBe('-0.5');
    expect(shownCredits(null)).toBe('0');
    expect(shownCredits(undefined)).toBe('0');
    expect(shownCredits(0.4)).toBe('<0.1'); // above zero never shows as 0
  });

  it('says credit or credits', () => {
    expect(creditsText(10)).toBe('1 credit');
    expect(creditsText(5)).toBe('0.5 credits');
    expect(creditsText(13980)).toBe('1,398 credits');
    expect(creditsText(0)).toBe('0 credits');
  });

  it('matches Python for every shared case', () => {
    for (const c of cases.shown) {
      expect(shownCredits(c.units, c.decimals as 1 | 2), JSON.stringify(c)).toBe(c.shown);
      expect(creditsText(c.units, c.decimals as 1 | 2), JSON.stringify(c)).toBe(c.text);
    }
    for (const c of cases.input) expect(creditsInput(c.units), JSON.stringify(c)).toBe(c.input);
  });
});

describe('credits a person types', () => {
  it('turns typed credits into units, one decimal (two for rates)', () => {
    expect(unitsFromTyped('50')).toEqual({ units: 500 });
    expect(unitsFromTyped('2.5')).toEqual({ units: 25 });
    expect(unitsFromTyped('0.25', { decimals: 2 })).toEqual({ units: 2.5 });
    expect(unitsFromTyped('')).toEqual({ units: null });
    expect(unitsFromTyped('-3')).toEqual({ units: -30 });
    expect(unitsFromTyped('2.55').error).toMatch(/one decimal/);
    expect(unitsFromTyped('abc').error).toMatch(/number of credits/);
  });

  it('gives back exactly what was stored when a field is saved unchanged', () => {
    for (const was of [0, 1, 5, 10, 13980, 3029, 2.37, 2.5, 1234567]) {
      expect(unitsFromTyped(creditsInput(was), { was, decimals: 2 }).units).toBe(was);
      expect(unitsFromTyped(creditsInput(was), { was }).units).toBe(was);
    }
  });

  it('matches Python for every shared case', () => {
    for (const c of cases.typed) {
      const found = unitsFromTyped(c.text, { decimals: c.decimals as 1 | 2, was: 'was' in c ? c.was : undefined });
      if ('error' in c) expect(found.error, JSON.stringify(c)).toBe(c.error);
      else expect(found.units, JSON.stringify(c)).toBe(c.units);
    }
  });
});

// Task 29, Fix 5: a large balance in a phone's bar
describe('a balance said short', () => {
  it('says 10,000 credits and more short, and nothing for less', () => {
    expect(shortCredits(99_990)).toBe(''); // 9,999 credits: short enough
    expect(shortCredits(100_000)).toBe('10K');
    expect(shortCredits(12_345_675)).toBe('1.2M'); // 1,234,567.5 credits
    expect(shortCredits(0)).toBe('');
    expect(shortCredits(null)).toBe('');
  });
});
