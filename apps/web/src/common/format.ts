// Numbers and times in the studio's words, as the classic dom.js wrote them.

// Credits (Task 8: 1 credit = ₹1). The API, the live messages and saved conversations carry stored UNITS (1 unit = ₹0.10,
// 10 units = 1 credit), as a payment system keeps paise and shows rupees. Only these functions turn units into what
// people see (shownCredits, creditsText) or, in creditTyping.ts, what they type into units (unitsFromTyped,
// creditsInput: kept apart, out of the first load, for the forms); nothing else
// multiplies or divides credits by 10. Compare and add in units, never shown numbers. backend/scene/units.py is the same
// in Python and gives the same text for the same units (credit-cases.json holds the cases both test suites check).

/** A price in rupees, as plans show it: "₹1,999", "₹499.5" (Task 29 Fix 7: the Plan and credits page and the
 *  console's Add credits). */
export const rupees = (value: number) => '₹' + Number(value || 0).toLocaleString('en-IN', { maximumFractionDigits: 2 });

/** Stored units in one credit. */
export const UNITS_PER_CREDIT = 10;

/** Stored units as the number people see: "1,398", "302.9", "0.5", "0". At most `decimals` decimals (one; rates in the
 *  console two), none when whole. Anything above zero never shows as 0 ("<0.1"). Rounded as Python's units.shown, in
 *  whole tenths (or hundredths) first, and always written en-US: the same text as Python. */
export function shownCredits(units: number | null | undefined, decimals: 1 | 2 = 1): string {
  const value = Number(units ?? 0);
  if (!value || !Number.isFinite(value)) return '0';
  const steps = Math.floor(Math.abs(value) * 10 ** (decimals - 1) + 0.5); // tenths (or hundredths) of a credit
  return (
    (value < 0 ? '-' : '') +
    (steps
      ? new Intl.NumberFormat('en-US', { maximumFractionDigits: decimals }).format(steps / 10 ** decimals)
      : `<${decimals === 1 ? '0.1' : '0.01'}`)
  );
}

/** Stored units in words: "1 credit", "0.5 credits", "1,398 credits". */
export function creditsText(units: number | null | undefined, decimals: 1 | 2 = 1) {
  const number = shownCredits(units, decimals);
  return `${number} ${number === '1' || number === '-1' ? 'credit' : 'credits'}`;
}

/** "credit" or "credits", for stored units shown on their own (beside shownCredits). */
export const creditWord = (units: number | null | undefined) =>
  ['1', '-1'].includes(shownCredits(units)) ? 'credit' : 'credits';

/** A balance of 10,000 credits or more said short, for a phone's bar ("12K", "1.2M"); '' when shownCredits is short
 *  enough already (Task 29). */
export function shortCredits(units: number | null | undefined) {
  const credits = Number(units ?? 0) / UNITS_PER_CREDIT;
  if (!Number.isFinite(credits) || Math.abs(credits) < 10_000) return '';
  return new Intl.NumberFormat('en-US', { notation: 'compact', maximumFractionDigits: 1 }).format(credits);
}

/** What a running job is doing, in words of a film set, from how far it is. */
export const phaseOf = (share: number) =>
  share < 0.02
    ? 'Setting up the shot'
    : share < 0.35
      ? 'Blocking the scene'
      : share < 0.7
        ? 'Rolling camera'
        : share < 0.95
          ? 'Developing frames'
          : 'Final touches';

export function duration(seconds: number | null | undefined) {
  if (seconds == null) return '';
  if (seconds < 90) return `${Math.round(seconds)} s`;
  if (seconds < 5400) return `${Math.round(seconds / 60)} min`;
  return `${Math.floor(seconds / 3600)} h ${Math.round((seconds % 3600) / 60)} min`;
}

/** The first letters of a name's first two words, for a project that has no picture yet. */
export const initials = (name: string) =>
  name
    .trim()
    .split(/\s+/)
    .slice(0, 2)
    .map((word) => [...word][0])
    .join('')
    .toUpperCase();

/** How long ago, in a few characters: "just now", "8h ago", "3d ago"; a date once it is over a month. */
export function ago(timestamp: number) {
  const seconds = Date.now() / 1000 - timestamp;
  if (seconds < 60) return 'just now';
  if (seconds < 3600) return Math.floor(seconds / 60) + 'm ago';
  if (seconds < 86400) return Math.floor(seconds / 3600) + 'h ago';
  if (seconds < 30 * 86400) return Math.floor(seconds / 86400) + 'd ago';
  return new Date(timestamp * 1000).toLocaleDateString([], { dateStyle: 'medium' });
}

export function when(timestamp: number) {
  return new Date(timestamp * 1000).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' });
}

/** The name on the browser tab: what is open (a project, a page), then the app. */
export function tabTitle(name?: string) {
  document.title = name ? `${name} · Scene.ai` : 'Scene.ai';
}
