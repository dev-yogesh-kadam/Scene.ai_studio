// Credits a person types (Task 8: 1 credit = ₹1): the one typing function and what a form field starts from. Apart from
// format.ts (the display function) only so the forms, loaded when opened, carry it and the first load does not.
import { UNITS_PER_CREDIT } from './format';

/** Stored units as the exact credits for a form field to start with (no rounding, no commas), so a form saved unchanged
 *  stores the same number: 13980 → "1398", 3029 → "302.9", 2.5 → "0.25". Empty for no value. */
export function creditsInput(units: number | null | undefined): string {
  if (units == null || units === ('' as unknown) || !Number.isFinite(Number(units))) return '';
  const value = Number(units);
  const raw = Math.abs(value).toString();
  if (raw.includes('e')) return String(value / UNITS_PER_CREDIT);
  const [whole, part = ''] = raw.split('.');
  const shifted = (whole.slice(0, -1) || '0').replace(/^0+(?=\d)/, '');
  const decimals = (whole.slice(-1) + part).replace(/0+$/, '');
  return (value < 0 ? '-' : '') + shifted + (decimals ? '.' + decimals : '');
}

/** An amount (rupees, say) for one credit, from the amount for `units` stored units: a package's price per credit. */
export const perCredit = (amount: number, units: number) => (amount * UNITS_PER_CREDIT) / units;

export type Typed = { units: number | null; error?: undefined } | { units?: undefined; error: string };

/** What a person typed, in credits, as stored units: "50" → 500, "2.5" → 25, "0.25" (a rate) → 2.5; empty → null.
 *  One decimal is accepted (two for rates); more is refused with a clear message. `was` is the stored value the field
 *  started from: typed back unchanged, it is returned exactly as it was. */
export function unitsFromTyped(
  text: string | number | null | undefined,
  { decimals = 1, was }: { decimals?: 1 | 2; was?: number | null } = {},
): Typed {
  const typed = String(text ?? '')
    .trim()
    .replace(/[,\s]/g, '');
  if (!typed) return { units: null };
  if (was != null && typed === creditsInput(was)) return { units: Number(was) };
  const found = /^(-?)(\d*)(?:\.(\d*))?$/.exec(typed);
  if (!found || !(found[2] + (found[3] ?? ''))) return { error: 'Type a number of credits, like 50 or 2.5.' };
  const part = found[3] ?? '';
  if (part.length > decimals)
    return {
      error:
        decimals === 1 ? 'Use at most one decimal, like 2.5 credits.' : 'Use at most two decimals, like 0.25 credits.',
    };
  const steps = Number((found[2] || '0') + part.padEnd(decimals, '0'));
  const units = steps / 10 ** (decimals - 1);
  return { units: found[1] && units ? -units : units };
}
