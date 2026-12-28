import { describe, expect, it } from 'vitest';
import { fontName } from './fontName';

describe('fontName', () => {
  it('takes the family from a font file name, without its style words', () => {
    expect(fontName('MyFont_Bold.woff2')).toBe('MyFont');
    expect(fontName('kesar-display-regular.woff2')).toBe('kesar display');
    expect(fontName('Mithai Display Italic.otf')).toBe('Mithai Display');
    expect(fontName('<x>Brand.ttf')).toBe('xBrand');
  });
});
