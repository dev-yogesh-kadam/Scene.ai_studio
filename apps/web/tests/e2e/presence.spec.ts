// Who's here (Part 5 of the sharing work): two people open one project's canvas and see each other; one leaves and the
// other sees it without a reload.

import { expect, test } from '@playwright/test';
import { ACCOUNTS } from './accounts';
import { joinOrgOf } from './db';
import { project } from './seed';
import { signIn } from './signin';

const ADDRESS = { 'cf-connecting-ip': `203.0.113.${1 + Math.floor(Math.random() * 250)}` };
test.use({ extraHTTPHeaders: ADDRESS });

test('two browsers on one canvas see each other, and a leaving one goes', async ({ browser }) => {
  const ownerPage = await (await browser.newContext({ extraHTTPHeaders: ADDRESS })).newPage();
  await signIn(ownerPage, 'admin');
  const place = await project(ownerPage, `Presence ${Date.now()}`);
  const other = await (await browser.newContext({ extraHTTPHeaders: ADDRESS })).newPage();
  const account = { email: `here-${Date.now()}@local.test`, name: 'Here Person', password: 'Here-person-2026-pass' };
  expect((await other.request.post('/api/auth/register', { data: account })).ok()).toBe(true);
  // a Member of the owner's organization (since 0039 someone outside it is a guest there: a Viewer at most)
  joinOrgOf(ACCOUNTS.admin.email, account.email);
  await ownerPage.request.post(`/api/projects/${place.id}/members`, {
    data: { people: [{ email: account.email, role: 'creator' }] },
  });

  await ownerPage.goto(`/canvas/${place.ref}`);
  await expect(ownerPage.getByRole('button', { name: 'Only you are here' })).toBeVisible({ timeout: 20_000 });
  await other.goto(`/canvas/${place.ref}`);
  await expect(ownerPage.getByRole('button', { name: '2 people are here' })).toBeVisible({ timeout: 15_000 });
  await expect(other.getByRole('button', { name: '2 people are here' })).toBeVisible({ timeout: 15_000 });

  await ownerPage.getByRole('button', { name: '2 people are here' }).click();
  const panel = ownerPage.getByRole('dialog', { name: 'Who is here' });
  await expect(panel.getByText('Here Person')).toBeVisible();
  await expect(panel.getByLabel('Role of Here Person')).toHaveValue('creator');
  await expect(panel.getByRole('button', { name: 'Add people' })).toBeVisible();
  await ownerPage.keyboard.press('Escape');

  await other.close();
  await expect(ownerPage.getByRole('button', { name: 'Only you are here' })).toBeVisible({ timeout: 15_000 });
});
