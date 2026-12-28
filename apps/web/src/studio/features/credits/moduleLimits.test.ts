// A credit limit for each module (Task 14), as a price shown before generating says it: the module's or project's
// limit stops a price in the server's words, a stop names the module for "Ask for more", the remaining amount is
// shown under 20% of the limit, and a 429 of a module's limit is a stop the page can ask about. Task 8: the amounts
// are stored units and the words say credits (10 units = 1 credit).

import { describe, expect, it } from 'vitest';
import { asLimitStop, priceProblem, priceWords, quoteStop, type Priced } from './credits';
import { barWords } from './limits';

const quote = (extra: Partial<Priced> = {}): Priced => ({
  credits: 500,
  balance: 10000,
  payer: 'North Films',
  payer_ref: 'ORGnorth',
  left_today: null,
  left_month: null,
  ...extra,
});
const ep = { id: 7, ref: 'MODep', name: 'Episode 202', limit: 1000, used: 700, left: 300 };

describe('module credit limits before generating', () => {
  it("says which limit stops it, in the server's words", () => {
    expect(priceProblem(quote({ module_limit: ep }))).toBe('Episode 202 has 30 credits left. This needs 50.');
    expect(priceProblem(quote({ module_limit: { ...ep, used: 1000, left: 0 } }))).toBe(
      'Episode 202 has reached its credit limit.',
    );
    expect(priceProblem(quote({ project_limit: { ...ep, name: 'Film', left: 0 } }))).toBe(
      'This project has reached its credit limit.',
    );
    expect(priceProblem(quote({ module_limit: { ...ep, left: 500 } }))).toBe(''); // its exact edge fits
  });

  it('a stop names the module, for Ask for more', () => {
    expect(quoteStop(quote({ module_limit: ep }))).toEqual({
      period: 'module',
      org: 'ORGnorth',
      need: 500,
      left: 300,
      project_id: 7,
      name: 'Episode 202',
    });
    expect(asLimitStop({ period: 'module', org: 'ORGnorth', need: 5, left: 0, project_id: 7 })).not.toBeNull();
    expect(asLimitStop({ period: 'module', org: 'ORGnorth', need: 5, left: 0 })).toBeNull(); // no module named
  });

  it('shows what is left only under 20% of the limit', () => {
    expect(priceWords(quote({ credits: 10, module_limit: ep }))).toBe('1 credit from North Films');
    expect(priceWords(quote({ credits: 10, module_limit: { ...ep, used: 850, left: 150 } }))).toBe(
      '1 credit from North Films · Episode 202 has 15 left',
    );
  });

  it('a bar says it in words as well as colour', () => {
    expect(barWords({ limit: null, used: 5, left: null, state: 'none' })).toEqual({ text: 'No limit', state: '' });
    expect(barWords({ limit: 18600, used: 18168, left: 432, state: 'almost' }).state).toBe('Almost used');
    expect(barWords({ limit: 100, used: 100, left: 0, state: 'reached' })).toEqual({
      text: '10 of 10',
      state: 'Limit reached',
    });
  });
});
