// Organizations (Task 4): someone with none sees the organization screen and makes one; the Owner invites a person,
// who joins in a second browser; the switcher changes what Projects shows, and a link to a project elsewhere switches
// it; an older project is moved into an organization; a person whose canvas is open is removed and loses it. Pictures
// of each new page and window, wide and at phone width, light and dark, with made-up people, go to SCENE_SHOTS_DIR
// (else test-results/shots-orgs). Seeded by uploads only (no models).

import { mkdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { expect, test, type Browser, type Page } from '@playwright/test';
import { runSql } from './db';
import { watch } from './watch';

const ADDRESS = { 'cf-connecting-ip': `198.51.100.${1 + Math.floor(Math.random() * 250)}` };
test.use({ extraHTTPHeaders: ADDRESS });
test.describe.configure({ mode: 'serial' });

const HERE = dirname(fileURLToPath(import.meta.url));
const SHOTS = process.env.SCENE_SHOTS_DIR || join(HERE, '..', '..', 'test-results', 'shots-orgs');
const SIZES = { wide: { width: 1440, height: 900 }, phone: { width: 390, height: 844 } };
const THEMES = ['light', 'dark'] as const;
const PNG = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==',
  'base64',
);

type Person = { email: string; name: string; password: string; page: Page };

/** A new made-up person with an account and no organization, signed in on a browser of their own. */
async function person(browser: Browser, name: string): Promise<Person> {
  const page = await (await browser.newContext({ extraHTTPHeaders: ADDRESS })).newPage();
  const account = {
    email: `${name.toLowerCase().replace(/\W+/g, '-')}-${Date.now()}-${Math.random().toString(36).slice(2, 6)}@local.test`,
    name,
    password: 'Org-person-2026-pass',
  };
  const made = await page.request.post('/api/auth/register', { data: account });
  expect(made.ok(), await made.text()).toBe(true);
  return { ...account, page };
}

/** Draws `name` four times (wide and phone, light and dark) and saves each picture. */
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

async function openAccountMenu(page: Page) {
  await page.locator('[aria-haspopup="menu"]').filter({ hasText: 'your account' }).click();
  return page.getByRole('menu', { name: 'Account' });
}

let owner: Person;
let member: Person;
let org: { ref: string; name: string };
let film: { id: number; ref: string };

test.beforeAll(() => mkdirSync(SHOTS, { recursive: true }));

test('someone with no organization sees the organization screen, and makes one', async ({ browser }) => {
  owner = await person(browser, 'Mira Owner');
  const page = owner.page;
  for (const path of ['/home', '/projects', '/create']) {
    await page.goto(path);
    await expect(page.getByTestId('no-org')).toBeVisible();
    await expect(page.getByRole('button', { name: 'Create an organization' })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Join with an invite link' })).toBeVisible();
  }
  await page.goto('/settings'); // settings still open
  await expect(page.getByRole('heading', { level: 1, name: 'Settings' })).toBeVisible();
  await page.goto('/home');
  await shots(page, 'no-organization', async () => {
    await page.goto('/home');
    await expect(page.getByTestId('no-org')).toBeVisible();
  });
  await page.goto('/home');
  await page.getByRole('button', { name: 'Create an organization' }).click();
  await expect(page.getByRole('heading', { name: 'New organization' })).toBeVisible();
  await page.getByLabel('Name', { exact: true }).fill('Harbour Films');
  await shots(page, 'new-organization-dialog', async () => {
    await expect(page.getByRole('heading', { name: 'New organization' })).toBeVisible();
  });
  await page.getByRole('button', { name: 'Create organization', exact: true }).click();
  // Changed on purpose in Task 25: a new organization goes to Home, where First Steps greets the person in it
  await expect(page).toHaveURL(/\/home$/);
  await expect(page.getByText('Welcome to Harbour Films, Mira')).toBeVisible();
  await expect(page.getByTestId('org-chip')).toHaveText(/Harbour Films/);
  org = ((await (await page.request.get('/api/orgs')).json()) as { orgs: { ref: string; name: string }[] }).orgs[0];
  const made = await page.request.post('/api/projects', { data: { name: 'Lighthouse', org: org.ref } });
  film = (await made.json()) as { id: number; ref: string };
  const up = await page.request.post('/api/library/upload', {
    multipart: { file: { name: 'still.png', mimeType: 'image/png', buffer: PNG }, project_id: String(film.id) },
  });
  expect(up.ok()).toBe(true);
});

test('the Owner invites someone, who joins in another browser', async ({ browser }) => {
  const page = owner.page;
  member = await person(browser, 'Theo Member');
  await page.goto('/settings/team'); // invite links are Manage team's (Task 35)
  await expect(page.getByRole('heading', { level: 1, name: 'Manage team' })).toBeVisible();
  await page.getByLabel('Emails').fill(member.email);
  await page.getByLabel('Also to a project (optional)').selectOption(String(film.id));
  await page.getByRole('button', { name: 'Make invite links' }).click();
  const field = page.getByLabel('Invite link for ' + member.email);
  await expect(field).toBeVisible();
  const link = await field.inputValue();
  expect(link).toMatch(/\/join#.{30,}/);
  await shots(page, 'organization-settings', async () => {
    await page.goto('/settings/team');
    await expect(page.getByRole('heading', { level: 2, name: 'People' })).toBeVisible();
  });

  const other = member.page;
  await other.goto(new URL(link).pathname + new URL(link).hash);
  await expect(other.getByRole('heading', { name: /invited you to Harbour Films/ })).toBeVisible();
  await expect(other.getByText(/You will join/)).toBeVisible();
  await shots(other, 'join-organization', async () => {
    await other.goto(new URL(link).pathname + new URL(link).hash);
    await expect(other.getByRole('button', { name: 'Accept invite' })).toBeVisible();
  });
  await other.getByRole('button', { name: 'Accept invite' }).click();
  await expect(other.getByRole('heading', { name: "You're in" })).toBeVisible();
  const mine = (await (await other.request.get('/api/orgs')).json()) as { orgs: { ref: string; role: string }[] };
  expect(mine.orgs.map((o) => [o.ref, o.role])).toEqual([[org.ref, 'member']]);
  const me = (await (await other.request.get('/api/auth/me')).json()) as { credits: number };
  expect(me.credits).toBeGreaterThanOrEqual(0);
});

test('the switcher changes what Projects shows, and a link to a project elsewhere switches it', async () => {
  const other = member.page;
  const second = await other.request.post('/api/orgs', { data: { name: 'Theo Studio' } });
  const theirs = (await second.json()) as { ref: string };
  await other.request.post('/api/projects', { data: { name: 'Night market', org: theirs.ref } });
  await other.goto('/projects');
  // the organization joined is shown (the invite switched to it)
  await expect(other.getByRole('heading', { level: 1, name: 'Harbour Films' })).toBeVisible();
  await expect(other.getByText('Lighthouse')).toBeVisible();
  // Changed on purpose in Task 29 (Fix 6): the account menu shows the organization as a card; its switch button lists
  // them all, and choosing one goes to All projects
  await shots(other, 'switcher', async () => {
    await other.goto('/projects');
    await (await openAccountMenu(other)).getByRole('menuitem', { name: 'Switch organization' }).click();
    await expect(other.getByRole('menuitemradio', { name: /Theo Studio/ })).toBeVisible();
  });
  await other.goto('/home');
  await (await openAccountMenu(other)).getByRole('menuitem', { name: 'Switch organization' }).click();
  await other.getByRole('menuitemradio', { name: /Theo Studio/ }).click();
  await expect(other).toHaveURL(/\/projects$/);
  await expect(other.getByRole('heading', { level: 1, name: 'Theo Studio' })).toBeVisible();
  await expect(other.getByText('Night market')).toBeVisible();
  await expect(other.getByText('Lighthouse')).toBeHidden();
  // a link to Harbour's project opens it and switches the display
  await other.goto(`/canvas/${film.ref}`);
  await expect(other.getByTestId('org-chip')).toHaveText(/Harbour Films/, { timeout: 20_000 });
});

test('the Owner opens the project to the organization, and moves an older project into it', async () => {
  const page = owner.page;
  const opened = await page.request.put(`/api/projects/${film.id}/org-open`, { data: { role: 'viewer' } });
  expect(opened.ok(), await opened.text()).toBe(true);
  const me = (await (await page.request.get('/api/auth/me')).json()) as { id: number };
  const ref = 'PRJ' + Math.random().toString(36).slice(2, 15).padEnd(13, 'x').slice(0, 13);
  const rows = runSql(
    "INSERT INTO projects (user_id, name, created, canvas_name, ref) VALUES (%s, 'Old harbour reel', now(), 'Module 1', %s) RETURNING id",
    [me.id, ref],
  );
  const older = Number(rows[0][0]);
  await page.goto(`/project/${ref}`);
  await expect(page.getByTestId('older-notice')).toContainText(
    'Move this project to an organization to keep creating.',
  );
  await page.getByRole('button', { name: 'Move to an organization' }).click();
  await expect(page.getByRole('button', { name: 'Move project' })).toBeEnabled();
  await shots(page, 'move-project-dialog', async () => {
    await expect(page.getByRole('button', { name: 'Move project' })).toBeEnabled();
  });
  await page.getByRole('button', { name: 'Move project' }).click();
  await expect(page.getByTestId('older-notice')).toBeHidden({ timeout: 20_000 });
  const moved = (await (await page.request.get(`/api/projects/${older}`)).json()) as {
    project: { org: { ref: string } | null };
  };
  expect(moved.project.org?.ref).toBe(org.ref);
});

test('someone removed while their canvas is open loses it', async () => {
  const other = member.page;
  await other.goto(`/canvas/${film.ref}`);
  await expect(other.getByRole('button', { name: /^Share/ })).toBeVisible({ timeout: 20_000 });
  const page = owner.page;
  const memberId = (
    (await (await page.request.get(`/api/orgs/${org.ref}`)).json()) as { people: { user_id: number; email: string }[] }
  ).people.find((p) => p.email === member.email)!.user_id;
  const removed = await page.request.delete(`/api/orgs/${org.ref}/members/${memberId}`);
  expect(removed.ok(), await removed.text()).toBe(true);
  expect((await other.request.get(`/api/projects/${film.id}`)).status()).toBe(404);
  await other.reload();
  await expect(other.getByRole('heading', { level: 1, name: 'Access required' })).toBeVisible({ timeout: 20_000 });
  const orgs = (await (await other.request.get('/api/orgs')).json()) as { orgs: { ref: string }[] };
  expect(orgs.orgs.map((o) => o.ref)).not.toContain(org.ref);
});
