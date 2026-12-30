import { describe, expect, it } from 'vitest';
import { CHOICES, limitProblem, limitValue } from './Guardrails';

describe('a guardrail limit as typed', () => {
  it('is a whole number in its range; 0 is "no limit" only where the range starts at 0', () => {
    expect(limitProblem('0', [0, 10_000_000])).toBeNull();
    expect(limitProblem('500', [0, 10_000_000])).toBeNull();
    expect(limitProblem('3', [1, 50])).toBeNull();
    expect(limitProblem('0', [1, 50])).toBe('1 to 50');
    expect(limitProblem('51', [1, 50])).toBe('1 to 50');
    expect(limitProblem('2.5', [1, 50])).toBe('a whole number');
    expect(limitProblem('', [1, 50])).toBe('a number');
    expect(limitProblem('lots', [1, 50])).toBe('a number');
  });
});

describe('a guardrail limit in credits (Task 8: typed in credits, kept in stored units)', () => {
  it('is typed in credits with one decimal; its range is in units and said in credits', () => {
    expect(limitValue('60', true)).toBe(600);
    expect(limitValue('2.5', true)).toBe(25);
    expect(limitProblem('60', [0, 10_000_000], true)).toBeNull();
    expect(limitProblem('2.5', [0, 10_000_000], true)).toBeNull();
    expect(limitProblem('2.55', [0, 10_000_000], true)).toBe('a number with at most one decimal');
    expect(limitProblem('', [0, 10_000_000], true)).toBe('a number');
    expect(limitProblem('2000000', [0, 10_000_000], true)).toBe('0 to 1,000,000');
  });

  it('saved unchanged, stores the same units', () => {
    expect(limitValue('60', true, 600)).toBe(600);
    expect(limitProblem('60', [0, 10_000_000], true, 600)).toBeNull();
  });
});

describe('the choices of the Checks part (Task 50)', () => {
  it('names the check of shots against their references, on or off in plain words, with what it checks', () => {
    const choice = CHOICES.shot_reference_check;
    expect(choice.label).toBe('Check shots against their references');
    expect(Object.keys(choice.words)).toEqual(['on', 'off']);
    expect(choice.hint).toMatch(/characters, outfits, products or locations/);
    expect(choice.hint).toMatch(/continue another shot/);
    expect(choice.hint).toMatch(/studio pays/);
    expect(choice.hint).not.toMatch(/%/);
  });
});
