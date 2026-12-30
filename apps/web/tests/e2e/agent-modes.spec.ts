// The agent's mode button (Task 17): its menu lists Lite, Pro, Ultra and Custom, each row readable at 1366 x 768 and
// on a phone; everyone starts on Pro; a mode picked stays after a reload and in a second browser. Nothing is sent to a
// model. Pictures of the open menu (light and dark, wide and phone) go to SCENE_SHOTS_DIR.

import { mkdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { expect, test, type Page } from '@playwright/test';
import { signIn } from './signin';
import { watch } from './watch';

const HERE = dirname(fileURLToPath(import.meta.url));
const SHOTS = process.env.SCENE_SHOTS_DIR || join(HERE, '..', '..', 'test-results', 'shots');
const ROWS = [
  ['Lite', 'Quick, low-cost help for simple videos'],
  ['Pro', 'Strong planning for everyday films'],
  ['Ultra', 'Deepest planning for complex films'],
  ['Custom', 'Select chat, image, video and audio models for your use case.'],
];
const SIZES = { wide: { width: 1366, height: 768 }, phone: { width: 390, height: 844 } };

/** A fresh project with one empty agent tab (with these image / video / audio models ticked), its panel open. */
async function openAgent(page: Page, name: string, workflows: string[] = []) {
  const place = (await (await page.request.post('/api/projects', { data: { name } })).json()) as {
    id: number;
    ref: string;
  };
  const id = 'tab1';
  const put = (board: string, data: unknown) =>
    page.request.put(`/api/boards/${board}?project=${place.id}`, { data: { project: place.id, data } });
  await put('agent', { tabs: [{ id, name: 'Agent 1', created: 1, updated: 1, spent: null }], open: [id], active: id });
  await put('agent-' + id, { runs: [], workflows });
  await page.goto(`/canvas/${place.ref}`);
  await expect(page.getByRole('textbox', { name: 'Message' })).toBeVisible({ timeout: 15_000 });
  return place;
}

const modeButton = (page: Page, mode: string) => page.getByRole('button', { name: new RegExp(`^${mode} mode: `) });

/** The open menu's four rows: in order, each name and line whole on screen, none cut off. */
async function rowsReadable(page: Page) {
  const menu = page.getByRole('menu').first();
  const rows = menu.getByRole('menuitemradio');
  await expect(rows).toHaveCount(4);
  const view = page.viewportSize()!;
  for (const [i, [name, about]] of ROWS.entries()) {
    const row = rows.nth(i);
    await expect(row).toContainText(name);
    await expect(row).toContainText(about);
    const box = (await row.boundingBox())!;
    expect(box.x, `${name}: left edge`).toBeGreaterThanOrEqual(0);
    expect(box.x + box.width, `${name}: right edge`).toBeLessThanOrEqual(view.width);
    expect(box.y, `${name}: top`).toBeGreaterThanOrEqual(0);
    expect(box.y + box.height, `${name}: bottom`).toBeLessThanOrEqual(view.height);
    // no text cut off or squeezed out of its row
    const cut = await row.evaluate((el) =>
      [...el.querySelectorAll('b, span')].some((t) => t.scrollWidth > t.clientWidth + 1 || t.clientHeight === 0),
    );
    expect(cut, `${name}: text cut off`).toBe(false);
  }
}

test.beforeAll(() => mkdirSync(SHOTS, { recursive: true }));

// the same person signs in for other specs: leave no mode chosen behind
test.afterEach(async ({ page }) => {
  await page.request.put('/api/agent/preferences', { data: { model: null, effort: {}, mode: null } });
});

test.beforeEach(async ({ page }) => {
  await signIn(page);
  // everyone starts on Pro: no model and no effort kept for this user
  const reset = await page.request.put('/api/agent/preferences', { data: { model: null, effort: {}, mode: null } });
  expect(reset.ok()).toBe(true);
  await page.addInitScript(() => localStorage.setItem('scene.panel.last-tab', 'agent'));
});

for (const [size, viewport] of Object.entries(SIZES)) {
  test(`the mode menu at ${viewport.width} x ${viewport.height}: Lite, Pro, Ultra and Custom, all readable`, async ({
    page,
  }) => {
    const problems = watch(page);
    await page.setViewportSize(viewport);
    await openAgent(page, `Modes ${size}`);
    await expect(modeButton(page, 'Pro')).toBeVisible();
    await expect(modeButton(page, 'Pro')).toHaveAttribute('title', /^Pro mode: Opus 5\.5, effort Medium/);
    for (const theme of ['light', 'dark'] as const) {
      await page.emulateMedia({ colorScheme: theme, reducedMotion: 'reduce' });
      await modeButton(page, 'Pro').click();
      await rowsReadable(page);
      await expect(page.getByRole('menuitemradio', { name: /^Pro/ })).toHaveAttribute('aria-checked', 'true');
      await page.screenshot({ path: join(SHOTS, `mode-menu-${size}-${theme}.png`) });
      await page.keyboard.press('Escape');
      await expect(page.getByRole('menu')).toHaveCount(0);
    }
    await page.emulateMedia({ colorScheme: 'light' });
    expect(problems.filter((p) => !p.includes('/api/agent/status'))).toEqual([]);
  });
}

test('a mode picked stays after a reload and in a second browser; an old "custom" is ignored', async ({
  page,
  browser,
}) => {
  const problems = watch(page);
  const place = await openAgent(page, 'Modes kept');
  const pick = async (from: string, to: RegExp) => {
    await modeButton(page, from).click();
    await page.getByRole('menuitemradio', { name: to }).click();
  };

  await pick('Pro', /^Ultra/);
  await expect(modeButton(page, 'Ultra')).toHaveAttribute('title', /^Ultra mode: Opus 5\.6, effort High/);
  await page.reload();
  await expect(modeButton(page, 'Ultra')).toBeVisible({ timeout: 15_000 });

  // a second browser of the same person: nothing kept in it, the choice comes from the server
  const other = await browser.newContext();
  const second = await other.newPage();
  await signIn(second);
  await second.addInitScript(() => localStorage.setItem('scene.panel.last-tab', 'agent'));
  await second.goto(`/canvas/${place.ref}`);
  await expect(modeButton(second, 'Ultra')).toBeVisible({ timeout: 15_000 });
  // an old browser's "custom" under the old key changes nothing and is removed
  await second.evaluate(() => localStorage.setItem('scene-agent-mode', 'custom'));
  await second.reload();
  await expect(modeButton(second, 'Ultra')).toBeVisible({ timeout: 15_000 });
  expect(await second.evaluate(() => localStorage.getItem('scene-agent-mode'))).toBeNull();
  await other.close();

  await pick('Ultra', /^Lite/);
  await expect(modeButton(page, 'Lite')).toHaveAttribute('title', /^Lite mode: Sonnet 5\.5, effort Medium/);
  await page.reload();
  await expect(modeButton(page, 'Lite')).toBeVisible({ timeout: 15_000 });

  await expect(page.getByRole('button', { name: /^Lite mode: .*the agent chooses the rest$/ })).toBeVisible();
  expect(problems.filter((p) => !p.includes('/api/agent/status'))).toEqual([]);
});

test('Custom on Pro’s own model and effort says Custom after a reload and in a second browser', async ({
  page,
  browser,
}) => {
  const problems = watch(page);
  const place = await openAgent(page, 'Modes custom');
  await modeButton(page, 'Pro').click();
  const saved = page.waitForResponse(
    (r) => r.url().endsWith('/api/agent/preferences') && r.request().method() === 'PUT' && r.ok(),
  );
  await page.getByRole('menuitemradio', { name: /^Custom/ }).click();
  expect((await saved).request().postDataJSON()).toEqual({ mode: 'custom' });
  await page.keyboard.press('Escape');
  // the model and effort are still exactly Pro's: only the kept mode says Custom
  const custom = (p: Page) =>
    p.getByRole('button', { name: /^Custom mode: Opus 5\.5, effort Medium, the agent chooses the rest$/ });
  await expect(custom(page)).toBeVisible();
  await page.reload();
  await expect(custom(page)).toBeVisible({ timeout: 15_000 });

  const other = await browser.newContext();
  const second = await other.newPage();
  await signIn(second);
  await second.addInitScript(() => localStorage.setItem('scene.panel.last-tab', 'agent'));
  await second.goto(`/canvas/${place.ref}`);
  await expect(custom(second)).toBeVisible({ timeout: 15_000 });
  await expect(custom(second)).toHaveAttribute('title', /^Custom mode: Opus 5\.5, effort Medium/);
  await custom(second).click();
  await expect(second.getByRole('menuitemradio', { name: /^Custom/ })).toHaveAttribute('aria-checked', 'true');
  // Pro chosen in the second browser: the first says Pro after a reload
  const kept = second.waitForResponse(
    (r) =>
      r.url().endsWith('/api/agent/preferences') &&
      r.request().method() === 'PUT' &&
      r.request().postDataJSON()?.mode === 'pro',
  );
  await second.getByRole('menuitemradio', { name: /^Pro/ }).click();
  await expect(modeButton(second, 'Pro')).toBeVisible();
  expect((await kept).ok()).toBe(true);
  await other.close();
  await page.reload();
  await expect(modeButton(page, 'Pro')).toBeVisible({ timeout: 15_000 });
  expect(problems.filter((p) => !p.includes('/api/agent/status'))).toEqual([]);
});

test('a chat with a ticked video model keeps its tick and says Custom, on Pro; picking a mode clears it', async ({
  page,
}) => {
  const problems = watch(page);
  // the tick is put on the conversation as the studio saves it. The menu drops a tick to a model no longer offered, and
  // 30 s after the test studio starts its providers are read (a fresh database has the ComfyUI server of migration 0023):
  // so the catalog is fixed here to one that offers the ticked model, whenever this test runs
  await page.route(/\/api\/workflows(\?.*)?$/,(route) =>
    route.fulfill({
      json: {
        kinds: ['video', 'image', 'audio'],
        default: '',
        workflows: [{ id: 'video/@seedance_2_5', kind: 'video', title: 'Seedance 2.5', description: 'Short clips.' }],
      },
    }),
  );
  await openAgent(page, 'Modes ticked', ['video/@seedance_2_5']);
  // Changed on purpose in Task 33: one model a kind, so the button names the kinds chosen, not a count
  const custom = page.getByRole('button', {
    name: /^Custom mode: Opus 5\.5, effort Medium, video model chosen for this chat$/,
  });
  await expect(custom).toBeVisible();
  await page.reload();
  await expect(custom).toBeVisible({ timeout: 15_000 });
  await custom.click();
  await expect(page.getByRole('menuitemradio', { name: /^Custom/ })).toHaveAttribute('aria-checked', 'true');
  await page.getByRole('menuitemradio', { name: /^Pro/ }).click();
  const pro = page.getByRole('button', { name: /^Pro mode: Opus 5\.5, effort Medium, the agent chooses the rest$/ });
  await expect(pro).toBeVisible();
  await page.reload();
  await expect(pro).toBeVisible({ timeout: 15_000 });
  expect(problems.filter((p) => !p.includes('/api/agent/status'))).toEqual([]);
});
