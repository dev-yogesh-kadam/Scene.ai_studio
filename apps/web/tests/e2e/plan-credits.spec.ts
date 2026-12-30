// Plan and credits (Task 15, 12-plan-and-credits-page.md): the page as an organization's Owner, as a Member and as
// someone in no organization; no plans ("Plans are coming soon."); the console's Add suggested plans (a preview, then
// three plans); the account menu, the settings side menu and the balance panel's links; Contact sales shows its message
// and sends no request; phone width, both themes, by keyboard. A Member's page asks for nothing but their own use.
// Pictures of the page, wide and at phone width, light and dark, go to SCENE_SHOTS_DIR (else test-results/shots-plan).

import { mkdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { expect, test, type Browser, type Page, type Request } from '@playwright/test';
import { CONSOLE } from '../../playwright.config';
import { ACCOUNTS } from './accounts';
import { runSql } from './db';
import { watch } from './watch';

const ADDRESS = { 'cf-connecting-ip': `198.51.100.${1 + Math.floor(Math.random() * 250)}` };
test.use({ extraHTTPHeaders: ADDRESS });
test.describe.configure({ mode: 'serial' });

const HERE = dirname(fileURLToPath(import.meta.url));
const SHOTS = process.env.SCENE_SHOTS_DIR || join(HERE, '..', '..', 'test-results', 'shots-plan');
const SIZES = { wide: { width: 1440, height: 900 }, phone: { width: 390, height: 844 } };
const THEMES = ['light', 'dark'] as const;

type Person = { email: string; name: string; page: Page; id: number };

async function person(browser: Browser, name: string): Promise<Person> {
  const page = await (await browser.newContext({ extraHTTPHeaders: ADDRESS })).newPage();
  const account = {
    email: `${name.toLowerCase().replace(/\W+/g, '-')}-${Date.now()}-${Math.random().toString(36).slice(2, 6)}@local.test`,
    name,
    password: 'Plan-person-2026-pass',
  };
  const made = await page.request.post('/api/auth/register', { data: account });
  expect(made.ok(), await made.text()).toBe(true);
  return { email: account.email, name, page, id: ((await made.json()) as { id: number }).id };
}

async function console_(browser: Browser) {
  const desk = await (await browser.newContext({ extraHTTPHeaders: ADDRESS })).newPage();
  const { email, password } = ACCOUNTS.admin;
  expect((await desk.request.post(`${CONSOLE}/api/console/login`, { data: { email, password } })).ok()).toBe(true);
  return desk;
}

const plans = (page: Page) => page.getByTestId('plan-card');

let owner: Person;
let member: Person;
let nobody: Person;
let orgRef = '';

test.beforeAll(async ({ browser }) => {
  mkdirSync(SHOTS, { recursive: true });
  runSql('DELETE FROM credit_packages'); // the page starts with no plans; afterAll leaves none again
  owner = await person(browser, 'Asha Owner');
  member = await person(browser, 'Meera Member');
  nobody = await person(browser, 'Nina Nobody');
  orgRef = (
    (await (await owner.page.request.post('/api/orgs', { data: { name: 'Monsoon Films' } })).json()) as {
      ref: string;
    }
  ).ref;
  runSql(
    "INSERT INTO organization_members (org_id, user_id, role, joined) SELECT id, %s, 'member', now() FROM organizations WHERE ref = %s",
    [member.id, orgRef],
  );
  const desk = await console_(browser);
  const added = await desk.request.post(`${CONSOLE}/api/admin/organizations/${orgRef}/credits`, {
    data: { amount: 12000, note: 'Playwright' },
  });
  expect(added.ok(), await added.text()).toBe(true);
  await desk.close();
  // the Member's own limit, so "what is left" has a number
  const limits = await owner.page.request.put(`/api/orgs/${orgRef}/limits`, { data: { member_day: 500 } });
  expect(limits.ok(), await limits.text()).toBe(true);
});

test.afterAll(() => {
  runSql('DELETE FROM credit_packages');
});

test('no plans: "Plans are coming soon." and no empty cards; Contact sales says it is coming and sends nothing', async () => {
  const page = owner.page;
  const problems = watch(page);
  await page.goto('/settings/plan');
  await expect(page.getByRole('heading', { level: 1, name: 'Plan and credits' })).toBeVisible();
  await expect(page.getByTestId('plans-soon')).toHaveText('Plans are coming soon.');
  await expect(plans(page)).toHaveCount(0);
  await expect(page.getByTestId('plans-closed')).toHaveCount(0);

  await expect(page.getByText('Need more credits or a plan for a bigger team?')).toBeVisible();
  const sent: Request[] = [];
  const record = (r: Request) => sent.push(r);
  let popups = 0;
  page.on('request', record);
  page.context().on('page', () => popups++);
  const before = page.url();
  await page.getByRole('button', { name: 'Contact sales' }).click();
  await expect(page.getByTestId('contact-sales-said')).toHaveText('Contact sales is coming soon.');
  await page.waitForTimeout(1000);
  page.off('request', record);
  // nothing sent, saved or opened. The studio's monitor may send a sampled Web Vital (INP after a click, monitor.ts):
  // that is the page's speed, not the button's; an error report would still fail here.
  const vital = (r: Request) =>
    r.url().endsWith('/api/client-errors') && (JSON.parse(r.postData() || '{}') as { kind?: string }).kind === 'vital';
  expect(sent.filter((r) => !vital(r)).map((r) => `${r.method()} ${r.url()} ${r.postData() ?? ''}`)).toEqual([]);
  expect(popups).toBe(0);
  expect(page.url()).toBe(before);
  await expect(page.getByTestId('contact-sales-said')).toHaveText('', { timeout: 8000 }); // gone after a few seconds
  expect(problems).toEqual([]);
});

test('the console adds the suggested plans after a preview; the Owner sees three cards, lowest price first', async ({
  browser,
}) => {
  const desk = await console_(browser);
  await desk.goto(`${CONSOLE}/pricing`);
  const suggested = desk.getByTestId('suggested-plans');
  await suggested.getByRole('button', { name: 'Add suggested plans' }).click();
  await expect(suggested.getByRole('row', { name: /Team \(Popular\)/ })).toContainText('₹1,999');
  await expect(suggested.getByRole('row', { name: /Team \(Popular\)/ })).toContainText('2,100');
  // the preview made nothing
  expect(((await (await owner.page.request.get('/api/credit-plans')).json()) as { plans: unknown[] }).plans).toEqual(
    [],
  );
  await suggested.getByRole('button', { name: 'Add these plans' }).click();
  await expect(desk.getByTestId('suggested-plans')).toHaveCount(0); // offered only while there are none
  await expect(desk.getByRole('cell', { name: /Starter/ })).toBeVisible();
  await expect(desk.getByText('The suggested plans were added.')).toBeVisible(); // said after the list refreshed
  await desk.close();

  const page = owner.page;
  const problems = watch(page);
  await page.goto('/settings/plan');
  await expect(plans(page)).toHaveCount(3);
  const cards = plans(page);
  await expect(cards.nth(0)).toContainText('Starter');
  await expect(cards.nth(0)).toContainText('₹499');
  await expect(cards.nth(0)).toContainText('500 credits');
  await expect(cards.nth(1)).toContainText('Team');
  await expect(cards.nth(1)).toContainText('Popular');
  await expect(cards.nth(1)).toContainText('₹1,999');
  await expect(cards.nth(1)).toContainText('2,100 credits');
  await expect(cards.nth(1)).toContainText('includes 100 bonus credits');
  await expect(cards.nth(2)).toContainText('₹4,999');
  await expect(cards.nth(2)).toContainText('5,500 credits');
  for (let i = 0; i < 3; i++) await expect(cards.nth(i)).toContainText('before GST · one time');
  await expect(page.getByText(/per month/i)).toHaveCount(0);
  await expect(page.getByText('Popular', { exact: true })).toHaveCount(1);
  await expect(page.getByRole('button', { name: /buy/i })).toHaveCount(0);
  await expect(page.getByTestId('plans-closed')).toHaveText('Buying online isn’t open yet.');

  // Current plan, as the Owner: none given yet, the balance beside it; Usage and limits: everyone's use, no limit of
  // her own (changed on purpose in Task 29 Fix 7: "Your credits" became Current plan and Usage and limits)
  await expect(page.getByRole('region', { name: 'Current plan' })).toContainText('Monsoon Films');
  const standing = page.getByTestId('plan-standing');
  await expect(standing).toContainText('1,200 credits');
  await expect(page.getByTestId('plan-none')).toHaveText('No plan yet');
  await expect(page.getByTestId('plan-usage')).toContainText('Used today, everyone');
  await expect(page.getByTestId('plan-my-limits')).toContainText('No limit');
  // the order of the page (Fix 7.3)
  expect(await page.getByRole('heading', { level: 2 }).allTextContents()).toEqual([
    'Current plan',
    'Credit plans',
    'Usage and limits',
  ]);

  for (const [size, viewport] of Object.entries(SIZES))
    for (const theme of THEMES) {
      await page.setViewportSize(viewport);
      await page.emulateMedia({ colorScheme: theme, reducedMotion: 'reduce' });
      await page.evaluate(() => window.scrollTo(0, 0));
      await page.waitForTimeout(300);
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
      await page.screenshot({ path: join(SHOTS, `plan-owner-${size}-${theme}.png`), fullPage: true });
    }
  // at phone width the side menu folds up under one button
  await page.setViewportSize(SIZES.phone);
  const fold = page.getByRole('button', { name: 'Plan and credits' });
  await expect(fold).toHaveAttribute('aria-expanded', 'false');
  await expect(page.getByRole('link', { name: 'Manage team' })).toBeHidden();
  await fold.click();
  await expect(page.getByRole('link', { name: 'Manage team' })).toBeVisible();
  await page.screenshot({ path: join(SHOTS, 'plan-owner-phone-menu-dark.png') });
  await page.setViewportSize(SIZES.wide);
  await page.emulateMedia({ colorScheme: 'light' });
  expect(problems).toEqual([]);
});

test('the account menu, the side menu and the balance panel lead to Plan and credits; by keyboard', async () => {
  const page = owner.page;
  await page.goto('/projects');
  await page.getByRole('button', { name: 'Your account' }).click();
  const menu = page.getByRole('menu', { name: 'Account' });
  const names = await menu.getByRole('menuitem').allTextContents();
  // Changed on purpose in Task 29 (Fix 10): no Usage row in the account menu (it stays in Organization settings)
  expect(names.some((n) => n.startsWith('Usage'))).toBe(false);
  const at = names.findIndex((n) => n.startsWith('Organization settings'));
  // Changed on purpose in Task 35 (fix 3): the Owner's Analytics sits between Manage team and Plan and credits
  expect(names.slice(at, at + 4).map((n) => n.replace(/\d+$/, ''))).toEqual([
    'Organization settings',
    'Manage team',
    'Analytics',
    'Plan and credits',
  ]);
  await menu.getByRole('menuitem', { name: 'Plan and credits' }).click();
  await expect(page).toHaveURL(/\/settings\/plan$/);

  // the side menu: two groups, the page shown marked
  const side = page.getByRole('navigation', { name: 'Settings' });
  await expect(side.getByRole('group', { name: 'Organization' })).toBeVisible();
  await expect(side.getByRole('group', { name: 'Account' })).toBeVisible();
  await expect(side.getByRole('link', { name: 'Plan and credits' })).toHaveAttribute('aria-current', 'page');
  await side.getByRole('link', { name: 'Manage team' }).click();
  await expect(page).toHaveURL(/\/settings\/team$/); // its own page since Task 35
  await expect(page.getByRole('heading', { level: 2, name: 'People' })).toBeVisible();

  // the balance panel
  await page.getByTestId('credit-badge').click();
  await page.getByRole('link', { name: 'Plan and credits' }).last().click();
  await expect(page).toHaveURL(/\/settings\/plan$/);

  // by keyboard: Tab reaches Contact sales, Enter says it is coming soon
  await page.getByRole('heading', { level: 1, name: 'Plan and credits' }).click();
  const button = page.getByRole('button', { name: 'Contact sales' });
  for (let i = 0; i < 40 && !(await button.evaluate((b) => b === document.activeElement)); i++)
    await page.keyboard.press('Tab');
  await expect(button).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(page.getByTestId('contact-sales-said')).toHaveText('Contact sales is coming soon.');
});

test('a Member sees the balance and her own use only; her page asks for nobody else’s', async () => {
  const page = member.page;
  const problems = watch(page);
  // every answer the page gets while it is open (the live connection's balance too comes from the server's own-use
  // standing): none names anybody else or holds the organization's totals
  const asked: string[] = [];
  const bodies: Promise<string>[] = [];
  page.on('response', (r) => {
    if (!r.url().includes('/api/')) return;
    asked.push(r.url());
    bodies.push(r.text().catch(() => ''));
  });
  await page.goto('/settings/plan');
  const standing = page.getByTestId('plan-standing');
  await expect(standing).toContainText('1,200 credits');
  await expect(page.getByTestId('plan-usage')).toContainText('You used today');
  // her daily limit: 500 units, nothing used (Task 29: as a bar, the same as the balance panel's)
  await expect(page.getByTestId('plan-my-limits').getByTestId('my-limit-day')).toContainText('0 of 50 used');
  await expect(page.getByTestId('plan-my-limits').getByTestId('my-limit-day')).toContainText('50 left');
  await expect(standing).not.toContainText('everyone');
  await expect(page.getByTestId('plan-usage')).not.toContainText('everyone');
  await expect(plans(page)).toHaveCount(3);
  await page.waitForLoadState('networkidle');
  expect(asked.filter((u) => u.includes('/usage'))).toEqual([]);
  const credits = await page.request.get(`/api/orgs/${orgRef}/credits`); // what the page's panel asks
  const found = (await credits.json()) as Record<string, unknown>;
  expect(found.role).toBe('member');
  for (const key of ['people', 'totals', 'everyone']) expect(found).not.toHaveProperty(key);
  for (const body of await Promise.all(bodies)) {
    expect(body).not.toContain(owner.email);
    expect(body).not.toContain(owner.name);
    expect(body).not.toContain('"totals"');
  }
  await page.screenshot({ path: join(SHOTS, 'plan-member-wide-light.png'), fullPage: true });
  expect(problems).toEqual([]);
});

test('someone in no organization is told to make or join one, and still sees the plans', async () => {
  const page = nobody.page;
  const problems = watch(page);
  await page.goto('/settings/plan');
  await expect(page.getByTestId('plan-no-org')).toHaveText('Create or join an organization to use credits.');
  await expect(plans(page)).toHaveCount(3);
  await page.setViewportSize(SIZES.phone);
  await page.emulateMedia({ colorScheme: 'dark' });
  await page.screenshot({ path: join(SHOTS, 'plan-no-org-phone-dark.png'), fullPage: true });
  expect(problems).toEqual([]);
});

// ---------------------------------------------------------------- Task 29 Fix 7: which plan the organization has

async function openAddCredits(desk: Page) {
  await desk.goto(`${CONSOLE}/organizations`);
  await desk.getByPlaceholder('Search organization').fill(orgRef);
  await desk.getByRole('row', { name: new RegExp(orgRef) }).click();
  await expect(desk).toHaveURL(new RegExp('/organizations/' + orgRef + '$')); // Task 31: its own page
  await desk.getByRole('button', { name: 'Add or take credits' }).click();
  return desk.locator('dialog[open]');
}

test('the console gives a plan from Add credits: the amount and note are filled and shown, the plan becomes current', async ({
  browser,
}) => {
  const desk = await console_(browser);
  const problems = watch(desk);
  let dialog = await openAddCredits(desk);
  await expect(dialog.getByTestId('dialog-current-plan')).toContainText('No plan yet');
  await dialog.getByRole('radio', { name: 'From a plan' }).click();
  const choices = dialog.getByRole('radiogroup', { name: 'Plan' }).getByRole('radio');
  await expect(choices).toHaveCount(3);
  await dialog.getByRole('radio', { name: /^Team/ }).check();
  // both filled and still shown before saving: the amount (credits and bonus) can't be typed over, the note can
  await expect(dialog.getByLabel('Amount')).toHaveValue('2100');
  await expect(dialog.getByLabel('Amount')).toHaveAttribute('readonly', '');
  // the read-only Amount looks it: a dashed edge, no field background (polled: the background fades on a transition)
  await expect
    .poll(() =>
      dialog.getByLabel('Amount').evaluate((box) => {
        const look = getComputedStyle(box);
        return [look.borderStyle, look.backgroundColor];
      }),
    )
    .toEqual(['dashed', 'rgba(0, 0, 0, 0)']);
  await expect(dialog.getByLabel('Note')).toHaveValue('Team plan');
  await expect(dialog).toContainText('2,000 credits and 100 bonus');
  await expect(dialog).toContainText('New balance 3,300');
  await expect(dialog.getByTestId('dialog-plan-effect')).toHaveText('Team becomes its current plan.');
  await dialog.getByRole('button', { name: 'Give Team: 2,100 credits' }).click();
  await expect(desk.locator('dialog[open]')).toHaveCount(0);
  // its page and its row show the plan and its date
  await expect(desk.getByText('Current plan', { exact: true })).toBeVisible();
  await desk.getByRole('link', { name: 'Organizations' }).first().click(); // back to the list (Task 31: a page, not a drawer)
  await expect(desk.getByRole('row', { name: new RegExp(orgRef) }).getByTestId('org-row-plan')).toContainText('Team');
  await desk.setViewportSize(SIZES.wide);
  for (const theme of THEMES) {
    await desk.emulateMedia({ colorScheme: theme });
    await desk.screenshot({ path: join(SHOTS, `console-org-row-${theme}.png`) });
  }
  // a free top-up leaves the plan: said in the window, and kept
  dialog = await openAddCredits(desk);
  await expect(dialog.getByTestId('dialog-current-plan')).toContainText('Team, given on');
  await dialog.getByLabel('Amount').fill('10');
  await dialog.getByLabel('Note').fill('A small top-up');
  await expect(dialog.getByTestId('dialog-plan-effect')).toHaveText('The current plan stays as it is.');
  await dialog.getByRole('button', { name: 'Add 10 credits' }).click();
  await expect(desk.locator('dialog[open]')).toHaveCount(0);
  await expect(desk.getByRole('button', { name: 'Clear plan' })).toBeVisible();
  expect(problems).toEqual([]);
  await desk.close();
});

test('the Owner sees the plan with its price and date, marked on its card; the Member its name and credits only', async () => {
  const page = owner.page;
  const problems = watch(page);
  await page.goto('/settings/plan');
  await expect(page.getByTestId('plan-current-name')).toHaveText('Team');
  await expect(page.getByTestId('plan-current')).toContainText('2,100 credits');
  await expect(page.getByTestId('plan-current-price')).toHaveText('₹1,999 before GST');
  await expect(page.getByTestId('plan-current-given')).toContainText(/Given on \d{1,2} \w+ \d{4}/);
  await expect(page.getByTestId('plan-standing')).toContainText('3,310 credits');
  const marked = plans(page).filter({ hasText: 'Current plan' });
  await expect(marked).toHaveCount(1);
  await expect(marked).toContainText('Team');
  await expect(marked).toHaveAttribute('aria-current', 'true');
  await expect(page.getByText(/renews|per month/i)).toHaveCount(0);
  await expect(page.getByRole('button', { name: /buy/i })).toHaveCount(0);
  for (const [size, viewport] of Object.entries(SIZES))
    for (const theme of THEMES) {
      await page.setViewportSize(viewport);
      await page.emulateMedia({ colorScheme: theme, reducedMotion: 'reduce' });
      await page.waitForTimeout(300);
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
      await page.screenshot({ path: join(SHOTS, `plan-owner-current-${size}-${theme}.png`), fullPage: true });
    }
  await page.setViewportSize(SIZES.wide);
  expect(problems).toEqual([]);

  const mine = member.page;
  const bodies: Promise<string>[] = [];
  mine.on('response', (r) => {
    if (r.url().includes('/api/')) bodies.push(r.text().catch(() => ''));
  });
  await mine.goto('/settings/plan');
  await expect(mine.getByTestId('plan-current-name')).toHaveText('Team');
  await expect(mine.getByTestId('plan-current')).toContainText('2,100 credits');
  await expect(mine.getByTestId('plan-current-price')).toHaveCount(0);
  await expect(mine.getByTestId('plan-current-given')).toHaveCount(0);
  await expect(plans(mine).filter({ hasText: 'Current plan' })).toContainText('Team');
  await mine.waitForLoadState('networkidle');
  // no answer the Member's page got holds the price or the date of what was given (the cards' list prices do stay)
  const credits = (await (await mine.request.get(`/api/orgs/${orgRef}/credits`)).json()) as { plan: object };
  expect(Object.keys(credits.plan).sort()).toEqual(['bonus_credits', 'credits', 'id', 'name']);
  for (const body of await Promise.all(bodies)) {
    expect(body).not.toContain('"given"');
    if (body.includes('"plan"') && !body.includes('"plans"')) expect(body).not.toContain('price_inr');
  }
  for (const theme of THEMES) {
    await mine.setViewportSize(SIZES.phone);
    await mine.emulateMedia({ colorScheme: theme });
    await mine.screenshot({ path: join(SHOTS, `plan-member-current-phone-${theme}.png`), fullPage: true });
  }
  await mine.setViewportSize(SIZES.wide);
});

test('a plan renamed and repriced but still offered: its card is marked and says what was given; Current plan says both', async ({
  browser,
}) => {
  const desk = await console_(browser);
  const listed = (await (await desk.request.get(`${CONSOLE}/api/admin/pricing/packages/active`)).json()) as {
    plans: { id: number; name: string }[];
  };
  const team = listed.plans.find((p) => p.name === 'Team')!;
  await desk.request.put(`${CONSOLE}/api/admin/pricing/packages/${team.id}`, {
    data: { name: 'Team Plus', price_inr: 2499 },
  });
  const page = owner.page;
  await page.goto('/settings/plan');
  await expect(page.getByTestId('plan-current-name')).toHaveText('Team'); // what was given
  await expect(page.getByTestId('plan-current-changed')).toHaveText(
    'Given as Team at ₹1,999. Now offered as Team Plus at ₹2,499.',
  );
  const marked = plans(page).filter({ hasText: 'Current plan' });
  await expect(marked).toHaveCount(1);
  await expect(marked.getByRole('heading')).toHaveText('Team Plus'); // the plan as offered now
  await expect(marked.getByTestId('plan-card-given-as')).toHaveText('Yours was given as Team');
  for (const theme of THEMES) {
    await page.emulateMedia({ colorScheme: theme });
    await page.screenshot({ path: join(SHOTS, `plan-owner-renamed-wide-${theme}.png`), fullPage: true });
  }
  // the Member: the names only, never the price given
  const mine = member.page;
  await mine.goto('/settings/plan');
  await expect(mine.getByTestId('plan-current-changed')).toHaveText('Given as Team. Now offered as Team Plus.');
  await expect(plans(mine).filter({ hasText: 'Current plan' }).getByTestId('plan-card-given-as')).toHaveText(
    'Yours was given as Team',
  );
  await desk.request.put(`${CONSOLE}/api/admin/pricing/packages/${team.id}`, {
    data: { name: 'Team', price_inr: 1999 },
  });
  await page.goto('/settings/plan');
  await expect(page.getByTestId('plan-card-given-as')).toHaveCount(0);
  await expect(page.getByTestId('plan-current-changed')).toHaveCount(0);
  await desk.close();
});

test('a plan switched off later stays as Current plan, off the cards; clearing it says "No plan yet"', async ({
  browser,
}) => {
  const desk = await console_(browser);
  const listed = (await (await desk.request.get(`${CONSOLE}/api/admin/pricing/packages/active`)).json()) as {
    plans: { id: number; name: string }[];
  };
  const team = listed.plans.find((p) => p.name === 'Team')!;
  await desk.request.put(`${CONSOLE}/api/admin/pricing/packages/${team.id}`, {
    data: { name: 'Team Plus', price_inr: 2999 },
  });
  await desk.request.put(`${CONSOLE}/api/admin/pricing/packages/${team.id}`, { data: { active: false } });
  const page = owner.page;
  await page.goto('/settings/plan');
  await expect(page.getByTestId('plan-current-name')).toHaveText('Team'); // as it was that day
  await expect(page.getByTestId('plan-current-price')).toHaveText('₹1,999 before GST');
  await expect(plans(page)).toHaveCount(2);
  await expect(plans(page).filter({ hasText: 'Current plan' })).toHaveCount(0);
  // the console clears it: the balance stays
  await desk.goto(`${CONSOLE}/organizations`);
  await desk.getByPlaceholder('Search organization').fill(orgRef);
  await desk.getByRole('row', { name: new RegExp(orgRef) }).click();
  await desk.getByRole('button', { name: 'Clear plan' }).click();
  await desk.getByRole('button', { name: 'OK' }).click();
  await expect(desk.getByRole('button', { name: 'Clear plan' })).toHaveCount(0);
  await page.goto('/settings/plan');
  await expect(page.getByTestId('plan-none')).toHaveText('No plan yet');
  await expect(page.getByTestId('plan-standing')).toContainText('3,310 credits');
  await desk.request.put(`${CONSOLE}/api/admin/pricing/packages/${team.id}`, {
    data: { name: 'Team', price_inr: 1999, active: true },
  });
  await desk.close();
});

test('Older projects shown: the page says to pick an organization, and still shows the plans', async ({ browser }) => {
  const old = await person(browser, 'Omar Older');
  expect((await old.page.request.post('/api/orgs', { data: { name: 'Omar Films' } })).ok()).toBe(true);
  runSql(
    "INSERT INTO projects (user_id, name, created, canvas_name, ref) VALUES (%s, 'Old film', now(), 'Module 1', %s)",
    [old.id, 'PRJ' + `${Date.now()}`.slice(-13).padStart(13, 'x')],
  );
  // Older projects chosen in the account menu (orgs.tsx keeps the choice in this browser)
  await old.page.goto('/settings/plan');
  await old.page.evaluate((id) => localStorage.setItem(`scene.org.${id}`, 'older'), old.id);
  await old.page.reload();
  await expect(old.page.getByTestId('plan-older')).toContainText('Older projects belong to no organization');
  await expect(old.page.getByTestId('plan-usage')).toHaveCount(0);
  await expect(plans(old.page)).toHaveCount(3);
});
