// A credit limit for each module (Task 14), in two browsers: an Admin sets a module's limit from its row in Analytics,
// a Member on that module's canvas is stopped by it and reads which limit in plain words, asks for more, the Admin
// sees the request without a reload and sets a new limit, and the Member renders without a refresh (a motion graphic,
// made on the studio's own machine). Then 150 modules open quickly in Analytics, with their bars, and the Admin sets one
// limit for all of them at once. Pictures of Analytics and the limit dialog, wide and at phone width, light and dark,
// go to SCENE_SHOTS_DIR (else test-results/shots-module-limits).

import { mkdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { expect, test, type Browser, type Page } from '@playwright/test';
import { CONSOLE } from '../../playwright.config';
import { shownCredits } from '../../src/common/format';
import { creditsInput } from '../../src/common/creditTyping';
import { ACCOUNTS } from './accounts';
import { runSql } from './db';
import { watch } from './watch';

const ADDRESS = { 'cf-connecting-ip': `198.51.100.${1 + Math.floor(Math.random() * 250)}` };
test.use({ extraHTTPHeaders: ADDRESS });
test.describe.configure({ mode: 'serial' });

const HERE = dirname(fileURLToPath(import.meta.url));
const SHOTS = process.env.SCENE_SHOTS_DIR || join(HERE, '..', '..', 'test-results', 'shots-module-limits');
const SIZES = { wide: { width: 1440, height: 900 }, phone: { width: 390, height: 844 } };
const THEMES = ['light', 'dark'] as const;
const TITLE = { template: 'title_card', values: { title: 'Episode 202' } };
// Task 8: the API keeps stored units; pages and the server's sentences say credits (1 credit = 10 units)
const n = (v: number) => shownCredits(v);

type Person = { email: string; name: string; page: Page; id: number };
type Place = { id: number; ref: string };

async function person(browser: Browser, name: string): Promise<Person> {
  const page = await (await browser.newContext({ extraHTTPHeaders: ADDRESS })).newPage();
  const account = {
    email: `${name.toLowerCase().replace(/\W+/g, '-')}-${Date.now()}-${Math.random().toString(36).slice(2, 6)}@local.test`,
    name,
    password: 'Module-limit-2026-pass',
  };
  const made = await page.request.post('/api/auth/register', { data: account });
  expect(made.ok(), await made.text()).toBe(true);
  await page.addInitScript(() => localStorage.setItem('scene.panel.last-tab', 'quick'));
  return { email: account.email, name, page, id: ((await made.json()) as { id: number }).id };
}

async function addCredits(browser: Browser, ref: string, amount: number) {
  const desk = await (await browser.newContext({ extraHTTPHeaders: ADDRESS })).newPage();
  const { email, password } = ACCOUNTS.admin;
  expect((await desk.request.post(`${CONSOLE}/api/console/login`, { data: { email, password } })).ok()).toBe(true);
  const added = await desk.request.post(`${CONSOLE}/api/admin/organizations/${ref}/credits`, {
    data: { amount, note: 'Playwright' },
  });
  expect(added.ok(), await added.text()).toBe(true);
  await desk.close();
}

async function shots(page: Page, name: string, draw: () => Promise<void>) {
  const problems = watch(page);
  for (const [size, viewport] of Object.entries(SIZES))
    for (const theme of THEMES) {
      await page.setViewportSize(viewport);
      await page.emulateMedia({ colorScheme: theme, reducedMotion: 'reduce' });
      await draw();
      await page.waitForTimeout(300);
      await page.screenshot({ path: join(SHOTS, `${name}-${size}-${theme}.png`) });
    }
  await page.setViewportSize(SIZES.wide);
  expect(problems).toEqual([]);
}

/** An organization with an Owner and a Member, a project open to its members, credits, and one module. Task 32: only
 *  the Owner sets credit limits and decides requests (the organization's Admin role is gone), so `admin` is the Owner. */
async function team(browser: Browser, title: string) {
  const owner = await person(browser, 'Asha Owner');
  const member = await person(browser, 'Meera Member');
  const org = (await (await owner.page.request.post('/api/orgs', { data: { name: title } })).json()) as { ref: string };
  const project = (await (
    await owner.page.request.post('/api/projects', { data: { name: 'Season two', org: org.ref } })
  ).json()) as Place;
  for (const [who, role] of [[member, 'member']] as const)
    runSql(
      'INSERT INTO organization_members (org_id, user_id, role, joined) SELECT id, %s, %s, now() FROM organizations WHERE ref = %s',
      [who.id, role, org.ref],
    );
  runSql("UPDATE projects SET org_open = 'creator' WHERE id = %s", [project.id]);
  await addCredits(browser, org.ref, 5000);
  return { owner, admin: owner, member, org, project };
}

test.beforeAll(() => mkdirSync(SHOTS, { recursive: true }));

test('an Admin sets a module limit, a Member is stopped, asks, the Admin raises it, and she renders without a refresh', async ({
  browser,
}) => {
  const { owner, admin, member, project } = await team(browser, 'Monsoon Films');
  const episode = (await (
    await owner.page.request.post('/api/projects', { data: { name: 'Episode 202', parent_id: project.id } })
  ).json()) as Place;
  const price = (
    (await (
      await member.page.request.post('/api/motion/estimate', { data: { ...TITLE, project_id: episode.id } })
    ).json()) as { credits: number }
  ).credits;
  const limit = price + Math.floor(price / 2); // one render fits; then half a render is left

  // the Admin sets Episode 202's limit from its row in Analytics
  await admin.page.goto(`/analytics/${project.ref}`);
  const row = admin.page.getByTestId('module-row').filter({ hasText: 'Episode 202' });
  await expect(row).toBeVisible();
  await row.getByRole('button', { name: 'Set credit limit of Episode 202' }).click();
  const dialog = admin.page.getByRole('dialog', { name: 'Set credit limit' });
  await expect(dialog.getByText('Used so far: 0 credits.', { exact: false })).toBeVisible();
  await expect(dialog.getByText(/A limit is not a balance/)).toBeVisible();
  await dialog.getByLabel('Credit limit', { exact: true }).fill(creditsInput(limit)); // typed in credits
  await shots(admin.page, 'set-credit-limit-dialog', async () => {
    await expect(dialog.getByRole('heading', { name: 'Set credit limit' })).toBeVisible();
  });
  await dialog.getByRole('button', { name: 'Save' }).click();
  await expect(row.getByTestId('limit-bar')).toContainText(`0 of ${n(limit)}`);
  await expect(row.getByTestId('limit-bar')).toContainText('all time');

  // the Member works on Episode 202's canvas: one render fits, the next is stopped by the module, in plain words
  expect(
    (await member.page.request.post('/api/motion/render', { data: { ...TITLE, project_id: episode.id } })).ok(),
  ).toBe(true);
  await member.page.goto(`/canvas/${project.ref}/module/${episode.ref}`);
  const panel = member.page.getByRole('complementary', { name: 'Make something' });
  await expect(panel).toBeVisible({ timeout: 15_000 });
  await panel.getByRole('button', { name: /Title card/ }).click();
  await panel.getByRole('textbox', { name: 'Title' }).fill('Episode 202');
  await panel.getByRole('button', { name: /Render/ }).click();
  await expect(
    panel.getByText(`Episode 202 has ${n(limit - price)} credits left. This needs ${n(price)}.`),
  ).toBeVisible();

  // she asks for more, beside the message
  await panel.getByTestId('ask-for-more').click();
  const ask = member.page.getByRole('dialog', { name: 'Ask for more' });
  await expect(ask.getByText(/raise the credit limit of Episode 202/)).toBeVisible();
  await ask.getByLabel('How many credits more').fill(creditsInput(price));
  await ask.getByLabel('Note (optional)').fill('The finale needs one more title.');
  await ask.getByRole('button', { name: 'Ask', exact: true }).click();
  await expect(ask.getByText(/The Owner of Monsoon Films sees your request/)).toBeVisible();
  await ask.getByRole('button', { name: 'Done' }).click();

  // the Admin sees it in the organization's settings, live, and sets a new limit for the module
  await admin.page.goto('/settings/team');
  const request = admin.page.getByTestId('limit-request');
  await expect(request).toContainText('Meera Member');
  await expect(request).toContainText(`asks for ${n(price)} more credits for Episode 202`);
  await expect(request).toContainText(`${n(price)} of ${n(limit)} used, all time`);
  await expect(request.getByLabel('Answer to Meera Member')).toHaveValue('for_good'); // no "for today": no day here
  await expect(request.getByLabel('New credit limit of Episode 202')).toHaveValue(creditsInput(limit + price)); // typed in credits
  await request.getByRole('button', { name: 'Set limit' }).click();
  await expect(admin.page.getByText('No requests waiting.')).toBeVisible();

  // the Member renders again on the same page, without a refresh
  await panel.getByRole('button', { name: /Render/ }).click();
  await expect(panel.getByText('Rendering. It will appear on the canvas.')).toBeVisible();
  const used = runSql(
    "SELECT -SUM(amount) FROM credit_events WHERE project_id = %s AND reason IN ('generation', 'agent', 'refund')",
    [episode.id],
  );
  expect(Number(used[0][0])).toBe(2 * price);

  // a Member can't set a limit, on the server either
  const refused = await member.page.request.put(`/api/projects/${project.id}/credit-limits`, {
    data: { modules: [episode.id], limit: 100000 },
  });
  expect(refused.status()).toBe(403);
});

test('150 modules open quickly in Analytics with their bars, and one limit is set for all of them at once', async ({
  browser,
}) => {
  const { admin, project } = await team(browser, 'Long Series');
  runSql(
    'INSERT INTO projects (user_id, name, created, parent_id, ref, credit_limit) ' +
      "SELECT p.user_id, 'Episode ' || g, now(), p.id, 'MOD' || substr(md5(random()::text || g), 1, 13), 1000 + g " +
      'FROM projects p, generate_series(1, 150) g WHERE p.id = %s',
    [project.id],
  );
  const started = Date.now();
  await admin.page.goto(`/analytics/${project.ref}`);
  await expect(admin.page.getByTestId('module-row')).toHaveCount(151, { timeout: 15_000 });
  expect(Date.now() - started).toBeLessThan(8_000);
  await expect(
    admin.page.getByTestId('module-row').filter({ hasText: 'Episode 150' }).getByTestId('limit-bar'),
  ).toContainText(`0 of ${n(1150)}`);
  await shots(admin.page, 'analytics-module-limits', async () => {
    await expect(admin.page.getByRole('heading', { name: 'Spend by module' })).toBeVisible();
  });

  await admin.page.getByLabel('Choose all 151').check();
  await admin.page.getByTestId('set-many-limits').click();
  const dialog = admin.page.getByRole('dialog', { name: 'Set credit limit' });
  await dialog.getByLabel('Credit limit for each').fill('500'); // 500 credits: 5,000 stored units
  await dialog.getByRole('button', { name: 'Save' }).click();
  await expect(admin.page.getByTestId('limit-bar').filter({ hasText: `0 of ${n(5000)}` })).toHaveCount(151);
});
