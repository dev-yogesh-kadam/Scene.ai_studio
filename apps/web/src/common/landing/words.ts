// What the landing page and the sign-in pages share: the timecode, the first prompt a visitor typed before having an
// account, and whether the page may move.

/** The frame counter of the camera: hours, minutes, seconds and frames at 24 a second. */
export function frameTimecode(frames: number) {
  const two = (n: number) => String(n).padStart(2, '0');
  return `${two(Math.floor(frames / 86400) % 24)}:${two(Math.floor(frames / 1440) % 60)}:${two(Math.floor(frames / 24) % 60)}:${two(frames % 24)}`;
}

/** The prompt a visitor typed before having an account travels in the address (?prompt=) from the landing page to
 *  the sign-in pages and on to Home, where it fills the prompt box: the first thing they see inside is their own shot,
 *  ready to make. In the address it survives a reload and belongs to that one visit. */
export function withPrompt(path: string, text: string | null) {
  const kept = (text || '').trim().slice(0, 2000);
  return kept ? `${path}?${new URLSearchParams({ prompt: kept })}` : path;
}
export const promptOf = (search: string) => new URLSearchParams(search).get('prompt')?.trim() || '';

/** The Motion setting (theme.js): Less, or Auto on a computer that asks for less motion. */
export const calmNow = () => document.documentElement.dataset.motion === 'calm';

/** The landing stands still: the calm Motion setting, or the computer asking for less motion. Then nothing types or
 *  plays by itself, and a take plays when clicked. */
export const stillNow = () => calmNow() || !!window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
