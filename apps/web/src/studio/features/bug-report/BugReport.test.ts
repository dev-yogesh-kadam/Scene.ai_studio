import { describe, expect, it } from 'vitest';
import { MAX_TOTAL, TOO_LARGE, checkFiles, kindOf, percentile, size } from './BugReport';

const file = (name: string, bytes = 10) => new File([new Uint8Array(bytes)], name);

describe('report a bug: the files checked in the page, as the server will', () => {
  it('takes images and videos, not sounds or anything else', () => {
    expect(kindOf('shot.PNG')).toBe('image');
    expect(kindOf('IMG_1.heic')).toBe('image');
    expect(kindOf('clip.mov')).toBe('video');
    expect(kindOf('voice.mp3')).toBeNull();
    expect(kindOf('notes')).toBeNull();
    const found = checkFiles([], [file('a.png'), file('b.wav'), file('c.mp4')]);
    expect(found.take.map((f) => f.name)).toEqual(['a.png']);
    expect(found.problem).toBe('b.wav is not an image or a video.');
  });

  it('five files at most, 90 MB in total', () => {
    const had = [file('1.png'), file('2.png'), file('3.png'), file('4.png')];
    const five = checkFiles(had, [file('5.png'), file('6.png')]);
    expect(five.take).toHaveLength(1);
    expect(five.problem).toBe('Attach 5 files at most.');
    const big = { name: 'long.mp4', size: MAX_TOTAL } as File;
    const large = checkFiles([file('a.png')], [big]);
    expect(large.take).toEqual([]);
    expect(large.problem).toBe(TOO_LARGE);
    expect(TOO_LARGE).toBe('Files can be 90 MB in total. Trim the video or send a screenshot.');
  });

  it('ping times as P50, P90 and P99 (nearest rank)', () => {
    const times = Array.from({ length: 20 }, (_, i) => (i + 1) * 10);
    expect([percentile(times, 0.5), percentile(times, 0.9), percentile(times, 0.99)]).toEqual([100, 180, 200]);
    expect(percentile([42], 0.99)).toBe(42);
  });

  it('sizes in words', () => {
    expect(size(512)).toBe('1 KB');
    expect(size(3 * 1024 * 1024)).toBe('3.0 MB');
  });
});
