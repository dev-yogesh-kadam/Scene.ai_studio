import { describe, expect, it } from 'vitest';
import { MEDIA_MAX, MEDIA_MIN_WIDTH, keepShape, knownShape, mediaBox } from './mediaSize';

describe('a video or a picture in the agent chat', () => {
  it('is as wide as its own shape, inside 360 x 320', () => {
    expect(mediaBox(1920, 1080)).toMatchObject({ width: 360, height: 202.5, ratio: '1920 / 1080', known: true });
    expect(mediaBox(1080, 1080)).toMatchObject({ width: 320, height: 320, narrow: false });
    expect(mediaBox(1080, 1350)).toMatchObject({ width: 256, height: 320 });
    expect(mediaBox(1080, 1920)).toMatchObject({ width: 180, height: 320, ratio: '1080 / 1920', narrow: false });
    const wide = mediaBox(2560, 1080);
    expect(wide.width).toBe(360);
    expect(wide.height).toBeCloseTo(151.88, 1);
    expect(mediaBox(21, 9).height).toBeCloseTo(154.29, 1);
  });

  it('never goes past the box, whatever the shape', () => {
    for (const [w, h] of [
      [1920, 1080],
      [1, 1],
      [4, 5],
      [9, 16],
      [21, 9],
      [10, 1],
      [1, 10],
      [3000, 4000],
    ]) {
      const box = mediaBox(w, h);
      expect(box.width).toBeLessThanOrEqual(MEDIA_MAX.width);
      expect(box.height).toBeLessThanOrEqual(MEDIA_MAX.height);
      expect(box.width).toBeGreaterThanOrEqual(MEDIA_MIN_WIDTH);
    }
  });

  it('keeps a card 180 px wide for a shape thinner than 9:16, the file centred in it', () => {
    expect(mediaBox(300, 1000)).toEqual({ width: 180, height: 320, ratio: '180 / 320', known: true, narrow: true });
  });

  it('holds a quiet 16:9 place while the size is unknown', () => {
    for (const [w, h] of [
      [undefined, undefined],
      [0, 0],
      [1920, 0],
      [NaN, 1080],
      [-5, 10],
      [Infinity, 1],
    ] as [number | undefined, number | undefined][]) {
      expect(mediaBox(w, h)).toEqual({ width: 360, height: 202.5, ratio: '16 / 9', known: false, narrow: false });
    }
  });

  it('remembers each file’s shape while the page is open', () => {
    expect(knownShape('/api/library/990001/file')).toBeNull();
    keepShape('/api/library/990001/file', 720, 1280);
    keepShape('/api/library/990002/file', 0, 1280); // no size: nothing kept
    expect(knownShape('/api/library/990001/file')).toEqual({ w: 720, h: 1280 });
    expect(knownShape('/api/library/990002/file')).toBeNull();
  });
});
