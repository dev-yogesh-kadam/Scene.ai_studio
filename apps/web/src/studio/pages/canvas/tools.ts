// The canvas's tools, Move (the arrow, V), Pan (the hand, H), Brush (B) and Text (T), and Space held to pan for a
// moment: which key is which, and when a key is left alone (the user is typing, is in a dialog or a menu, holds Ctrl, ⌘ or Alt, the key is
// repeating or a word is being composed, or Space is meant for a control reached with Tab).

export type Tool = 'move' | 'pan' | 'brush' | 'text';

const LETTERS: Record<string, Tool> = { v: 'move', h: 'pan', b: 'brush', t: 'text' };
const CODES: Record<string, Tool> = { KeyV: 'move', KeyH: 'pan', KeyB: 'brush', KeyT: 'text' };

type KeyLike = Pick<KeyboardEvent, 'key' | 'code' | 'ctrlKey' | 'metaKey' | 'altKey' | 'repeat' | 'isComposing'>;

/** What a key does to the tool: 'move' (V), 'pan' (H), 'brush' (B), 'text' (T), 'space' (pan while held), or nothing. Never with Ctrl, ⌘ or Alt
 *  (Ctrl+V pastes), never while a word is composed. A repeat is still 'space', so the page is kept from scrolling while
 *  Space is held, but V and H repeating do nothing. */
export function toolKey(e: KeyLike): Tool | 'space' | null {
  if (e.ctrlKey || e.metaKey || e.altKey || e.isComposing) return null;
  if (e.code === 'Space' || e.key === ' ') return 'space';
  if (e.repeat) return null;
  const key = e.key.toLowerCase();
  if (key in LETTERS) return LETTERS[key];
  if (/^[a-z]$/.test(key)) return null; // another Latin letter, wherever it sits on this keyboard
  // a keyboard of another script (Cyrillic, Greek, Devanagari): the key where V, H, B or T is
  return CODES[e.code] ?? null;
}

/** In a dialog or a menu (the Library, who is here, a popover's menu), or one is open anywhere on the page: the tool
 *  keys are not the canvas's then. The studio's menus stay in the page while closed (hidden): only a shown one counts. */
export const inDialogOrMenu = (target: EventTarget | null) =>
  (target instanceof Element && !!target.closest('dialog, [role="dialog"], [role="alertdialog"], [role="menu"]')) ||
  [...document.querySelectorAll('[role="menu"], [role="dialog"][open], [role="alertdialog"], dialog[open]')].some(
    (open) => open.getClientRects().length > 0,
  );

/** A control Space presses or plays: a button, a player with its controls, a box to tick, a tab. Not a link (Space
 *  does not follow one) and not just anything with a tabindex. */
export const pressable = (target: EventTarget | null) =>
  target instanceof Element &&
  target.matches(
    'button, summary, video[controls], audio[controls], input[type="checkbox"], input[type="radio"], [role="button"], [role="checkbox"], [role="switch"], [role="tab"], [role="menuitem"], [role="option"], [role="radio"]',
  );
