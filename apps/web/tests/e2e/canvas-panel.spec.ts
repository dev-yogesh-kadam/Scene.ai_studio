// How the canvas's side panel behaves (written against the build before the panel became React components, and kept
// for the rewrite): its tabs, closing and Ctrl+J, the remembered tab, Quick actions making a picture, "+" on a frame,
// and the NeuralCore tab.

import { expect, test, type Page } from '@playwright/test';
import { seedCanvas, type Seeded } from './seed';
import { signIn } from './signin';
import { watch } from './watch';

let seeded: Seeded;

// the canvas's frames (the seeded four, and what a test made): the canvas no longer shows an "N items" count
const pictures = (page: Page) => page.locator('[data-picture]');

async function openCanvas(page: Page) {
  await page.goto(`/canvas/${seeded.ref}`);
  await expect(pictures(page).nth(3)).toBeVisible({ timeout: 15_000 }); // the seeded four are drawn
}

// the tab showing: its button in the strip beside the panel is pressed
const rail = (page: Page) => page.getByRole('toolbar', { name: 'Panel' });
const panelTitle = (page: Page) => rail(page).locator('button[aria-pressed="true"]');

test.beforeAll(async ({ browser }) => {
  const page = await browser.newPage();
  await signIn(page);
  seeded = await seedCanvas(page, 'Panel test');
  await page.close();
});

test.beforeEach(async ({ page }) => {
  await signIn(page);
  await page.addInitScript(() => {
    if (!sessionStorage.getItem('tab-set')) {
      localStorage.setItem('scene.panel.last-tab', 'quick');
      sessionStorage.setItem('tab-set', '1');
    }
  });
});

test('the panel opens on Quick actions, switches tabs, closes, and Ctrl+J brings it back', async ({ page }) => {
  const problems = watch(page);
  await openCanvas(page);
  const panel = page.getByRole('complementary', { name: 'Make something' });
  await expect(panel).toBeVisible();
  await expect(panelTitle(page)).toHaveAttribute('aria-label', 'Quick actions');
  await expect(panel.getByRole('button', { name: 'Generate image' })).toBeVisible();

  await rail(page).getByRole('button', { name: 'NeuralCore' }).click();
  await expect(panelTitle(page)).toHaveAttribute('aria-label', 'NeuralCore');
  await rail(page).getByRole('button', { name: 'Agent' }).click();
  await expect(panelTitle(page)).toHaveAttribute('aria-label', 'Agent');

  await rail(page).getByRole('button', { name: 'Agent' }).click(); // the tab showing: closes the panel
  await expect(page.getByRole('button', { name: 'Panel', exact: true })).toHaveAttribute('aria-pressed', 'false');
  await page.locator('body').press('Control+j');
  await expect(page.getByRole('button', { name: 'Panel', exact: true })).toHaveAttribute('aria-pressed', 'true');
  await expect(panelTitle(page)).toHaveAttribute('aria-label', 'Agent');

  // the tab is remembered
  await page.reload();
  await expect(panelTitle(page)).toHaveAttribute('aria-label', 'Agent', { timeout: 15_000 });
  expect(problems.filter((p) => !p.includes('/api/agent/status'))).toEqual([]);
});

test('the panel is wider when its edge is dragged, and the usual width again on a double click', async ({ page }) => {
  await openCanvas(page);
  const panel = page.getByRole('complementary', { name: 'Make something' });
  const grip = panel.getByRole('separator');
  const before = (await panel.boundingBox())!.width;
  const at = (await grip.boundingBox())!;
  await page.mouse.move(at.x + at.width / 2, at.y + 200);
  await page.mouse.down();
  await page.mouse.move(at.x + at.width / 2 - 60, at.y + 200, { steps: 5 });
  await page.mouse.up();
  await expect.poll(async () => Math.round((await panel.boundingBox())!.width)).toBe(Math.round(before + 60));
  expect(await page.evaluate(() => localStorage.getItem('scene.panel.width'))).toBe(String(Math.round(before + 60)));
  await grip.dblclick();
  await expect.poll(async () => Math.round((await panel.boundingBox())!.width)).toBe(Math.round(before));
});

test('Quick actions: Generate image makes a picture that lands on the canvas', async ({ page }) => {
  await openCanvas(page);
  const before = await pictures(page).count();
  const panel = page.getByRole('complementary', { name: 'Make something' });
  await panel.getByRole('button', { name: 'Generate image' }).click();
  const model = panel.getByRole('combobox', { name: 'Model' });
  await expect(model).toBeVisible();
  // nothing is chosen for a user who never chose (no default model): they pick one, here the first model offered
  const first = await model.locator('option:not([disabled])').first().getAttribute('value');
  await model.selectOption(first!);
  await panel.getByRole('textbox', { name: 'Prompt' }).fill('A lighthouse at dusk');
  const generate = panel.getByTitle('Generate (Ctrl or ⌘ + Enter)');
  await expect(generate).toBeEnabled();
  await expect(generate).toContainText(/\d+ cr/);
  await generate.click();
  await expect(pictures(page)).toHaveCount(before + 1, { timeout: 30_000 });
  await panel.getByRole('button', { name: 'Back to quick actions' }).click();
  await expect(panel.getByRole('button', { name: 'Generate video' })).toBeVisible();
});

test('"+" on a frame puts it into the agent\'s message, opening the agent', async ({ page }) => {
  await openCanvas(page);
  await page.getByRole('button', { name: 'Add Second to the chat' }).click({ force: true });
  await expect(panelTitle(page)).toHaveAttribute('aria-label', 'Agent');
  const panel = page.getByRole('complementary', { name: 'Make something' });
  await expect(panel.getByText('Second', { exact: true }).first()).toBeVisible();
});

test('NeuralCore: the cast lists its entries, and a script is added from Add', async ({ page }) => {
  await openCanvas(page);
  const panel = page.getByRole('complementary', { name: 'Make something' });
  await rail(page).getByRole('button', { name: 'NeuralCore' }).click();
  await expect(panel.getByText('This module', { exact: true })).toBeVisible();
  await expect(panel.getByRole('textbox', { name: 'Name' }).first()).toHaveValue('Meera');
  await panel.getByRole('button', { name: 'Add', exact: true }).click();
  await page.getByText('Paste a script').click();
  const dialog = page.getByRole('dialog');
  await expect(dialog.getByRole('heading')).toHaveText('Add a script to the NeuralCore');
  await dialog.getByRole('textbox').first().fill('Ep 1');
  await dialog.getByPlaceholder('Paste the script here.').fill('INT. KITCHEN - NIGHT');
  await dialog.getByRole('button', { name: 'Add', exact: true }).click();
  await expect(panel.locator('input[aria-label="Name"]')).toHaveCount(2);
  await expect(panel.getByRole('textbox', { name: 'Name' }).nth(1)).toHaveValue('Ep 1');

  // You: what the agent remembers of this user
  await panel.getByRole('button', { name: 'You', exact: true }).click();
  await expect(panel.getByText(/What the agent remembers of you/)).toBeVisible();
});
