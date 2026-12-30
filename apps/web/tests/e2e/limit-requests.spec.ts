// Asking for more (Task 6), in two browsers: a Member is stopped by the daily limit, asks for more from the credit
// panel, an Admin sees the request appear without a reload and allows it for today, and the Member's limit rises and
// she generates without a refresh (a motion graphic: the test studio has no model provider). Then the next day the old
// limit is back: the day is moved on by moving the stored times back one day (the studio's own clock can't be set from
// a browser), and the raise allowed "for today" has ended. The usage page shows the same use as the limits. Pictures of
// the request window, the requests card and the usage card, wide and at phone width, light and dark, go to
// SCENE_SHOTS_DIR (else test-results/shots-requests).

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
const SHOTS = process.env.SCENE_SHOTS_DIR || join(HERE, '..', '..', 'test-results', 'shots-requests');
const SIZES = { wide: { width: 1440, height: 900 }, phone: { width: 390, height: 844 } };
const THEMES = ['light', 'dark'] as const;
const TITLE = { template: 'title_card', values: { title: 'Monsoon teaser' } };

type Person = { email: string; name: string; page: Page; id: number };

async function person(browser: Browser, name: string): Promise<Person> {
  const page = await (await browser.newContext({ extraHTTPHeaders: ADDRESS })).newPage();
  const account = {
    email: `${name.toLowerCase().replace(/\W+/g, '-')}-${Date.now()}-${Math.random().toString(36).slice(2, 6)}@local.test`,
    name,
    password: 'Limit-person-2026-pass',
  };
  const made = await page.request.post('/api/auth/register', { data: account });
  expect(made.ok(), await made.text()).toBe(true);
  return { email: account.email, name, page, id: ((await made.json()) as { id: number }).id };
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

/** The Studio admin, in the console (its own sign-in), adds credits to an organization. */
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

const badge = (page: Page) => page.getByTestId('credit-badge');
// Task 8: the API keeps stored units; pages and the server's sentences say credits (1 credit = 10 units)
const n = (v: number) => shownCredits(v);
const ZONE = 'Asia/Kolkata'; // the test studio's settings.time_zone (the default)

test.beforeAll(() => mkdirSync(SHOTS, { recursive: true }));

test('a member is stopped, asks, the Owner allows it for today, she generates without a refresh; the next day the old limit is back', async ({
  browser,
}) => {
  const owner = await person(browser, 'Asha Owner');
  const admin = owner; // Task 32: the Owner decides requests (the organization's Admin role is gone)
  const member = await person(browser, 'Meera Member');
  const org = (await (await owner.page.request.post('/api/orgs', { data: { name: 'Monsoon Films' } })).json()) as {
    ref: string;
  };
  const project = (await (
    await owner.page.request.post('/api/projects', { data: { name: 'Teaser', org: org.ref } })
  ).json()) as { id: number };
  runSql(
    "INSERT INTO organization_members (org_id, user_id, role, joined) SELECT id, %s, 'member', now() FROM organizations WHERE ref = %s",
    [member.id, org.ref],
  );
  runSql("UPDATE projects SET org_open = 'creator' WHERE id = %s", [project.id]);
  await addCredits(browser, org.ref, 5000);
  const price = (
    (await (
      await member.page.request.post('/api/motion/estimate', { data: { ...TITLE, project_id: project.id } })
    ).json()) as { credits: number }
  ).credits;
  // the Owner sets the Members' daily limit to one render's price
  const limits = await owner.page.request.put(`/api/orgs/${org.ref}/limits`, { data: { member_day: price } });
  expect(limits.ok(), await limits.text()).toBe(true);

  // the Admin has the organization's settings open, before anyone asks
  await admin.page.goto('/settings/team');
  await expect(admin.page.getByRole('heading', { level: 2, name: 'Requests for more' })).toBeVisible();
  await expect(admin.page.getByText('No requests waiting.')).toBeVisible();

  // the Member uses her day, and the next render is stopped by her daily limit, which says so
  expect(
    (await member.page.request.post('/api/motion/render', { data: { ...TITLE, project_id: project.id } })).ok(),
  ).toBe(true);
  const stopped = await member.page.request.post('/api/motion/render', { data: { ...TITLE, project_id: project.id } });
  expect(stopped.status()).toBe(429);
  const body = (await stopped.json()) as { detail: string; limit: { period: string; org: string } };
  expect(body.detail).toBe(`You have 0 credits left today in Monsoon Films. This needs ${n(price)}.`);
  expect(body.limit).toMatchObject({ period: 'day', org: org.ref });

  // she asks for more from the credit panel
  await member.page.goto('/home');
  await badge(member.page).click();
  await expect(member.page.getByText(`${n(price)} of ${n(price)} used`)).toBeVisible(); // Task 29: used, as a bar
  await member.page.getByTestId('ask-for-more').click();
  const dialog = member.page.getByRole('dialog', { name: 'Ask for more' });
  await expect(dialog.getByRole('heading', { name: 'Ask for more' })).toBeVisible();
  await dialog.getByLabel('How many credits more today').fill(creditsInput(price)); // typed in credits
  await dialog.getByLabel('Note (optional)').fill('One more title card for the teaser.');
  await shots(member.page, 'ask-for-more-dialog', async () => {
    await expect(dialog.getByRole('heading', { name: 'Ask for more' })).toBeVisible();
  });
  await dialog.getByRole('button', { name: 'Ask', exact: true }).click();
  await expect(dialog.getByText('Studio sends no email: requests show only inside Studio.')).toBeVisible();
  await dialog.getByRole('button', { name: 'Done' }).click();
  await member.page.keyboard.press('Escape'); // the credit panel, if it is still open

  // the Admin sees it at the top of the members list, and a count on the organization menu, without a reload
  const request = admin.page.getByTestId('limit-request');
  await expect(request).toContainText('Meera Member');
  await expect(request).toContainText(`asks for ${n(price)} more today`);
  await expect(request).toContainText('One more title card for the teaser.');
  await expect(admin.page.getByTestId('org-chip-requests')).toHaveText('1');
  await shots(admin.page, 'limit-requests-card', async () => {
    await request.scrollIntoViewIfNeeded();
    await expect(request).toBeVisible();
  });
  await expect(request.getByLabel('Answer to Meera Member')).toHaveValue('allow'); // "Allow for today" is the default
  await expect(request.getByLabel('Credits more for Meera Member')).toHaveValue(creditsInput(price));
  await request.getByRole('button', { name: 'Allow for today' }).click();
  await expect(admin.page.getByText('No requests waiting.')).toBeVisible();
  await expect(admin.page.getByTestId('org-chip-requests')).toHaveCount(0);

  // the Member's page sees the new limit at once, and she generates without a refresh
  await expect(member.page.getByTestId('credit-badge')).toBeVisible();
  await badge(member.page).click();
  await expect(member.page.getByText(`${n(price)} of ${n(2 * price)}`)).toBeVisible();
  await expect(member.page.getByText(`Includes ${n(price)} allowed for today`)).toBeVisible();
  const again = await member.page.request.post('/api/motion/render', { data: { ...TITLE, project_id: project.id } });
  expect(again.ok(), await again.text()).toBe(true);
  const balance = 5000 - 2 * price;
  // the balance: only what she used, no credit moved (Task 35, fix 1: the balance is in the pop-up, under her limits)
  await expect(member.page.getByTestId('panel-balance')).toContainText(n(balance));
  await member.page.keyboard.press('Escape');

  // the same use as her limit counts: by person in Manage team, by project in Analytics (Changed on purpose in Task
  // 35, fixes 3 and 5: the old Usage part is these two; Analytics has no model breakdown)
  await admin.page.reload();
  await expect(admin.page.getByTestId('team-person').filter({ hasText: 'Meera Member' })).toContainText(
    `Today ${n(2 * price)}`,
  );
  await admin.page.goto('/settings/analytics');
  const usage = admin.page.getByTestId('org-analytics');
  await expect(usage.getByRole('row', { name: /Teaser/ })).toContainText(n(2 * price));
  await shots(admin.page, 'organization-usage', async () => {
    await usage.scrollIntoViewIfNeeded();
    await expect(usage.getByRole('heading', { name: 'Spend' })).toBeVisible();
  });
  const mine = (await (await member.page.request.get(`/api/orgs/${org.ref}/usage`)).json()) as {
    everyone: boolean;
    people: { name: string }[];
  };
  expect(mine.everyone).toBe(false);
  expect(mine.people.map((p) => p.name)).toEqual(['Meera Member']);

  // what "Allow for today" stored ends at the next midnight of the studio's time zone (India), not before or after
  expect(
    runSql(
      "SELECT day_raise, day_raise_until = (date_trunc('day', now() AT TIME ZONE %s) + interval '1 day') AT TIME ZONE %s " +
        'FROM organization_members WHERE user_id = %s AND org_id = (SELECT id FROM organizations WHERE ref = %s)',
      [ZONE, ZONE, member.id, org.ref],
    ),
  ).toEqual([[price, true]]);

  // the next day: everything she did moves one day back, and the raise "for today" ends at its midnight
  runSql(
    "UPDATE credit_events SET created = created - interval '1 day', charged_at = charged_at - interval '1 day' " +
      'WHERE org_id = (SELECT id FROM organizations WHERE ref = %s)',
    [org.ref],
  );
  runSql(
    "UPDATE organization_members SET day_raise_until = now() - interval '1 second' WHERE user_id = %s AND org_id = " +
      '(SELECT id FROM organizations WHERE ref = %s)',
    [member.id, org.ref],
  );
  await member.page.reload();
  await badge(member.page).click();
  // the old limit, a whole day of it (Task 29: said as what was used of it)
  await expect(member.page.getByText(`0 of ${n(price)} used`)).toBeVisible();
  await expect(member.page.getByText(/allowed for today/)).toHaveCount(0);
  const standing = (await (await member.page.request.get(`/api/orgs/${org.ref}/credits`)).json()) as {
    day_limit: number;
    day_raise: number;
    balance: number;
  };
  expect(standing).toMatchObject({ day_limit: price, day_raise: 0, balance });
  expect(
    (await member.page.request.post('/api/motion/render', { data: { ...TITLE, project_id: project.id } })).ok(),
  ).toBe(true);
  expect(
    (await member.page.request.post('/api/motion/render', { data: { ...TITLE, project_id: project.id } })).status(),
  ).toBe(429);

  // "Allow for this month" ends on the 1st of next month, at midnight India time
  const monthly = await owner.page.request.put(`/api/orgs/${org.ref}/limits`, {
    data: { member_day: null, member_month: price },
  });
  expect(monthly.ok(), await monthly.text()).toBe(true);
  const asked = await member.page.request.post(`/api/orgs/${org.ref}/requests`, {
    data: { period: 'month', amount: price },
  });
  expect(asked.ok(), await asked.text()).toBe(true);
  const { mine: monthRequest } = (await asked.json()) as { mine: { id: number } };
  const allowed = await admin.page.request.post(`/api/orgs/${org.ref}/requests/${monthRequest.id}`, {
    data: { choice: 'allow' },
  });
  expect(allowed.ok(), await allowed.text()).toBe(true);
  expect(
    runSql(
      "SELECT month_raise, month_raise_until = (date_trunc('month', now() AT TIME ZONE %s) + interval '1 month') AT TIME ZONE %s " +
        'FROM organization_members WHERE user_id = %s AND org_id = (SELECT id FROM organizations WHERE ref = %s)',
      [ZONE, ZONE, member.id, org.ref],
    ),
  ).toEqual([[price, true]]);
});
