// Shared credits and limits (Task 5): a new person signs up, sees the organization screen, makes one, sees 0 credits
// and the right message; the Studio admin adds credits in the console and the person generates (a motion graphic: the
// test studio has no model provider). A member reaches the daily limit and reads the right message; the balance changes
// in a second member's browser without a reload. Pictures of the new panel and settings, wide and at phone width, light
// and dark, go to SCENE_SHOTS_DIR (else test-results/shots-credits). Task 8: the API keeps stored units; the pages and the
// server's sentences say credits (1 credit = 10 units = ₹1), so what is read here goes through shownCredits.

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
const SHOTS = process.env.SCENE_SHOTS_DIR || join(HERE, '..', '..', 'test-results', 'shots-credits');
const SIZES = { wide: { width: 1440, height: 900 }, phone: { width: 390, height: 844 } };
const THEMES = ['light', 'dark'] as const;
const TITLE = { template: 'title_card', values: { title: 'Opening night' } };

type Person = { email: string; name: string; password: string; page: Page; id: number };

async function person(browser: Browser, name: string): Promise<Person> {
  const page = await (await browser.newContext({ extraHTTPHeaders: ADDRESS })).newPage();
  const account = {
    email: `${name.toLowerCase().replace(/\W+/g, '-')}-${Date.now()}-${Math.random().toString(36).slice(2, 6)}@local.test`,
    name,
    password: 'Credit-person-2026-pass',
  };
  const made = await page.request.post('/api/auth/register', { data: account });
  expect(made.ok(), await made.text()).toBe(true);
  const me = (await made.json()) as { id: number; credits: number };
  expect(me.credits).toBe(0); // a new account has no credits
  return { ...account, page, id: me.id };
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

let owner: Person;
let org: { ref: string; name: string };
let project: { id: number; ref: string };

test.beforeAll(() => mkdirSync(SHOTS, { recursive: true }));

test('a new person makes an organization, sees 0 credits and the right message, and generates once credits are added', async ({
  browser,
}) => {
  owner = await person(browser, 'Noor Owner');
  const page = owner.page;
  await page.goto('/home');
  await expect(page.getByTestId('no-org')).toBeVisible();
  await expect(badge(page)).toHaveCount(0); // in no organization: no balance at all
  await page.getByRole('button', { name: 'Create an organization' }).click();
  await page.getByLabel('Name', { exact: true }).fill('Monsoon Pictures');
  await page.getByRole('button', { name: 'Create organization', exact: true }).click();
  await expect(page).toHaveURL(/\/home$/); // Changed on purpose in Task 25: a new organization goes to Home
  await expect(badge(page)).toContainText('0');
  await badge(page).click();
  await expect(page.getByText('No credits left. Ask the Studio admin to add credits.')).toBeVisible();
  await shots(page, 'credit-panel-empty', async () => {
    // Changed on purpose in Task 29 (Fix 9): the panel shows my limits under "Your limits", as bars
    if (!(await page.getByText('Your limits').isVisible())) await badge(page).click();
    await expect(page.getByText('Your limits')).toBeVisible();
  });
  await page.keyboard.press('Escape');
  org = ((await (await page.request.get('/api/orgs')).json()) as { orgs: { ref: string; name: string }[] }).orgs[0];
  project = (await (await page.request.post('/api/projects', { data: { name: 'Monsoon', org: org.ref } })).json()) as {
    id: number;
    ref: string;
  };
  const price = (await (
    await page.request.post('/api/motion/estimate', { data: { ...TITLE, project_id: project.id } })
  ).json()) as { credits: number; payer: string };
  expect(price.payer).toBe('Monsoon Pictures');
  const refused = await page.request.post('/api/motion/render', { data: { ...TITLE, project_id: project.id } });
  expect(refused.status()).toBe(402);
  expect(((await refused.json()) as { detail: string }).detail).toBe(
    `Monsoon Pictures has 0 credits left. This needs ${shownCredits(price.credits)}. Ask the Studio admin to add credits.`,
  );

  await addCredits(browser, org.ref, 5000);
  await expect(badge(page)).toContainText(shownCredits(5000)); // live, without a reload: 5,000 units are 500 credits
  const made = await page.request.post('/api/motion/render', { data: { ...TITLE, project_id: project.id } });
  expect(made.ok(), await made.text()).toBe(true);
  expect(((await made.json()) as { credits: number }).credits).toBe(price.credits);
  await expect(badge(page)).toContainText(shownCredits(5000 - price.credits));
});

test('a member reaches the daily limit and reads the right message; a second member sees the balance change', async ({
  browser,
}) => {
  // two members of Monsoon Pictures, put in it as its invites would (orgs.spec.ts tests the invites themselves)
  const first = await person(browser, 'Ravi Member');
  const second = await person(browser, 'Lena Member');
  for (const who of [first, second])
    runSql(
      "INSERT INTO organization_members (org_id, user_id, role, joined) SELECT id, %s, 'member', now() FROM organizations WHERE ref = %s",
      [who.id, org.ref],
    );
  runSql("UPDATE projects SET org_open = 'creator' WHERE id = %s", [project.id]);
  const price = (await (
    await first.page.request.post('/api/motion/estimate', { data: { ...TITLE, project_id: project.id } })
  ).json()) as { credits: number };
  // the Owner sets the Members' daily limit to one render's price, in Manage team's Set limits (Task 35)
  await owner.page.goto('/settings/team');
  await owner.page.getByLabel('Creators, each day').fill(creditsInput(price.credits)); // typed in credits
  await owner.page.getByRole('button', { name: 'Save limits' }).click();
  await expect(owner.page.getByText('Limits saved.')).toBeVisible();
  await shots(owner.page, 'organization-credits-and-limits', async () => {
    await owner.page.goto('/settings/organization');
    await expect(owner.page.getByRole('heading', { level: 2, name: 'Credits' })).toBeVisible();
  });

  await second.page.goto('/home');
  const before = ((await (await second.page.request.get(`/api/orgs/${org.ref}/credits`)).json()) as { balance: number })
    .balance;
  // Changed on purpose in Task 35 (fix 1): the top bar shows what she may spend now (her daily limit, under the
  // balance); the organization's balance is in its pop-up, which follows it live
  await expect(badge(second.page)).toContainText(`${shownCredits(price.credits)}`);
  await expect(badge(second.page)).toContainText('left today');
  await badge(second.page).click();
  const balanceLine = second.page.getByTestId('panel-balance');
  await expect(balanceLine).toContainText(shownCredits(before));

  const one = await first.page.request.post('/api/motion/render', { data: { ...TITLE, project_id: project.id } });
  expect(one.ok(), await one.text()).toBe(true);
  // the second member's browser shows the new balance without a reload; never the first member's own use
  await expect(balanceLine).toContainText(shownCredits(before - price.credits));
  const theirs = (await (await second.page.request.get(`/api/orgs/${org.ref}/credits`)).json()) as {
    used_today: number;
  };
  expect(theirs.used_today).toBe(0);

  const two = await first.page.request.post('/api/motion/render', { data: { ...TITLE, project_id: project.id } });
  expect(two.status()).toBe(429);
  expect(((await two.json()) as { detail: string }).detail).toBe(
    `You have 0 credits left today in Monsoon Pictures. This needs ${shownCredits(price.credits)}.`,
  );
  await first.page.goto('/home');
  await badge(first.page).click();
  // Changed on purpose in Task 29 (Fix 9): what was used of the limit, and the notice that it is reached
  await expect(
    first.page.getByText(`${shownCredits(price.credits)} of ${shownCredits(price.credits)} used`),
  ).toBeVisible();
  await expect(
    first.page.getByText(/You've reached your daily limit\. The organization still has credits\./),
  ).toBeVisible();
  await expect(first.page.getByTestId('my-limit-day')).toContainText('Starts again at midnight');
  await shots(first.page, 'credit-panel-limit-reached', async () => {
    if (!(await first.page.getByText('Your limits').isVisible())) await badge(first.page).click();
    await expect(first.page.getByText('Your limits')).toBeVisible();
  });
});

test('the console lists organizations by balance and adds credits with a note', async ({ browser }) => {
  const page = await (await browser.newContext({ extraHTTPHeaders: ADDRESS })).newPage();
  const { email, password } = ACCOUNTS.admin;
  expect((await page.request.post(`${CONSOLE}/api/console/login`, { data: { email, password } })).ok()).toBe(true);
  await page.goto(`${CONSOLE}/organizations`);
  await expect(page.getByRole('main').getByText('Monsoon Pictures')).toBeVisible();
  await shots(page, 'console-organizations', async () => {
    await page.goto(`${CONSOLE}/organizations`);
    await expect(page.getByRole('main').getByText('Monsoon Pictures')).toBeVisible();
  });
  await page.getByRole('main').getByText('Monsoon Pictures').click();
  // Task 31: its own page (not a drawer)
  await expect(page).toHaveURL(/\/organizations\/ORG[A-Za-z0-9]{13}$/);
  const drawer = page.getByRole('main');
  // Task 35A: People and Who used what are one People list
  await expect(drawer.getByRole('heading', { name: 'People', level: 2 })).toBeVisible();
  await drawer.getByRole('button', { name: 'Add or take credits' }).click();
  await expect(page.locator('dialog[open]').getByRole('heading', { name: 'Add credits' })).toBeVisible();
  await shots(page, 'console-add-credits-dialog', async () => {
    await expect(page.locator('dialog[open]').getByRole('heading', { name: 'Add credits' })).toBeVisible();
  });
  // Task 8: typing 50 adds 500 stored units, and the balance rises by 50 shown credits
  const balance = () => Number(runSql('SELECT credits FROM organizations WHERE ref = %s', [org.ref])[0][0]);
  const before = balance();
  const dialog = page.locator('dialog[open]');
  await dialog.getByLabel('Amount').fill('2.55');
  await expect(dialog.getByText('Use at most one decimal, like 2.5 credits.')).toBeVisible();
  await dialog.getByLabel('Amount').fill('50');
  await dialog.getByPlaceholder('Shown in the credit log, for example "December top-up"').fill('Fifty');
  await expect(dialog.getByText(shownCredits(before + 500), { exact: true })).toBeVisible();
  await dialog.getByRole('button', { name: 'Add 50 credits' }).click();
  await expect(page.locator('dialog[open]').getByRole('heading', { name: 'Add credits' })).toHaveCount(0);
  await expect.poll(balance).toBe(before + 500);
});
