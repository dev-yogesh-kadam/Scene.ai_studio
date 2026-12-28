import { describe, expect, it } from 'vitest';
import { MB, PLACES, kindWords, moved, problemOf, sizeWords } from './siteMediaData';

describe('the places of the site media', () => {
  it('are the contract’s nine, in the pages’ order, each with the words its page shows', () => {
    expect(PLACES.map((p) => p.id)).toEqual([
      'landing-hero',
      'landing-plan',
      'landing-takes',
      'landing-same-face',
      'landing-wall',
      'signin',
      'home-hero',
      'welcome',
      'first-steps',
    ]);
    const fields = Object.fromEntries(PLACES.map((p) => [p.id, p.fields.map((f) => f.field)]));
    expect(fields).toEqual({
      'landing-hero': ['title', 'sentence', 'label', 'note'],
      'landing-plan': ['title', 'label'],
      'landing-takes': ['title', 'note'],
      'landing-same-face': ['title'],
      'landing-wall': ['title', 'sentence'],
      signin: [],
      'home-hero': ['title', 'sentence', 'note'],
      welcome: [],
      'first-steps': ['title', 'note', 'sentence'],
    });
    for (const place of PLACES) {
      expect(place.title).toMatch(/^(Landing|Home|Sign-in and sign-up) · /);
      expect(place.empty).toMatch(/^Empty: .*built-in/); // says what the page shows meanwhile
    }
  });
});

describe('a file chosen for upload', () => {
  it('is refused before it is sent when its type or size is wrong, with why', () => {
    expect(problemOf({ name: 'clip.MP4', size: 10 })).toBe('');
    expect(problemOf({ name: 'scene.mov', size: 300 * MB })).toBe('');
    expect(problemOf({ name: 'photo.jpeg', size: 30 * MB })).toBe('');
    expect(problemOf({ name: 'anim.gif', size: 10 })).toBe(
      "anim.gif can't be used: upload an mp4, mov, webm, jpg, png or webp file.",
    );
    expect(problemOf({ name: 'noname', size: 10 })).toMatch(/can't be used/);
    expect(problemOf({ name: 'big.webm', size: 300 * MB + 1 })).toBe(
      'big.webm is larger than 300 MB, the most a video may be.',
    );
    expect(problemOf({ name: 'big.png', size: 30 * MB + 1 })).toBe(
      'big.png is larger than 30 MB, the most a picture may be.',
    );
    expect(problemOf({ name: 'empty.png', size: 0 })).toBe('empty.png is empty.');
  });
});

describe('an item’s card', () => {
  const video = {
    key: 'k000000001',
    kind: 'video' as const,
    src: '',
    poster: '',
    width: 1920,
    height: 1080,
    duration: 6.24,
  };
  it('says its kind, length and size', () => {
    expect(kindWords(video)).toBe('Video · 6.2 s');
    expect(kindWords({ ...video, duration: 12 })).toBe('Video · 12 s');
    expect(kindWords({ ...video, kind: 'image', duration: undefined })).toBe('Picture');
    expect(sizeWords(video)).toBe('1920 × 1080');
    expect(sizeWords({ ...video, width: 0 })).toBe('');
  });
  it('moves earlier and later within its place', () => {
    expect(moved(['a', 'b', 'c'], 0, 1)).toEqual(['b', 'a', 'c']);
    expect(moved(['a', 'b', 'c'], 2, -1)).toEqual(['a', 'c', 'b']);
    expect(moved(['a', 'b', 'c'], 0, -1)).toEqual(['a', 'b', 'c']);
  });
});
