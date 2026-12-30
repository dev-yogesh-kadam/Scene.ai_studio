// Links to a canvas, sent to someone (Part 1 of the sharing work): an account first, then the canvas for someone in the
// project, or Access required for anyone else, who sees it open by itself once they are added.

import { expect, test, type Browser, type Page } from '@playwright/test';
import { CONSOLE } from '../../playwright.config';
import { ACCOUNTS } from './accounts';
import { addGuest } from './db';
import { orgOf, project } from './seed';
import { signIn } from './signin';
import { totp } from './totp';
import { watch } from './watch';

// This file makes and signs in several made-up people. Its requests say they come from an address of their own
// (a documentation address, as the tunnel would say it), so they don't use up the other tests' sign-in limits.
const ADDRESS = { 'cf-connecting-ip': `203.0.113.${1 + Math.floor(Math.random() * 250)}` };
test.use({ extraHTTPHeaders: ADDRESS });

type Place = { top: { id: number; ref: string }; module: { id: number; ref: string; name: string }; path: string };
let place: Place;

/** A new made-up person with an account, signed in on this page. */
async function someone(page: Page, name = 'Link person') {
  const account = {
    email: `link-${Date.now()}-${Math.random().toString(36).slice(2, 6)}@local.test`,
    name,
    password: 'Link-person-2026-pass',
  };
  const made = await page.request.post('/api/auth/register', { data: account });
  expect(made.ok(), await made.text()).toBe(true);
  return account;
}

async function owner(browser: Browser) {
  const page = await (await browser.newContext({ extraHTTPHeaders: ADDRESS })).newPage();
  await signIn(page, 'admin');
  return page;
}

async function addTo(_ownerPage: Page, email: string, role = 'viewer') {
  // added from outside before Task 33 (part 4): a guest keeps the place; a project's Add now takes only its organization's people
  addGuest(place.top.id, email, role);
}

/** Someone outside the organization added to it and to the project in one step (Task 33, part 4: a project's Add
 *  takes only its organization's people), as the share window's Add to organization does: they are told live. */
async function addToOrgAndProject(ownerPage: Page, email: string, role = 'viewer') {
  const org = await orgOf(ownerPage);
  const added = await ownerPage.request.post(`/api/orgs/${org.ref}/people`, {
    data: { people: [{ email, role: 'viewer' }], project_id: place.top.id, project_role: role },
  });
  expect(added.ok(), await added.text()).toBe(true);
  const result = ((await added.json()) as { results: { result: string; project?: { added: boolean } }[] }).results[0];
  expect(result.result === 'added' && result.project?.added).toBe(true);
}

/** The sign-in form on the page, filled and sent. */
async function signInWithForm(page: Page, email: string, password: string) {
  await page.getByPlaceholder('you@company.com').fill(email);
  await page.getByPlaceholder('Your password').fill(password);
  await page.getByRole('button', { name: 'Sign in', exact: true }).click();
}

/** Sign-up open or closed, as an admin sets it in the console (the test studio's own). */
async function setSignup(browser: Browser, open: boolean) {
  const context = await browser.newContext({ extraHTTPHeaders: ADDRESS });
  const login = await context.request.post(`${CONSOLE}/api/console/login`, {
    data: { email: ACCOUNTS.admin.email, password: ACCOUNTS.admin.password },
  });
  expect(login.ok(), await login.text()).toBe(true);
  const set = await context.request.put(`${CONSOLE}/api/admin/settings`, { data: { allow_signup: open } });
  expect(set.ok(), await set.text()).toBe(true);
  await context.close();
}

const canvasOpen = (page: Page) =>
  expect(page.getByText(place.module.name, { exact: true }).first()).toBeVisible({ timeout: 20_000 });
const accessRequired = (page: Page) =>
  expect(page.getByRole('heading', { level: 1, name: 'Access required' })).toBeVisible({ timeout: 20_000 });

test.beforeAll(async ({ browser }) => {
  const page = await owner(browser);
  const top = await project(page, `Link test ${Date.now()}`);
  const made = await page.request.post('/api/projects', { data: { name: 'Episode link', parent_id: top.id } });
  expect(made.ok()).toBe(true);
  const module = { ...((await made.json()) as { id: number; ref: string }), name: 'Episode link' };
  place = { top, module, path: `/canvas/${top.ref}/module/${module.ref}` };
  await page.context().close();
});

test('a member opens a link and sees the canvas at its module', async ({ browser, page }) => {
  const problems = watch(page);
  const person = await someone(page);
  const ownerPage = await owner(browser);
  await addTo(ownerPage, person.email);
  await page.goto(place.path);
  await canvasOpen(page);
  expect(new URL(page.url()).pathname).toBe(place.path);
  expect(problems).toEqual([]);
});

test('signed out, signing in comes back to the same canvas', async ({ browser, page }) => {
  const person = await someone(page);
  const ownerPage = await owner(browser);
  await addTo(ownerPage, person.email, 'creator');
  await page.context().clearCookies();
  await page.goto(place.path + '?agent=AGTabcdefghijklm');
  await expect(page.getByText('Sign in to open the shared canvas.')).toBeVisible();
  await page.getByPlaceholder('you@company.com').fill(person.email);
  await page.getByPlaceholder('Your password').fill('wrong password here');
  await page.getByRole('button', { name: 'Sign in', exact: true }).click();
  await expect(page.locator('.error.notice')).not.toBeEmpty(); // a failure first
  await signInWithForm(page, person.email, person.password);
  await canvasOpen(page);
  expect(new URL(page.url()).pathname).toBe(place.path);
});

test('signed out, creating an account comes back to the link, where access is required', async ({ page }) => {
  await page.goto(place.path);
  await page.getByRole('button', { name: 'Create an account' }).click();
  await page.getByPlaceholder('Your name').fill('New link person');
  await page.getByPlaceholder('you@company.com').fill(`link-new-${Date.now()}@local.test`);
  await page.getByPlaceholder('At least 8 characters').fill('Link-person-2026-pass');
  await page.getByRole('button', { name: 'Create account' }).click();
  await accessRequired(page);
  expect(new URL(page.url()).pathname).toBe(place.path);
  await expect(page.getByText(place.module.name, { exact: true })).toHaveCount(0); // nothing of the project shown
});

test('with sign-up closed, the link says to ask the sender', async ({ browser, page }) => {
  await setSignup(browser, false);
  try {
    await page.goto(place.path);
    await expect(page.getByText('No account? Ask the person who sent the link to get you invited.')).toBeVisible();
    await expect(page.getByRole('button', { name: 'Create an account' })).toHaveCount(0);
  } finally {
    await setSignup(browser, true);
  }
});

test('someone outside sees Access required, and the canvas opens when they are added', async ({ browser, page }) => {
  const person = await someone(page, 'Outside person');
  await page.goto(place.path);
  await accessRequired(page);
  await expect(page.getByRole('paragraph').getByText(person.email)).toBeVisible();
  const ownerPage = await owner(browser);
  await addToOrgAndProject(ownerPage, person.email);
  await canvasOpen(page); // no reload: the live connection said the library changed
});

test('Switch account signs out and comes back to the link', async ({ page }) => {
  await someone(page, 'Wrong account');
  await page.goto(place.path);
  await accessRequired(page);
  await page.getByRole('button', { name: 'Switch account' }).click();
  await expect(page.getByText('Sign in to open the shared canvas.')).toBeVisible();
  expect(new URL(page.url()).pathname).toBe(place.path);
  await signInWithForm(page, ACCOUNTS.admin.email, ACCOUNTS.admin.password);
  await canvasOpen(page);
  expect(new URL(page.url()).pathname).toBe(place.path);
});

test('a module and a project that do not belong together are Access required', async ({ browser, page }) => {
  const ownerPage = await owner(browser);
  const other = await project(ownerPage, `Other ${Date.now()}`);
  await signIn(page, 'admin');
  await page.goto(`/canvas/${other.ref}/module/${place.module.ref}`);
  await accessRequired(page);
});

test('with two-step sign-in, the code step also comes back to the link', async ({ browser, page }) => {
  const person = await someone(page, 'Two-step person');
  const setup = await page.request.post('/api/auth/mfa/setup', { data: { password: person.password } });
  expect(setup.ok(), await setup.text()).toBe(true);
  const { secret } = (await setup.json()) as { secret: string };
  const on = await page.request.post('/api/auth/mfa/enable', { data: { code: totp(secret) } });
  expect(on.ok(), await on.text()).toBe(true);
  const ownerPage = await owner(browser);
  await addTo(ownerPage, person.email);
  await page.context().clearCookies();
  await page.goto(place.path);
  await signInWithForm(page, person.email, person.password);
  await page.getByPlaceholder('123456').fill('000000'); // a wrong code first
  await page.getByRole('button', { name: 'Sign in', exact: true }).click();
  await expect(page.locator('.error.notice')).not.toBeEmpty();
  await page.getByPlaceholder('123456').fill(totp(secret, 1)); // the next step: the one used to turn it on is spent
  await page.getByRole('button', { name: 'Sign in', exact: true }).click();
  await canvasOpen(page);
  expect(new URL(page.url()).pathname).toBe(place.path);
});

test('two browsers: a request is approved and the canvas opens by itself; a declined one opens nothing', async ({
  browser,
  page,
}) => {
  const person = await someone(page, 'Asking person');
  await page.goto(place.path);
  await accessRequired(page);
  // the owner has Share open on the canvas in a second browser
  const ownerPage = await owner(browser);
  await ownerPage.goto(place.path);
  await canvasOpen(ownerPage);
  const share = ownerPage.getByRole('button', { name: /^Share/ });
  await expect(share).toBeVisible();

  await page.getByRole('button', { name: 'Request access' }).click();
  await page.getByLabel('Note for the owner (optional)').fill('From the edit team');
  await page.getByRole('button', { name: 'Send request' }).click();
  await expect(page.getByText("Request sent. If this link is right, the project's owner will see it.")).toBeVisible();

  await expect(share.getByLabel('1 request for access')).toBeVisible({ timeout: 15_000 }); // no refresh
  await share.click();
  const dialog = ownerPage.getByRole('dialog');
  await expect(dialog.getByText('From the edit team')).toBeVisible();
  await expect(dialog.getByText("Emails aren't verified. Approve only people you were expecting.")).toBeVisible();
  await expect(dialog.getByLabel('Role for ' + person.email)).toHaveValue('viewer');
  // not in the organization (Task 33, part 4): Add to organization approves it, in the organization and the project
  await expect(dialog.getByText(`Asking person is not in `)).toBeVisible();
  await dialog
    .getByRole('region', { name: /^Requests/ })
    .getByRole('button', { name: 'Add to organization' })
    .click();
  await expect(dialog.locator('[class*="share-people"]').getByText(person.email)).toBeVisible(); // in the project's list
  await canvasOpen(page); // the first browser, by itself

  // a declined request: nothing opens and nothing is said
  const second = await someone(page, 'Declined person');
  await page.goto(place.path);
  await accessRequired(page);
  await page.getByRole('button', { name: 'Request access' }).click();
  await page.getByRole('button', { name: 'Send request' }).click();
  await ownerPage.reload();
  await ownerPage.getByRole('button', { name: /^Share/ }).click();
  const again = ownerPage.getByRole('dialog');
  await again.getByLabel('Role for ' + second.email).waitFor();
  await again.getByRole('button', { name: 'Decline' }).click();
  await expect(again.getByLabel('Role for ' + second.email)).toHaveCount(0);
  await page.waitForTimeout(1500);
  await expect(page.getByRole('heading', { level: 1, name: 'Access required' })).toBeVisible();
  await expect(page.getByText("Request sent. If this link is right, the project's owner will see it.")).toBeVisible();
});
