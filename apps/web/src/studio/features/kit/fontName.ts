// A family name from a font's file name: "MyFont_Bold.woff2" → "MyFont", "kesar-display-regular.woff2" → "kesar display".
const STYLE_WORDS = /^(thin|hairline|extralight|ultralight|light|regular|normal|book|medium|semibold|demibold|bold|extrabold|ultrabold|black|heavy|italic|oblique|variable|vf|wght)$/i;
export const fontName = (file: string) =>
  file
    .replace(/\.[^.]+$/, '')
    .split(/[\s_-]+/)
    .filter((word) => word && !STYLE_WORDS.test(word))
    .join(' ')
    .replace(/[^A-Za-z0-9 ]+/g, '')
    .trim()
    .slice(0, 60);
