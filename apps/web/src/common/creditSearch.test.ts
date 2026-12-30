// Task 8 (1 credit = ₹1): a search over the web app's own code. A credit number put in words must go through the one
// display function (shownCredits / creditsText in common/format.ts), and a typed amount through the one typing function
// (unitsFromTyped). This fails on a new place that shows stored units as they are: "${job.cost} cr", "{n(balance)}"
// beside a coin, `x.credits + ' cr'`, `number(o.credits)`. backend/tests/test_units.py searches the Python side.
import { describe, expect, it } from 'vitest';

const SHOWN = /shownCredits\(|creditsText\(|creditWord\(/;

// every source file of the app (src/), as text: Vite reads them for the test, the build never sees this
const RAW = import.meta.glob<string>(['../**/*.ts', '../**/*.tsx', '!../**/*.test.ts', '!../**/*.test.tsx'], {
  query: '?raw',
  import: 'default',
  eager: true,
});
const SOURCES = Object.entries(RAW).map(([path, text]) => ({ path: path.replace(/^\.\.\//, ''), text }));

/** Not ours: a provider's own credits (ElevenLabs, OpenRouter), said apart from Studio's. Only those lines are skipped:
 *  the rest of the file (Studio's own daily cap, typed in credits) is searched like any other. */
const NOT_OURS: Record<string, RegExp> = {
  'console/sections/servers/providerWords.ts':
    /plural\(\s*(?:check\.credits|key\.credits\.available)|ElevenLabs credits|\bn\(e\.(?:left|limit)\)|toLocaleString\('en-US'(?:, \{ minimumFractionDigits)?/,
};
/** The patterns of Studio's old sentences, matched in units to be shown in credits (oldCredits.test.ts checks them). */
const OLD_SENTENCES = 'studio/features/agent/oldCredits.ts';

type Found = { file: string; line: number; text: string };

function search(pattern: RegExp, keep: (match: RegExpExecArray, file: string) => boolean): Found[] {
  const found: Found[] = [];
  for (const { path, text } of SOURCES) {
    if (path === 'common/format.ts' || path === 'common/creditTyping.ts') continue;
    const re = new RegExp(pattern.source, pattern.flags.includes('g') ? pattern.flags : pattern.flags + 'g');
    const lines = text.split('\n');
    for (let m = re.exec(text); m; m = re.exec(text)) {
      const line = text.slice(0, m.index).split('\n').length;
      if (NOT_OURS[path]?.test(lines[line - 1])) continue; // the provider's own credits, not Studio's
      if (!keep(m, path)) continue;
      found.push({ file: path, line, text: m[0].slice(0, 120) });
    }
  }
  return found;
}

describe('credit numbers are shown only through the display function', () => {
  it('a number written just before "cr" or "credits" in a template is shown credits', () => {
    // `${x} cr`, `${x} credits`, `${x} credit`: x must be shownCredits(...) (creditsText already says the word)
    const found = search(
      /\$\{((?:[^{}]|\{[^{}]*\})*)\}\s*(?:cr|credits?)\b(?!\s*(?:limit|of|belong))/,
      (m, file) => file !== OLD_SENTENCES && !SHOWN.test(m[1]) && !/^\s*(?:label|name|kind|period)\s*$/.test(m[1]),
    );
    expect(found).toEqual([]);
  });

  it('a number joined to " cr" or " credits" is shown credits', () => {
    const found = search(/^.*\+\s*' (?:cr|credits?)\b.*$/m, (m) => !SHOWN.test(m[0]));
    expect(found).toEqual([]);
  });

  it('a number beside the coin is shown credits', () => {
    const found = search(/\{([^{}]+)\}\s*<CreditMark/, (m) => !SHOWN.test(m[1]) && !/^\s*['"`]/.test(m[1]));
    expect(found).toEqual([]);
  });

  it('a credit amount is never written with a plain number formatter', () => {
    const money =
      '(?:credits?|cost|costs|balance|spent|used(?:_\\w+)?|left(?:_\\w+)?|amount|granted|price|example|held|refunded|charged|day_limit|month_limit|daily_cap|limit|people_held|org_used)';
    const plain = new RegExp(
      `\\b(?:number|n|String|trim)\\(\\s*[\\w.?!\\[\\]'"]*\\b${money}\\b[\\w.?]*\\s*\\)|\\b[\\w.?]*\\b${money}\\b\\??\\.toLocaleString\\(`,
    );
    const found = search(plain, (m) => !/(_seconds|\.length|jobs|generations|members|events|seconds)\b/.test(m[0]));
    expect(found).toEqual([]);
  });

  it('the places from Tasks 5, 6 and 14 (balances, limits, bars, dialogs, stops, requests) use the functions', () => {
    const places = [
      'studio/features/credits/credits.tsx',
      'studio/features/credits/limits.tsx',
      'studio/features/credits/limitDialog.tsx',
      'studio/features/credits/askMore.tsx',
      'studio/pages/organization/CreditsCard.tsx',
      'studio/pages/organization/RequestsCard.tsx',
      'studio/pages/organization/OrgAnalyticsPage.tsx',
      'studio/pages/organization/ManageTeamPage.tsx',
      'studio/pages/analytics/AnalyticsPage.tsx',
      'console/sections/organizations/CreditLog.tsx', // Task 35A: the Credits section's log moved here
      'console/sections/users/UserPage.tsx',
      'console/sections/credits/CreditsDialog.tsx',
      'console/sections/organizations/Organizations.tsx',
      'console/sections/pricing/Pricing.tsx',
    ];
    for (const place of places) {
      const text = SOURCES.find((s) => s.path === place)?.text ?? '';
      expect(text, place).toMatch(SHOWN);
    }
    // where a person types an amount, it goes through the typing function
    for (const place of [
      'studio/features/credits/limitDialog.tsx',
      'studio/features/credits/askMore.tsx',
      'studio/pages/organization/CreditsCard.tsx',
      'studio/pages/organization/RequestsCard.tsx',
      'console/sections/credits/CreditsDialog.tsx',
      'console/sections/pricing/Pricing.tsx',
      'console/sections/pricing/EditDialog.tsx',
      'console/sections/pricing/LlmCard.tsx',
      'console/sections/servers/providerWords.ts',
      'console/sections/system/Guardrails.tsx',
    ]) {
      const text = SOURCES.find((s) => s.path === place)?.text ?? '';
      expect(text, place).toMatch(/unitsFromTyped\(/);
    }
  });

  it('nothing but common/format.ts turns units into credits (no "/ 10" or "* 10" on a credit amount)', () => {
    const found = search(/\b[\w.?]*(?:credits?|cost|balance|total|price|amount)\b\s*[/*]\s*10\b(?!\d)/i, () => true);
    expect(found).toEqual([]);
  });
});

it("searches Studio's own amounts in providerWords.ts, skipping only the provider's own credits", () => {
  const text = SOURCES.find((s) => s.path === 'console/sections/servers/providerWords.ts')!.text;
  const lines = text.split('\n');
  const skipped = lines.filter((l) => NOT_OURS['console/sections/servers/providerWords.ts'].test(l));
  expect(skipped.length).toBeGreaterThanOrEqual(3);
  expect(skipped.some((l) => /cap|unitsFromTyped/i.test(l))).toBe(false);
});

it('reads the whole app', () => {
  expect(SOURCES.length).toBeGreaterThan(250);
  expect(SOURCES.some((s) => s.path === 'studio/features/credits/credits.tsx')).toBe(true);
});
