// Task 50: the verdict kept with a result, in the words people read (never a number), and which one shows a note.

import { describe, expect, it } from 'vitest';
import { noteShown, parseReview, referenceOf, reviewNotes, reviewWord, type Review } from './reviewWords';

const check = (name: string, level: string, note = '') => ({ check: name, level, note });

describe('reviewWord', () => {
  it('says "Looks right", "Small issue" or "Clear problem", and nothing for no verdict', () => {
    expect(reviewWord({ passed: true, checks: [check('who', 'fine')] })).toBe('Looks right');
    expect(reviewWord({ passed: true, checks: [check('who', 'fine'), check('clean', 'minor')] })).toBe('Small issue');
    expect(reviewWord({ passed: false, checks: [check('product', 'major'), check('clean', 'minor')] })).toBe(
      'Clear problem',
    );
    expect(reviewWord({ passed: false })).toBe('Clear problem'); // failed with no checks kept
    expect(reviewWord({ passed: true, checks: [check('who', 'major')] })).toBe('Clear problem');
    expect(reviewWord(null)).toBe('');
    expect(reviewWord(undefined)).toBe('');
  });

  it('reads an old verdict of five checks, with no compared or answer', () => {
    const old = parseReview(
      JSON.stringify({
        passed: true,
        problem: '',
        checks: ['who', 'what', 'clean', 'coherence', 'continuity'].map((c) =>
          check(c, c === 'clean' ? 'minor' : 'fine'),
        ),
      }),
    );
    expect(reviewWord(old)).toBe('Small issue');
    expect(noteShown(old)).toBe(false);
  });

  it('never says a number', () => {
    for (const r of [{ passed: true }, { passed: true, checks: [check('a', 'minor')] }, { passed: false }])
      expect(reviewWord(r)).not.toMatch(/\d|%/);
  });
});

describe('parseReview', () => {
  it("takes the library's JSON string or a kept object; anything else is no verdict", () => {
    expect(parseReview('{"passed": false, "problem": "x"}')?.problem).toBe('x');
    expect(parseReview({ passed: true })?.passed).toBe(true);
    expect(parseReview('not json')).toBeNull();
    expect(parseReview('null')).toBeNull();
    expect(parseReview({ problem: 'no passed' })).toBeNull();
    expect(parseReview(undefined)).toBeNull();
  });
});

describe('noteShown', () => {
  const clear: Review = { passed: false, problem: 'The cap is silver.', checks: [check('product', 'major')] };
  it('a clear problem nobody answered shows; answered, small issues and passed ones do not', () => {
    expect(noteShown(clear)).toBe(true);
    expect(noteShown({ ...clear, answer: { word: 'keep', at: 1 } })).toBe(false);
    expect(noteShown({ ...clear, answer: { word: 'retake', at: 1 } })).toBe(false);
    expect(noteShown({ passed: true, checks: [check('clean', 'minor')] })).toBe(false);
    expect(noteShown({ passed: true, checks: [check('clean', 'fine')] })).toBe(false);
    expect(noteShown(undefined)).toBe(false);
  });
});

describe('referenceOf', () => {
  const compared = [
    { asset: 3, name: 'Mira', type: 'character' },
    { asset: 5, name: 'Steel bottle', type: 'prop' },
    { asset: 8, name: 'Red coat', type: 'outfit' },
    { item: 40, name: 'A still', type: 'item' },
  ];
  const failing = (name: string): Review => ({ passed: false, checks: [check(name, 'major')], compared, previous: 77 });

  it('is the compared entry that fits the failing check', () => {
    expect(referenceOf(failing('product'))).toEqual({ asset: 5, name: 'Steel bottle', url: '/api/kit/5/file' });
    expect(referenceOf(failing('who'))?.asset).toBe(3);
    expect(referenceOf(failing('continuity'))?.asset).toBe(8);
    expect(referenceOf(failing('clean'))?.asset).toBe(3); // no kind of its own: the first compared
  });

  it('continuity with no outfit is the shot before; a library item shows its poster', () => {
    const r = referenceOf({ ...failing('continuity'), compared: [] });
    expect(r).toEqual({ item: 77, name: 'The shot before', url: '/api/library/77/poster' });
    expect(referenceOf({ passed: false, checks: [check('what', 'major')], compared: [compared[3]] })?.url).toBe(
      '/api/library/40/poster',
    );
  });

  it('is nothing for a verdict compared with nothing (an old one)', () => {
    expect(referenceOf({ passed: false, checks: [check('who', 'major')] })).toBeNull();
  });
});

describe('reviewNotes', () => {
  it('are the notes of the checks that found something', () => {
    expect(
      reviewNotes({
        passed: true,
        checks: [check('who', 'fine', 'Same face'), check('clean', 'minor', 'A soft edge'), check('what', 'minor')],
      }),
    ).toEqual(['A soft edge']);
  });
});
