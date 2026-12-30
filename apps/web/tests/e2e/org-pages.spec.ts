// Task 35, release 35B (32-console-and-org-pages.md): Studio's organization pages by role. Fix 18's table through the
// menu and straight to the server, "Leave organization" in the switcher; fix 1's top bar number (limits, no limit, an
// empty balance, a Viewer) with the balance in the pop-up; fix 2's two pages (Organization settings, Manage team with
// Invite, Set limits, the people and their ⋮ menu); fix 5's spend in the whole organization; fix 3's Analytics, refused
// to a Manager; fix 4's module limits set by a Manager in their project and refused to a Creator; fix 17: Studio
// accounts gone from Studio, its invite links in the console's Users. Pictures, light and dark, go to SCENE_SHOTS_DIR
// (else test-results/shots-org-pages). Made-up people only; no models.

import { mkdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { expect, test, type Browser, type Page } from '@playwright/test';
import { CONSOLE } from '../../playwright.config';
import { creditWord, shownCredits } from '../../src/common/format';
import { ACCOUNTS } from './accounts';
import { olderProject, runSql } from './db';
import { signIn } from './signin';

const ADDRESS = { 'cf-connecting-ip': `198.51.100.${1 + Math.floor(Math.random() * 250)}` };
test.use({ extraHTTPHeaders: ADDRESS });
test.describe.configure({ mode: 'serial' });

const HERE = dirname(fileURLToPath(import.meta.url));
const SHOTS = process.env.SCENE_SHOTS_DIR || join(HERE, '..', '..', 'test-results', 'shots-org-pages');
const THEMES = ['light', 'dark'] as const;

type Person = { email: string; name: string; page: Page; id: number };

async function person(browser: Browser, name: string): Promise<Person> {
  const page = await (await browser.newContext({ extraHTTPHeaders: ADDRESS })).newPage();
  await page.setViewportSize({ width: 1440, height: 900 });
  const account = {
    email: `${name.toLowerCase().replace(/\W+/g, '-')}-${Date.now()}-${Math.random().toString(36).slice(2, 6)}@local.test`,
    name,
    password: 'Org-pages-2026-pass',
  };
  const made = await page.request.post('/api/auth/register', { data: account });
  expect(made.ok(), await made.text()).toBe(true);
  return { email: account.email, name, page, id: ((await made.json()) as { id: number }).id };
}

async function shots(page: Page, name: string) {
  for (const theme of THEMES) {
    await page.emulateMedia({ colorScheme: theme, reducedMotion: 'reduce' });
    await page.waitForTimeout(300);
    await page.screenshot({ path: join(SHOTS, `${name}-${theme}.png`), fullPage: true });
  }
}

/** The Studio admin's console page (its own sign-in). */
async function desk(browser: Browser) {
  const page = await (await browser.newContext({ extraHTTPHeaders: ADDRESS })).newPage();
  await page.setViewportSize({ width: 1440, height: 900 });
  const { email, password } = ACCOUNTS.admin;
  const login = await page.request.post(`${CONSOLE}/api/console/login`, { data: { email, password } });
  expect(login.ok(), await login.text()).toBe(true);
  return page;
}

const badge = (page: Page) => page.getByTestId('credit-badge').first();
const words = (units: number) => `${shownCredits(units)} ${creditWord(units)}`;

let owner: Person;
let manager: Person;
let creator: Person;
let viewer: Person;
let org: { ref: string; name: string };
let shared: { id: number; ref: string };
let ownerOnly: { id: number; ref: string };

test.beforeAll(() => mkdirSync(SHOTS, { recursive: true }));

test('fix 18: each role sees its organization pages, in the menu and from the server; Leave is in the switcher', async ({
  browser,
}) => {
  owner = await person(browser, 'Tara Owner');
  manager = await person(browser, 'Manu Manager');
  creator = await person(browser, 'Cleo Creator');
  viewer = await person(browser, 'Vera Viewer');
  org = (await (await owner.page.request.post('/api/orgs', { data: { name: 'Rox Pictures' } })).json()) as {
    ref: string;
    name: string;
  };
  for (const [who, role] of [
    [manager, 'manager'],
    [creator, 'member'],
    [viewer, 'viewer'],
  ] as const)
    runSql(
      'INSERT INTO organization_members (org_id, user_id, role, joined) SELECT id, %s, %s, now() FROM organizations WHERE ref = %s',
      [who.id, role, org.ref],
    );
  shared = (await (
    await owner.page.request.post('/api/projects', { data: { name: 'Harbour Lights', org: org.ref } })
  ).json()) as { id: number; ref: string };
  ownerOnly = (await (
    await owner.page.request.post('/api/projects', { data: { name: 'Owner only', org: org.ref } })
  ).json()) as { id: number; ref: string };
  const added = await owner.page.request.post(`/api/projects/${shared.id}/members`, {
    data: {
      people: [
        { email: manager.email, role: 'creator' },
        { email: creator.email, role: 'manager' },
        { email: viewer.email, role: 'viewer' },
      ],
    },
  });
  expect(added.ok(), await added.text()).toBe(true);
  const console_ = await desk(browser);
  const credited = await console_.request.post(`${CONSOLE}/api/admin/organizations/${org.ref}/credits`, {
    data: { amount: 5000, note: 'Playwright' },
  });
  expect(credited.ok(), await credited.text()).toBe(true);
  await console_.close();

  const table = {
    owner: ['Organization settings', 'Manage team', 'Analytics', 'Plan and credits'],
    manager: ['Manage team', 'Plan and credits'],
    creator: ['Plan and credits'],
    viewer: ['Plan and credits'],
  };
  const codes = {
    owner: [200, 200, 200],
    manager: [403, 200, 403],
    creator: [403, 403, 403],
    viewer: [403, 403, 403],
  };
  for (const [key, who] of Object.entries({ owner, manager, creator, viewer })) {
    const page = who.page;
    await page.goto('/settings/plan');
    const side = page.getByRole('navigation', { name: 'Settings' });
    const group = side.getByRole('group', { name: 'Organization' });
    await expect(group.getByRole('link')).toHaveText(table[key as keyof typeof table]);
    // straight to the server: Organization settings, Manage team, Analytics
    const seen = [];
    for (const path of ['', '/team', '/analytics'])
      seen.push((await page.request.get(`/api/orgs/${org.ref}${path}`)).status());
    expect(seen, key).toEqual(codes[key as keyof typeof codes]);
    // the account menu shows the same pages under the organization's card
    await page.getByRole('button', { name: 'Your account' }).click();
    const menu = page.getByRole('menu', { name: 'Account' });
    for (const label of ['Organization settings', 'Manage team', 'Analytics'])
      await expect(menu.getByRole('menuitem', { name: label }), `${key} ${label}`).toHaveCount(
        table[key as keyof typeof table].includes(label) ? 1 : 0,
      );
    await page.keyboard.press('Escape');
    // an address the role doesn't see says so (the server refuses its data anyway)
    if (key === 'creator') {
      await page.goto('/settings/team');
      await expect(page.getByTestId('org-page-refused')).toContainText("you don't see Manage team");
      await page.goto('/settings/organization');
      await expect(page.getByTestId('org-page-refused')).toBeVisible();
      await shots(page, 'creator-refused');
    }
  }
  // the Studio admin (not in Rox) sees every page from the server
  const admin = await (await browser.newContext({ extraHTTPHeaders: ADDRESS })).newPage();
  await signIn(admin, 'admin');
  for (const path of ['', '/team', '/analytics', '/credits'])
    expect((await admin.request.get(`/api/orgs/${org.ref}${path}`)).status(), path).toBe(200);
  await admin.close();

  // "Leave organization" in the switcher: the Creator has it, the Owner doesn't
  await creator.page.goto('/projects');
  await creator.page.getByTestId('org-chip').first().click();
  await expect(creator.page.getByRole('menuitem', { name: 'Leave organization' })).toBeVisible();
  await shots(creator.page, 'switcher-leave');
  await creator.page.keyboard.press('Escape');
  await owner.page.goto('/projects');
  await owner.page.getByTestId('org-chip').first().click();
  await expect(owner.page.getByRole('menuitem', { name: 'New organization' })).toBeVisible();
  await expect(owner.page.getByRole('menuitem', { name: 'Leave organization' })).toHaveCount(0);
  await owner.page.keyboard.press('Escape');
});

test('fix 1: the top bar shows what I may spend now; the balance is in the pop-up; a Viewer sees no number', async () => {
  const standing = async (p: Page) =>
    (await (await p.request.get(`/api/orgs/${org.ref}/credits`)).json()) as { balance: number };
  const { balance } = await standing(owner.page);
  // no limit: the balance
  await owner.page.goto('/projects');
  await expect(badge(owner.page)).toHaveText(new RegExp(`^${shownCredits(balance)}\\s*${creditWord(balance)}$`));
  // a daily limit under the balance: what is left today
  const day = Math.floor(balance / 5);
  const month = Math.floor(balance / 10);
  expect((await owner.page.request.put(`/api/orgs/${org.ref}/limits`, { data: { member_day: day } })).ok()).toBe(true);
  await creator.page.goto('/projects');
  await expect(badge(creator.page)).toContainText(`${words(day)} left today`);
  // a monthly limit lower still: what is left this month
  expect((await owner.page.request.put(`/api/orgs/${org.ref}/limits`, { data: { member_month: month } })).ok()).toBe(
    true,
  );
  await creator.page.reload();
  await expect(badge(creator.page)).toContainText(`${words(month)} left this month`);
  await badge(creator.page).click();
  const pop = creator.page.getByRole('dialog', { name: /Credits of Rox Pictures/ });
  await expect(pop.getByTestId('my-limit-day')).toBeVisible();
  await expect(pop.getByTestId('panel-balance')).toContainText(shownCredits(balance));
  await shots(creator.page, 'topbar-limits-popup');
  await creator.page.keyboard.press('Escape');
  // a Viewer: no number, only "Credits"
  await viewer.page.goto('/projects');
  await expect(badge(viewer.page)).toHaveText(/^\s*Credits\s*$/);
  // an empty balance: 0, for everyone
  runSql('UPDATE organizations SET credits = 0 WHERE ref = %s', [org.ref]);
  await creator.page.reload();
  await expect(badge(creator.page)).toContainText(words(0));
  runSql('UPDATE organizations SET credits = %s WHERE ref = %s', [balance, org.ref]);
  expect(
    (
      await owner.page.request.put(`/api/orgs/${org.ref}/limits`, { data: { member_day: null, member_month: null } })
    ).ok(),
  ).toBe(true);
});

test('fix 2 and 5: Organization settings and Manage team are two pages; each person spends in the whole organization', async () => {
  // Cleo spent in two projects today: Manage team shows one total for the organization
  for (const [project, amount] of [
    [shared.id, -300],
    [ownerOnly.id, -200],
  ])
    runSql(
      "INSERT INTO credit_events (user_id, amount, reason, created, org_id, project_id, top_id) SELECT %s, %s, 'generation', now(), id, %s, %s FROM organizations WHERE ref = %s",
      [creator.id, amount, project, project, org.ref],
    );
  const page = owner.page;
  await page.goto('/settings/organization');
  await expect(page.getByRole('heading', { level: 1, name: 'Rox Pictures' })).toBeVisible();
  await expect(page.getByTestId('org-balance')).toBeVisible();
  await expect(page.getByTestId('org-models')).toContainText(/ComfyUI models only|Both/);
  await expect(page.getByRole('list', { name: 'People in the organization' })).toHaveCount(0);
  await shots(page, 'organization-settings');
  // the old address of Manage team opens its page
  await page.goto('/settings/organization#people');
  await expect(page).toHaveURL(/\/settings\/team$/);
  await expect(page.getByRole('heading', { level: 1, name: 'Manage team' })).toBeVisible();
  await expect(page.getByTestId('add-people')).toHaveText(/Invite/);
  await expect(page.getByTestId('set-limits')).toBeVisible();
  const row = page.getByTestId('team-person').filter({ hasText: creator.email });
  await expect(row).toContainText(`Today ${shownCredits(500)}`);
  await expect(row).toContainText(`This month ${shownCredits(500)}`);
  await row.getByRole('button', { name: `Actions for ${creator.name}` }).click();
  for (const item of ['Set limit', 'Change role', 'Remove'])
    await expect(row.getByRole('menuitem', { name: item })).toBeVisible();
  await shots(page, 'manage-team-menu');
  await row.getByRole('menuitem', { name: 'Set limit' }).click();
  await expect(row.getByRole('form', { name: `Limits of ${creator.name}` })).toBeVisible();
  await row.getByRole('button', { name: 'Cancel' }).click();
  // a Manager: Change role and Remove for a Creator, never Set limit; nothing for the Owner
  const m = manager.page;
  await m.goto('/settings/team');
  const cleo = m.getByTestId('team-person').filter({ hasText: creator.email });
  await cleo.getByRole('button', { name: `Actions for ${creator.name}` }).click();
  await expect(cleo.getByRole('menuitem', { name: 'Change role' })).toBeVisible();
  await expect(cleo.getByRole('menuitem', { name: 'Remove' })).toBeVisible();
  await expect(cleo.getByRole('menuitem', { name: 'Set limit' })).toHaveCount(0);
  await m.keyboard.press('Escape');
  const tara = m.getByTestId('team-person').filter({ hasText: owner.email });
  await expect(tara.getByRole('button', { name: /^Actions for/ })).toHaveCount(0);
  // the Manager changes the Viewer to a Creator from the menu
  const vera = m.getByTestId('team-person').filter({ hasText: viewer.email });
  await vera.getByRole('button', { name: `Actions for ${viewer.name}` }).click();
  await vera.getByRole('menuitem', { name: 'Change role' }).click();
  await vera.getByLabel('Role of ' + viewer.name, { exact: true }).selectOption('member');
  await vera.getByRole('button', { name: 'Save' }).click();
  await expect(vera).toContainText('Creator');
  await shots(m, 'manage-team-manager');
  runSql("UPDATE organization_members SET role = 'viewer' WHERE user_id = %s", [viewer.id]);
});

test('fix 3: Analytics is the whole organization and by project, for the Owner; a Manager is refused', async () => {
  const page = owner.page;
  await page.goto('/settings/organization#usage');
  await expect(page).toHaveURL(/\/settings\/analytics$/);
  const table = page.getByRole('table', { name: 'By project' });
  await expect(table).toContainText('Harbour Lights');
  await expect(table).toContainText('Owner only');
  await shots(page, 'analytics');
  await manager.page.goto('/settings/analytics');
  await expect(manager.page.getByTestId('org-page-refused')).toContainText("you don't see Analytics");
  expect((await manager.page.request.get(`/api/orgs/${org.ref}/analytics`)).status()).toBe(403);
});

test('fix 4: a Manager sets module limits in their project, not in one they are not in; a Creator only sees them', async () => {
  const body = { modules: 'all', limit: 900 };
  expect((await manager.page.request.put(`/api/projects/${shared.id}/credit-limits`, { data: body })).status()).toBe(
    200,
  );
  expect((await manager.page.request.put(`/api/projects/${ownerOnly.id}/credit-limits`, { data: body })).status()).toBe(
    404,
  );
  expect((await creator.page.request.put(`/api/projects/${shared.id}/credit-limits`, { data: body })).status()).toBe(
    403,
  );
  expect((await viewer.page.request.put(`/api/projects/${shared.id}/credit-limits`, { data: body })).status()).toBe(
    403,
  );
  await manager.page.goto(`/analytics/${shared.ref}`);
  await expect(manager.page.getByRole('button', { name: 'Credit limits' })).toBeVisible({ timeout: 15_000 });
  await creator.page.goto(`/analytics/${shared.ref}`);
  await expect(creator.page.getByText('Project credit limit').first()).toBeVisible({ timeout: 15_000 });
  await expect(creator.page.getByRole('button', { name: 'Credit limits' })).toHaveCount(0);
});

test('fix 17: Studio accounts is gone from Studio; its invite links, two-step and last sign-in are in the console', async ({
  browser,
}) => {
  const admin = await (await browser.newContext({ extraHTTPHeaders: ADDRESS })).newPage();
  await admin.setViewportSize({ width: 1440, height: 900 });
  await signIn(admin, 'admin');
  await admin.goto('/projects');
  await admin.getByRole('button', { name: 'Your account' }).click();
  await expect(admin.getByRole('menuitem', { name: 'Studio accounts' })).toHaveCount(0);
  await expect(admin.getByRole('menuitem', { name: 'Admin console' })).toBeVisible();
  await admin.keyboard.press('Escape');
  expect((await admin.request.get('/api/team')).status()).toBe(404);
  await admin.close();

  const page = await desk(browser);
  const mine = olderProject(ACCOUNTS.admin.email, `Old film ${Date.now()}`);
  await page.goto(`${CONSOLE}/users`);
  const main = page.getByRole('main');
  await expect(
    main.getByRole('columnheader', { name: 'Two-step' }).or(main.getByText('Two-step').first()),
  ).toBeVisible();
  await expect(main.getByText('Last sign-in').first()).toBeVisible();
  const card = page.getByTestId('studio-invites');
  await expect(card).toBeVisible();
  const may = (await (await page.request.get(`${CONSOLE}/api/admin/team/invites`)).json()) as { may_change: boolean };
  if (!may.may_change) {
    // the test admin has no two-step sign-in: read only, as on the old page; the server makes the link once it is on
    await expect(card.getByRole('button', { name: 'Make invite links' })).toBeDisabled();
    runSql('UPDATE users SET mfa_enabled = 1 WHERE email = %s', [ACCOUNTS.admin.email]);
    await page.reload();
  }
  await card.getByRole('button', { name: 'Make invite links' }).click();
  const dialog = page.getByRole('dialog', { name: 'Make Studio invites' });
  const invited = `console-invite-${Date.now()}@local.test`;
  await dialog.getByLabel('Email address(es)').fill(invited);
  await dialog.getByLabel('Older project (optional)').selectOption(String(mine.id));
  await dialog.getByLabel('Role in it').selectOption('creator');
  await dialog.getByRole('button', { name: 'Make links' }).click();
  const links = page.getByRole('dialog', { name: 'Send these links' });
  const field = links.getByLabel('Invite link for ' + invited);
  await expect(field).toBeVisible();
  expect(await field.inputValue()).toMatch(/\/join#.{30,}/);
  await shots(page, 'console-studio-invites-link');
  await links.getByRole('button', { name: 'Done' }).click();
  const invitedRow = card.getByRole('row').filter({ hasText: invited });
  await expect(invitedRow).toBeVisible();
  await shots(page, 'console-studio-invites');
  // New link: the old one ends; the new one is shown once
  await invitedRow.getByRole('button', { name: 'New link' }).click();
  const renewed = page.getByRole('dialog', { name: 'New link' });
  const link = await renewed.getByLabel('Invite link for ' + invited).inputValue();
  expect(link).toMatch(/\/join#.{30,}/);
  await renewed.getByRole('button', { name: 'Done' }).click();
  // they join with it in another browser and land in the project with the role (as the old page's invite did)
  const other = await (await browser.newContext({ extraHTTPHeaders: ADDRESS })).newPage();
  await other.goto(new URL(link).pathname + new URL(link).hash);
  await expect(other.getByRole('heading', { name: /invited you to Scene.ai Studio/ })).toBeVisible();
  await other.getByLabel('Name').fill('Console invited');
  await other.getByLabel('Password').fill('Console-invited-2026');
  await other.getByRole('button', { name: 'Join' }).click();
  await expect(other.getByRole('heading', { name: "You're in" })).toBeVisible();
  const joined = (await (await other.request.get('/api/projects')).json()) as {
    projects: { id: number; role: string }[];
  };
  expect(joined.projects.find((p) => p.id === mine.id)?.role).toBe('creator');
  await other.close();
  // Revoke: another invite's link stops working
  await card.getByRole('button', { name: 'Make invite links' }).click();
  const gone = `console-revoke-${Date.now()}@local.test`;
  await page.getByRole('dialog', { name: 'Make Studio invites' }).getByLabel('Email address(es)').fill(gone);
  await page.getByRole('dialog', { name: 'Make Studio invites' }).getByRole('button', { name: 'Make links' }).click();
  await page.getByRole('dialog', { name: 'Send these links' }).getByRole('button', { name: 'Done' }).click();
  await card.getByRole('button', { name: 'Revoke the invite to ' + gone }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'OK' }).click();
  await expect(card.getByRole('row').filter({ hasText: gone })).toHaveCount(0);
  await page.reload();
  await expect(card.getByRole('row').filter({ hasText: invited })).toHaveCount(0); // used: no longer open
  runSql('UPDATE users SET mfa_enabled = 0 WHERE email = %s', [ACCOUNTS.admin.email]);
  await page.close();
});
