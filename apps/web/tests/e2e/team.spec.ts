// Invites and Manage team (Part 4 of the sharing work): an admin invites someone to a project, they join in a second
// browser and land in it with the role; a member can't open the page.

import { expect, test, type Browser } from '@playwright/test';
import { CONSOLE } from '../../playwright.config';
import { ACCOUNTS } from './accounts';
import { olderProject } from './db';
import { totp } from './totp';

const ADDRESS = { 'cf-connecting-ip': `203.0.113.${1 + Math.floor(Math.random() * 250)}` };
test.use({ extraHTTPHeaders: ADDRESS });

/** A new admin with two-step sign-in on, signed in on a page of their own (made admin in the test studio's console). */
async function teamAdmin(browser: Browser) {
  const page = await (await browser.newContext({ extraHTTPHeaders: ADDRESS })).newPage();
  const account = {
    email: `team-admin-${Date.now()}@local.test`,
    name: 'Team admin',
    password: 'Team-admin-2026-pass',
  };
  expect((await page.request.post('/api/auth/register', { data: account })).ok()).toBe(true);
  const console_ = await browser.newContext({ extraHTTPHeaders: ADDRESS });
  const login = await console_.request.post(`${CONSOLE}/api/console/login`, {
    data: { email: ACCOUNTS.admin.email, password: ACCOUNTS.admin.password },
  });
  expect(login.ok(), await login.text()).toBe(true);
  const users = (await (await console_.request.get(`${CONSOLE}/api/admin/users?q=${account.email}`)).json()) as {
    users: { id: number }[];
  };
  const made = await console_.request.put(`${CONSOLE}/api/admin/users/${users.users[0].id}`, {
    data: { role: 'admin' },
  });
  expect(made.ok(), await made.text()).toBe(true);
  await console_.close();
  const setup = await page.request.post('/api/auth/mfa/setup', { data: { password: account.password } });
  const { secret } = (await setup.json()) as { secret: string };
  expect((await page.request.post('/api/auth/mfa/enable', { data: { code: totp(secret) } })).ok()).toBe(true);
  return { page, ...account };
}

test('an admin invites someone to a project; they join in another browser and land in it with the role', async ({
  browser,
}) => {
  const admin = await teamAdmin(browser);
  // an older project (no organization): a Studio invite adds people to it with their role, as before (in an
  // organization's project someone outside it is a guest, a viewer at most: orgs.spec.ts)
  const place = olderProject(admin.email, `Team project ${Date.now()}`);
  const invited = `invited-${Date.now()}@local.test`;

  await admin.page.goto('/settings/team');
  await expect(admin.page.getByRole('heading', { level: 1, name: 'Studio accounts' })).toBeVisible();
  await admin.page.getByRole('button', { name: 'Invite' }).click();
  const dialog = admin.page.getByRole('dialog', { name: 'Invite to Studio' });
  await dialog.getByLabel('Email address(es)').fill(invited);
  await expect(dialog.getByLabel('Starting credits')).toHaveCount(0); // an invite gives no credits since Task 5
  await dialog.getByLabel('Project (optional)').selectOption(String(place.id));
  await dialog.getByLabel('Role').selectOption('creator');
  await dialog.getByRole('button', { name: 'Make links' }).click();
  const field = dialog.getByLabel('Invite link for ' + invited);
  await expect(field).toBeVisible();
  const link = await field.inputValue();
  expect(link).toMatch(/\/join#.{30,}/);
  await dialog.getByRole('button', { name: 'Done' }).click();
  await expect(admin.page.getByRole('cell', { name: invited })).toBeVisible(); // an open invite

  const other = await (await browser.newContext({ extraHTTPHeaders: ADDRESS })).newPage();
  await other.goto(new URL(link).pathname + new URL(link).hash);
  expect(new URL(other.url()).hash).toBe(''); // the token is out of the address bar
  await expect(other.getByRole('heading', { name: /invited you to Scene.ai Studio/ })).toBeVisible();
  await other.getByLabel('Name').fill('Invited person');
  await other.getByLabel('Password').fill('Invited-person-2026');
  await other.getByRole('button', { name: 'Join' }).click();
  await expect(other.getByRole('heading', { name: "You're in" })).toBeVisible();
  await expect(other.getByText(/Added to .* as Creator/)).toBeVisible();
  const me = (await (await other.request.get('/api/auth/me')).json()) as { credits: number; role: string };
  expect(me).toMatchObject({ credits: 0, role: 'user' }); // no credits of their own (Task 5)
  const mine = (await (await other.request.get('/api/projects')).json()) as {
    projects: { id: number; role: string }[];
  };
  expect(mine.projects.find((p) => p.id === place.id)?.role).toBe('creator');
  await other.goto(`/canvas/${place.ref}`);
  await expect(other.getByRole('button', { name: /^Share/ })).toBeVisible({ timeout: 20_000 });

  await admin.page.reload();
  await admin.page.getByLabel('Search members').fill('invited-');
  await expect(admin.page.getByText(invited).first()).toBeVisible();

  // a member who types the address gets what any unknown address gets
  await other.goto('/settings/team');
  await expect(other).toHaveURL(/\/home$/); // where signing in lands (Task 25)
  expect((await other.request.get('/api/team')).status()).toBe(404);
});
