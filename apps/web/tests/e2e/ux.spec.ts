// What a new account is shown first (U6), the canvas's keyboard (U1) and the live region that says what happened (U2).

import { expect, test, type Page } from '@playwright/test';
import { axe } from './axe';
import { clickEmptyCanvas, seedCanvas, type Seeded } from './seed';
import { done, makeImage, signIn } from './signin';
import { watch } from './watch';

let seeded: Seeded;
test.beforeAll(async ({ browser }) => {
  const page = await browser.newPage();
  await signIn(page);
  seeded = await seedCanvas(page, 'Canvas test');
  await page.close();
});

/** A new account, signed in on this page, in an organization of its own: it has made nothing and seen no tip. */
async function newcomer(page: Page) {
  const account = { email: `new-${Date.now()}@local.test`, name: 'New person', password: 'New-person-2026-pass' };
  const made = await page.request.post('/api/auth/register', { data: account });
  expect(made.ok(), await made.text()).toBe(true);
  const team = await page.request.post('/api/orgs', { data: { name: 'New team' } });
  expect(team.ok(), await team.text()).toBe(true);
}

// Changed on purpose in Task 25: the three text-only, priced starters became First Steps' four examples, each with a
// still made on the studio, shown with or without a model (this studio has none); a click puts its prompt in the box.
test("a new account sees First Steps' examples on Home, and a tip the first time the canvas opens", async ({
  page,
}) => {
  const problems = watch(page);
  await newcomer(page);
  await page.goto('/home');
  await expect(page.getByRole('heading', { name: 'Make your first film in three steps' })).toBeVisible();
  const examples = page.getByRole('button', {
    name: /A rainy night chase|Sky lanterns|A period birthday|Above the clouds/,
  });
  await expect(examples).toHaveCount(4);
  await page.getByRole('button', { name: /Sky lanterns/ }).click();
  await expect(page.getByRole('textbox', { name: 'Prompt' })).toHaveValue(/glowing paper lantern/);

  await page.goto('/canvas');
  const tip = page.getByRole('complementary', { name: 'Tip' });
  await expect(tip).toBeVisible({ timeout: 15_000 });
  await tip.getByRole('button', { name: 'Got it' }).click();
  await expect(tip).toBeHidden();
  await expect
    .poll(async () => ((await (await page.request.get('/api/preferences')).json()) as { seen: string[] }).seen)
    .toContain('canvas-tip');
  await page.reload();
  await expect(page.getByRole('complementary', { name: 'Make something' })).toBeVisible({ timeout: 15_000 });
  await expect(page.getByRole('complementary', { name: 'Tip' })).toHaveCount(0); // once only, on any computer
  expect(problems).toEqual([]);
});

test('the canvas keyboard: ? lists the keys, Delete asks and then deletes the selected frame', async ({ page }) => {
  await signIn(page);
  const job = await makeImage(page, { name: 'Key test', project_id: seeded.id });
  await done(page, job.id);
  await page.goto(`/canvas/${seeded.ref}`);
  await expect(page.locator('[data-picture]')).toHaveCount(5, { timeout: 15_000 });

  // the agent's message box has the cursor as the canvas opens (keys there are typed): a click on the canvas first,
  // as a person does
  await clickEmptyCanvas(page);
  await page.keyboard.press('?');
  const sheet = page.getByRole('dialog', { name: 'Keyboard shortcuts' });
  await expect(sheet).toBeVisible();
  await expect(sheet.getByText('Delete (asks first for library items)')).toBeVisible(); // the sheet's words since Task 12
  expect(await axe(page, 'the keyboard sheet')).toEqual([]);
  await sheet.getByRole('button', { name: 'Close' }).click(); // the dialog's close button since Task 26 (one dialog layout)
  await expect(sheet).toBeHidden();

  await page.getByTitle('Key test', { exact: true }).first().click();
  await page.keyboard.press('Delete');
  const question = page.getByRole('dialog', { name: 'Delete "Key test"?' });
  await expect(question).toBeVisible();
  await question.getByRole('button', { name: 'Cancel' }).click();
  await expect(page.locator('[data-picture]')).toHaveCount(5); // nothing deleted without a yes
  await page.getByTitle('Key test', { exact: true }).first().click();
  await page.keyboard.press('Delete');
  await page.getByRole('dialog', { name: 'Delete "Key test"?' }).getByRole('button', { name: 'Delete' }).click();
  await expect(page.locator('[data-picture]')).toHaveCount(4);
});

test('the live region says a picture is ready', async ({ page }) => {
  await signIn(page);
  await page.goto('/projects');
  const said = page.locator('[aria-live="polite"]').filter({ hasText: /ready/ });
  const job = await makeImage(page, { name: 'Announced' });
  await done(page, job.id);
  await expect(said).toHaveText('Image ready: Announced', { timeout: 15_000 });
});
