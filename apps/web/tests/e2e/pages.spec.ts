// The studio's pages in the React build, each with its main action, against the studio's own backend and the fake v1
// provider.

import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { expect, test } from '@playwright/test';
import { ACCOUNTS } from './accounts';
import { startOrg } from './db';
import { project } from './seed';
import { done, makeImage, signIn } from './signin';
import { totp } from './totp';
import { watch } from './watch';

const HERE = dirname(fileURLToPath(import.meta.url));

test.describe.configure({ mode: 'serial' });

// Changed on purpose in Task 24: the landing's hero plays real takes made on the studio (Director's Cut), no drawn set.
test('the landing page shows its real takes, and a prompt there waits for after signing in', async ({ page }) => {
  const problems = watch(page);
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Direct your scene.' })).toBeVisible();
  await expect(page.locator('[data-scene="0"] img[data-poster]')).toBeAttached(); // the first take, poster first
  await expect(page.getByText('Shot 1 and shot 40.')).toBeAttached(); // the parts below
  await page.getByRole('textbox', { name: 'Describe your first shot' }).fill('A lighthouse at dawn');
  await page.getByRole('button', { name: 'Make this' }).click();
  // the prompt travels in the address, to the sign-in form and on to Home's prompt box
  await expect(page).toHaveURL(/\/signup\?prompt=A\+lighthouse\+at\+dawn$/);
  await page.goto('/signin?prompt=A+lighthouse+at+dawn');
  await page.getByPlaceholder('you@company.com').fill(ACCOUNTS.user.email);
  await page.getByPlaceholder('Your password').fill(ACCOUNTS.user.password);
  await page.getByRole('region', { name: 'Sign-in form' }).getByRole('button', { name: 'Sign in' }).click();
  await expect(page).toHaveURL(/\/home\?prompt=A\+lighthouse\+at\+dawn$/);
  await expect(page.getByRole('textbox', { name: 'Prompt' })).toHaveValue('A lighthouse at dawn');
  expect(await page.evaluate(() => localStorage.getItem('scene.firstPrompt'))).toBeNull();
  expect(problems).toEqual([]);
});

test("Create's hand-offs come in the address: Re-run loads an item's settings, and a reload keeps them", async ({
  page,
}) => {
  await signIn(page);
  // made with a prompt of its own, in the first image workflow's prompt box
  const workflows = (await (await page.request.get('/api/workflows')).json()) as {
    workflows: { id: string; kind: string }[];
  };
  const workflow = workflows.workflows.find((w) => w.kind === 'image')!.id;
  const form = (await (await page.request.get('/api/workflows/' + workflow)).json()) as {
    controls: { id: string; role?: string }[];
  };
  const promptBox = form.controls.find((c) => c.role === 'prompt')!.id;
  const job = await makeImage(page, { name: 'Handed over', values: { [promptBox]: 'A heron in the reeds' } });
  await done(page, job.id);
  const item = (
    (await (await page.request.get('/api/library?job=' + job.id + '&limit=1')).json()) as { items: { id: number }[] }
  ).items[0];
  await page.goto('/library');
  await page.getByRole('button', { name: 'More for Handed over' }).click();
  await page.getByRole('menuitem', { name: 'Re-run with the same settings' }).click();
  await expect(page).toHaveURL(new RegExp(`/create\\?rerun=${item.id}$`));
  await expect(page.locator('textarea').first()).toHaveValue('A heron in the reeds');
  await page.goto(`/create?rerun=${item.id}&from=canvas`);
  await expect(page.getByRole('link', { name: 'Canvas', exact: true })).toBeVisible();
  await page.reload();
  await expect(page.getByRole('link', { name: 'Canvas', exact: true })).toBeVisible();
  await expect(page.locator('textarea').first()).toHaveValue('A heron in the reeds');
});

// Changed on purpose in Task 26 (Part 3): Settings is grouped lists; the password's two boxes open in a window from
// its line ("Change…"), which closes when the password is changed.
test('Settings changes the password, and back', async ({ page }) => {
  await signIn(page);
  await page.goto('/settings');
  const change = async (from: string, to: string) => {
    await page.getByRole('button', { name: 'Change your password' }).click();
    await expect(page.getByRole('dialog', { name: 'Change password' })).toBeVisible();
    await page.locator('input[name=current]').fill(from);
    await page.locator('input[name=new]').fill(to);
    const [answer] = await Promise.all([
      page.waitForResponse((r) => r.url().endsWith('/api/auth/password')),
      page.getByRole('button', { name: 'Change password' }).click(),
    ]);
    expect(answer.status()).toBe(200);
    await expect(page.locator('.notice.ok')).toHaveText('Password changed. Other devices were signed out.');
    await expect(page.getByRole('dialog', { name: 'Change password' })).toHaveCount(0);
  };
  await change(ACCOUNTS.user.password, 'A-new-password-2026');
  await change('A-new-password-2026', ACCOUNTS.user.password);
  await expect(page.getByRole('heading', { name: 'Two-step sign-in' })).toBeVisible();
  await expect(page.getByText('Off. Turn it on')).toBeVisible();
});

test('Settings turns two-step sign-in on from its switch, and off again', async ({ browser }) => {
  const ADDRESS = { 'cf-connecting-ip': `198.51.100.${1 + Math.floor(Math.random() * 250)}` };
  const page = await (await browser.newContext({ extraHTTPHeaders: ADDRESS })).newPage();
  const problems = watch(page);
  const account = { email: `two-step-${Date.now()}@local.test`, name: 'Two step', password: 'Two-step-2026-pass' };
  const made = await page.request.post('/api/auth/register', { data: account });
  expect(made.ok(), await made.text()).toBe(true);
  await page.goto('/settings');
  const toggle = page.getByRole('switch', { name: 'Two-step sign-in' });
  const password = page.getByLabel('Your password', { exact: true }); // not the line's "Change your password"
  await expect(page.getByText('Off. Turn it on')).toBeVisible();
  // the switch opens what turning it on asks for, under its line; flipping it back puts that away
  await toggle.click();
  await expect(password).toBeVisible();
  await toggle.click();
  await expect(password).toHaveCount(0);
  await toggle.click();
  await password.fill(account.password);
  const [setup] = await Promise.all([
    page.waitForResponse((r) => r.url().endsWith('/api/auth/mfa/setup')),
    page.getByRole('button', { name: 'Turn on' }).click(),
  ]);
  const { secret } = (await setup.json()) as { secret: string };
  await expect(toggle).toBeDisabled();
  await page.getByLabel('The code the app shows now').fill(totp(secret));
  await page.getByRole('button', { name: 'Confirm and turn on' }).click();
  await expect(page.getByText(/Keep these recovery codes somewhere safe/)).toBeVisible();
  await page.getByRole('button', { name: 'Done' }).click();
  await expect(page.getByText(/recovery codes left/)).toBeVisible();
  await expect(toggle).toBeChecked();
  // off again: the password and a code (the next one: the one used to turn it on is spent)
  await toggle.click();
  await password.fill(account.password);
  await page.getByLabel('A code from the app, or a recovery code').fill(totp(secret, 1));
  await page.getByRole('button', { name: 'Turn off' }).click();
  await expect(page.getByText('Off. Turn it on')).toBeVisible();
  await expect(toggle).not.toBeChecked();
  expect(problems).toEqual([]);
});

test('the Guide marks the section in view', async ({ page }) => {
  await signIn(page);
  await page.goto('/guide');
  await page.getByRole('navigation', { name: 'Contents' }).getByRole('link', { name: 'Credits' }).click();
  await expect(page.getByRole('navigation', { name: 'Contents' }).getByRole('link', { name: 'Credits' })).toHaveClass(
    /on/,
  );
});

test('Skills lists the recipes', async ({ page }) => {
  await signIn(page);
  await page.goto('/skills');
  // the page's own title (it also has "My skills" and "Studio skills" sections)
  await expect(page.getByRole('heading', { name: 'Skills', exact: true, level: 1 })).toBeVisible();
  await expect(page.getByText('Recipes the agent follows for a kind of work.')).toBeVisible();
});

test('a project: made, opened, a module added, analytics, deleted', async ({ page }) => {
  const problems = watch(page);
  await signIn(page);
  await page.goto('/projects');
  await page.getByRole('button', { name: 'New project' }).first().click();
  await page.getByRole('dialog').getByRole('textbox').first().fill('E2E film');
  await page.getByRole('button', { name: 'Create project' }).click();
  await expect(page).toHaveURL(/\/project\/PRJ/);
  await expect(page.getByRole('heading', { name: 'E2E film' })).toBeVisible();
  await expect(page.getByRole('navigation', { name: 'Where you are' })).toContainText('E2E film');

  await page.getByRole('button', { name: 'Add module' }).click();
  await page.getByRole('button', { name: 'Create module' }).click();
  await expect(page).toHaveURL(/\/canvas\/PRJ\w+\/module\/MOD/);

  await page.goBack();
  await page.getByRole('link', { name: /View analytics/ }).click();
  await expect(page.getByRole('heading', { name: 'Analytics' })).toBeVisible();
  await expect(page.getByText('Project spend')).toBeVisible();
  await page.getByRole('button', { name: 'Last 30 days' }).click();
  await page.getByRole('link', { name: 'Back to project' }).click();

  await page.getByRole('button', { name: 'Delete project' }).click();
  await page
    .getByRole('dialog', { name: 'Delete "E2E film"?' })
    .getByRole('button', { name: 'Delete project' })
    .click();
  await expect(page).toHaveURL(/\/projects$/);
  expect(problems).toEqual([]);
});

test('Create: a picture from a prompt, queued, made, shown under Latest', async ({ page }) => {
  const problems = watch(page);
  await signIn(page);
  await page.goto('/create');
  await page.getByRole('button', { name: 'Image', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Model' })).toBeVisible();
  await page.locator('.field textarea').first().fill('A red kite over green hills');
  await expect(page.locator('.btn.generate .cost')).toContainText('credit');
  await page.locator('.btn.generate').click();
  const job = page.getByRole('list', { name: 'Jobs' }).getByRole('listitem').first();
  await expect(job).toBeVisible();
  await expect(job.getByText('Done', { exact: true })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByRole('article').first()).toBeVisible({ timeout: 15_000 });
  expect(problems).toEqual([]);
});

test('Library: the picture is there, opens in the viewer, and is deleted', async ({ page }) => {
  await signIn(page);
  const job = await makeImage(page, { name: 'Library test' });
  await done(page, job.id);
  await page.goto('/library');
  const card = page.getByRole('article', { name: 'Library test' }).first();
  await expect(card).toBeVisible();
  await card.locator('[data-picture]').click();
  const viewer = page.getByRole('dialog', { name: 'Viewer' });
  await expect(viewer).toBeVisible();
  await expect(viewer.getByRole('heading', { level: 2 })).toHaveText('Library test');
  await page.keyboard.press('Escape');
  await expect(viewer).toHaveCount(0);
  await card.hover();
  await card.getByRole('button', { name: 'More for Library test' }).click();
  await page.getByRole('menuitem', { name: 'Delete' }).click();
  await page.getByRole('dialog', { name: 'Delete "Library test"?' }).getByRole('button', { name: 'Delete' }).click();
  await expect(page.getByRole('article', { name: 'Library test' })).toHaveCount(0);
});

// Changed on purpose in Task 25: Home's bar for one picture or clip became the Screening Room's bar, which hands a
// whole film to the Scene Director (one picture or clip is made on Create, above). Checked up to the call that asks
// for the plan.
test("Home: the Screening Room's bar hands a film to the Scene Director in a new project", async ({ page }) => {
  await signIn(page);
  // something made in the organization: Home is the Screening Room
  const place = await project(page, 'Slate test');
  const up = await page.request.post('/api/library/upload', {
    multipart: {
      file: { name: 'still.png', mimeType: 'image/png', buffer: readFileSync(join(HERE, 'fixtures', 'shape-4x3.png')) },
      project_id: String(place.id),
    },
  });
  expect(up.ok(), await up.text()).toBe(true);
  startOrg(ACCOUNTS.user.email); // Task 33: an upload doesn't count; a result made there does
  await page.goto('/home');
  const bar = page.getByRole('form', { name: 'Make a film' });
  await expect(bar).toBeVisible();
  const sent: string[] = [];
  await page.route('**/api/director/*/message', async (route) => {
    sent.push((route.request().postDataJSON() as { brief: string }).brief);
    await route.fulfill({ json: { reply: 'Planning.', cost: 0, run: false } });
  });
  await bar.getByLabel('Prompt').fill('A paper boat in a puddle');
  await bar.getByRole('button', { name: 'Kind of film' }).click();
  await page.getByRole('menuitemradio', { name: /^Ad/ }).click();
  await bar.getByRole('button', { name: 'Make it' }).click();
  await expect(page).toHaveURL(/\/project\/PRJ\w+$/);
  await expect.poll(() => sent).toEqual(['A paper boat in a puddle\n\nKind: Ad. Use the /ad-film skill.']);
});
