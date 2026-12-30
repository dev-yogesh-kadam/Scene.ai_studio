// Roles in an organization (Task 32): the Owner adds people by email with a role in one dialog (an account: added at
// once; no account: an invite link); the person added sees it in their own window without signing in again; the Owner
// makes a Creator a Viewer and their open page changes at once. Pictures of the people list, the Add people dialog
// with each result, and All projects and one project as Studio admin, Owner, Manager, Creator and Viewer, light and
// dark, go to SCENE_SHOTS_DIR (else test-results/shots-org-roles). Made-up people only; no models.

import { mkdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { expect, test, type Browser, type Page } from '@playwright/test';
import { signIn } from './signin';

const ADDRESS = { 'cf-connecting-ip': `198.51.100.${1 + Math.floor(Math.random() * 250)}` };
test.use({ extraHTTPHeaders: ADDRESS });
test.describe.configure({ mode: 'serial' });

const HERE = dirname(fileURLToPath(import.meta.url));
const SHOTS = process.env.SCENE_SHOTS_DIR || join(HERE, '..', '..', 'test-results', 'shots-org-roles');
const THEMES = ['light', 'dark'] as const;

type Person = { email: string; name: string; password: string; page: Page };

async function person(browser: Browser, name: string): Promise<Person> {
  const page = await (await browser.newContext({ extraHTTPHeaders: ADDRESS })).newPage();
  await page.setViewportSize({ width: 1440, height: 900 });
  const account = {
    email: `${name.toLowerCase().replace(/\W+/g, '-')}-${Date.now()}-${Math.random().toString(36).slice(2, 6)}@local.test`,
    name,
    password: 'Org-person-2026-pass',
  };
  const made = await page.request.post('/api/auth/register', { data: account });
  expect(made.ok(), await made.text()).toBe(true);
  return { ...account, page };
}

/** The picture `name`, in light and dark. */
async function shots(page: Page, name: string, draw?: () => Promise<void>) {
  for (const theme of THEMES) {
    await page.emulateMedia({ colorScheme: theme, reducedMotion: 'reduce' });
    if (draw) await draw();
    await page.waitForTimeout(300);
    await page.screenshot({ path: join(SHOTS, `${name}-${theme}.png`) });
  }
}

let owner: Person;
let manager: Person;
let creator: Person;
let viewer: Person;
let org: { ref: string; name: string };
let film: { id: number; ref: string };

test.beforeAll(() => mkdirSync(SHOTS, { recursive: true }));

test('the Owner adds people by email with a role, and each sees it in their own window', async ({ browser }) => {
  owner = await person(browser, 'Rhea Owner');
  manager = await person(browser, 'Milo Manager');
  creator = await person(browser, 'Cora Creator');
  viewer = await person(browser, 'Vik Viewer');
  const made = await owner.page.request.post('/api/orgs', { data: { name: 'Lantern Pictures' } });
  expect(made.ok()).toBe(true);
  org = (await made.json()) as { ref: string; name: string };
  const answer = await owner.page.request.post('/api/projects', { data: { name: 'Night Ferry', org: org.ref } });
  film = (await answer.json()) as { id: number; ref: string };
  await owner.page.request.post('/api/projects', { data: { name: 'Owner only', org: org.ref } });

  // the Creator waits on Home, in no organization yet
  await creator.page.goto('/home');
  await expect(creator.page.getByTestId('no-org')).toBeVisible();

  const page = owner.page;
  await page.goto('/settings/team'); // Manage team (Task 35): Invite is Add people
  await page.getByTestId('add-people').click();
  const dialog = page.getByRole('dialog', { name: 'Add people to Lantern Pictures' });
  await expect(dialog).toBeVisible();
  const box = dialog.getByLabel('Email address(es)');
  await box.fill(`${manager.email} ${creator.email} ${viewer.email} newcomer-${Date.now()}@local.test`);
  await box.press('Enter');
  await dialog.getByLabel('Role of ' + manager.email).selectOption('manager');
  await dialog.getByLabel('Role of ' + viewer.email).selectOption('viewer');
  await dialog.locator('select').filter({ hasText: 'No project' }).selectOption({ label: 'Night Ferry' });
  await shots(page, 'add-people-dialog');
  await dialog.getByRole('button', { name: /^Add/ }).click();
  const results = dialog.getByTestId('add-results');
  await expect(results).toContainText('Added as Manager');
  await expect(results).toContainText('Added as Creator');
  await expect(results).toContainText('Added as Viewer');
  await expect(results).toContainText('No account yet: send this link');
  await expect(results).toContainText('Cora Creator');
  await expect(dialog.getByRole('button', { name: 'Undo' })).toHaveCount(3);
  await shots(page, 'add-people-results');
  // pressed again for someone in it: "Already in this organization", their role unchanged
  await box.fill(creator.email);
  await box.press('Enter');
  await dialog.getByRole('button', { name: /^Add/ }).click();
  await expect(results).toContainText('Already in this organization');
  await dialog.getByRole('button', { name: 'Done' }).click();

  // the Creator's own window: told, and the organization and its project appear without signing in again
  await expect(
    creator.page.getByRole('dialog').filter({ hasText: 'added you to Lantern Pictures as Creator' }),
  ).toBeVisible({
    timeout: 20_000,
  });
  await creator.page.getByRole('dialog').getByRole('button').last().click();
  await creator.page.goto('/projects');
  await expect(creator.page.getByText('Night Ferry')).toBeVisible();
  await expect(creator.page.getByText('Owner only')).toHaveCount(0);

  await page.goto('/settings/organization#people');
  await expect(page.getByRole('list', { name: 'People in the organization' })).toContainText('Vik Viewer');
  await shots(page, 'people-list');
  // handing over is in Organization settings (Task 35)
  await page.goto('/settings/organization');
  // handing over: the question says first that the old Owner then sees only the projects they made or are added to
  await page.getByLabel('Hand the organization over to').selectOption({ label: `Milo Manager (${manager.email})` });
  await page.getByRole('button', { name: 'Hand over' }).click();
  const ask = page.getByRole('dialog', { name: 'Make Milo Manager the Owner?' });
  await expect(ask).toContainText('you become a Manager: you will only see the projects you made or are added to.');
  await shots(page, 'hand-over-question');
  await ask.getByRole('button', { name: 'Cancel' }).click();
});

test('a Creator made a Viewer sees their open page change at once', async () => {
  const page = creator.page;
  await page.goto('/projects');
  await expect(page.getByRole('button', { name: 'New project' })).toBeVisible();
  const me = (await (await page.request.get('/api/auth/me')).json()) as { id: number };
  const changed = await owner.page.request.put(`/api/orgs/${org.ref}/members/${me.id}`, { data: { role: 'viewer' } });
  expect(changed.ok(), await changed.text()).toBe(true);
  await expect(page.getByTestId('view-only')).toContainText('You can view projects in Lantern Pictures', {
    timeout: 20_000,
  });
  await expect(page.getByRole('button', { name: 'New project' })).toHaveCount(0);
  // and the server refuses whatever the page might still send
  const refused = await page.request.post('/api/projects', { data: { name: 'Sneaky', org: org.ref } });
  expect(refused.status()).toBe(403);
  // back to Creator for the pictures that follow
  await owner.page.request.put(`/api/orgs/${org.ref}/members/${me.id}`, { data: { role: 'member' } });
});

for (const [who, label] of [
  ['owner', 'Owner'],
  ['manager', 'Manager'],
  ['creator', 'Creator'],
  ['viewer', 'Viewer'],
] as const)
  test(`All projects and one project as ${label}`, async () => {
    const page = { owner, manager, creator, viewer }[who].page;
    await page.goto('/projects');
    await expect(page.getByText('Night Ferry')).toBeVisible({ timeout: 20_000 });
    if (who === 'owner') await expect(page.getByText('Owner only')).toBeVisible();
    else await expect(page.getByText('Owner only')).toHaveCount(0);
    await shots(page, `all-projects-${who}`);
    await page.goto(`/project/${film.ref}`);
    await expect(page.getByRole('heading', { name: 'Night Ferry' }).first()).toBeVisible();
    await shots(page, `project-${who}`);
  });

test('All projects and one project as Studio admin, from All organizations', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await signIn(page, 'admin');
  await page.goto('/projects');
  await page.getByTestId('org-chip').first().click();
  await page.getByRole('menuitem', { name: 'All organizations' }).click();
  await page.getByLabel('Search all organizations').fill('Lantern');
  await page
    .getByTestId('all-orgs')
    .getByRole('menuitem', { name: /Lantern Pictures/ })
    .click();
  await expect(page.getByText('Owner only')).toBeVisible({ timeout: 20_000 });
  await expect(page.getByText('Night Ferry')).toBeVisible();
  await expect(page.getByTestId('studio-admin-mark')).toBeVisible();
  await shots(page, 'all-projects-studio-admin');
  await page.goto(`/project/${film.ref}`);
  await expect(page.getByRole('heading', { name: 'Night Ferry' }).first()).toBeVisible();
  await shots(page, 'project-studio-admin');
  await page.goto('/settings/organization');
  await expect(page.getByTestId('studio-admin-mark')).toHaveText('You are here as Studio admin');
  await shots(page, 'organization-studio-admin');
});
