// Task 36: signed out of Studio after being away, end to end, on a studio of this test's own whose idle_minutes is 1
// (the warning then comes 15 seconds before the end, pings at most every 7.5 seconds). Two tabs share the clock: Stay
// signed in in one closes the warning in both; with nothing done, both go to /signin saying why, the server refuses
// the session too (a second browser that only makes background requests), signing in comes back to the page, and the
// text being typed in a marked box is put back (Task 40A: never a search box).

import { expect, request, test } from '@playwright/test';
import { startStudio } from '../support/studio.mjs';
import { PORT_BASE } from '../../playwright.config';

const ADA = { name: 'Ada', email: 'ada@idle.example', password: 'correct horse idle' };

type Studio = Awaited<ReturnType<typeof startStudio>>;
let studio: Studio;

test.beforeAll(async () => {
  test.setTimeout(150_000);
  studio = await startStudio({ port: PORT_BASE + 185, consolePort: PORT_BASE + 195, config: { idle_minutes: 1 } });
});
test.afterAll(() => studio?.stop());

test('two tabs warn together, Stay signed in keeps both, then both are signed out and signing in comes back', async ({
  browser,
}) => {
  test.setTimeout(200_000);
  const context = await browser.newContext({ baseURL: studio.base });
  const made = await context.request.post('/api/auth/register', { data: ADA });
  expect(made.ok(), await made.text()).toBe(true);
  expect(((await made.json()) as { idle_minutes: number }).idle_minutes).toBe(1);
  await context.request.post('/api/orgs', { data: { name: "Ada's team" } });

  // A second browser, signed in too, that never has a person at it: only background requests.
  const background = await request.newContext({ baseURL: studio.base });
  expect((await background.post('/api/auth/login', { data: ADA })).ok()).toBe(true);
  const started = Date.now();

  const a = await context.newPage();
  const b = await context.newPage();
  await a.goto('/home');
  await b.goto('/library');
  // being typed, never sent anywhere: a prompt box (kept, Task 40A) and a search box (never kept)
  await a.getByRole('textbox', { name: 'Prompt' }).first().fill('fox at dawn');
  await b.getByPlaceholder('Search Library…').fill('lion at noon');

  // the warning, in both tabs, 45 seconds after the last activity
  for (const page of [a, b]) {
    await expect(page.getByRole('alertdialog')).toContainText(
      'You’ll be signed out in 15 seconds because you’ve been away.',
      {
        timeout: 70_000,
      },
    );
  }
  await b.getByRole('button', { name: 'Stay signed in' }).click();
  for (const page of [a, b]) await expect(page.getByRole('alertdialog')).toBeHidden();
  expect((await background.get('/api/auth/me')).ok()).toBe(true); // background polling, not yet a minute

  // nothing more done: both tabs go to sign-in, saying why, with the page to come back to
  await expect(a).toHaveURL(/\/signin\?away=1&next=%2Fhome$/, { timeout: 80_000 });
  await expect(b).toHaveURL(/\/signin\?away=1&next=%2Flibrary$/, { timeout: 10_000 });
  for (const page of [a, b]) await expect(page.getByText('You were signed out after 1 minute away.')).toBeVisible();
  expect((await context.request.get('/api/auth/me')).status()).toBe(401);
  // what was being typed waits in this browser, for this account only
  // (one key per page and tab: scene.idle.kept:<page>#<tab>); a search box is never kept
  const kept = await a.evaluate(() =>
    Object.keys(localStorage)
      .filter((key) => key.startsWith('scene.idle.kept:'))
      .map((key) => key + ' ' + localStorage.getItem(key))
      .join(' | '),
  );
  expect(kept).toMatch(/scene\.idle\.kept:\/home#\S+ .*fox at dawn/);
  expect(kept).not.toContain('lion at noon');

  // the second browser polled all along and was refused by the server's own clock
  while (Date.now() - started < 62_000) await new Promise((r) => setTimeout(r, 1000));
  const refused = await background.get('/api/auth/me');
  expect(refused.status()).toBe(401);
  expect(((await refused.json()) as { detail: string }).detail).toBe('You were signed out after 1 minute away.');

  // signing in again comes back to Home, with what was typed in its prompt box, and says so
  await a.getByPlaceholder('you@company.com').fill(ADA.email);
  await a.getByPlaceholder('Your password').fill(ADA.password);
  const form = a.getByRole('region', { name: 'Sign-in form' });
  await ((await form.count()) ? form : a).getByRole('button', { name: 'Sign in', exact: true }).click();
  await expect(a).toHaveURL(/\/home$/);
  await expect(a.getByRole('textbox', { name: 'Prompt' }).first()).toHaveValue('fox at dawn');
  await expect(a.getByText('Your unsent text was put back')).toBeVisible();
  await a.waitForTimeout(1500);
  await expect(a).toHaveURL(/\/home$/); // and stays there
  await background.dispose();
  await context.close();
});
