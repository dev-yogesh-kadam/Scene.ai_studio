// Task 57A: shot approval, locking and comparing, on the canvas. States from the selection bar's More menu and from
// the viewer; the mark on the frame; the filter dims the others and moves nothing; approving another take of a shot
// asks first and moves the approval; deleting (binning) an approved item is refused with a clear message, on the page
// and straight to the server; Compare opens with two pictures. The canvas is made of uploaded pictures (no model is
// asked). Pictures go to SCENE_SHOTS_DIR (else test-results/shots-57), dark and light, 1920 and 1280 px wide.

import { mkdirSync, readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { expect, test, type Locator, type Page } from '@playwright/test';
import { shotOf } from './db';
import { project } from './seed';
import { signIn } from './signin';

const ADDRESS = { 'cf-connecting-ip': `203.0.113.${1 + Math.floor(Math.random() * 250)}` };
test.use({ extraHTTPHeaders: ADDRESS });
test.describe.configure({ mode: 'serial' }); // one canvas, built up step by step

const SHOTS = process.env.SCENE_SHOTS_DIR || join('test-results', 'shots-57');
const HERE = dirname(fileURLToPath(import.meta.url));
const PICTURE = readFileSync(join(HERE, 'fixtures', 'shape-4x3.png'));

/** The page as it is, at 1920 and 1280 px, dark and light. */
async function shots(page: Page, name: string) {
  mkdirSync(SHOTS, { recursive: true });
  const was = page.viewportSize();
  for (const width of [1920, 1280]) {
    await page.setViewportSize({ width, height: 1000 });
    for (const theme of ['dark', 'light'] as const) {
      await page.emulateMedia({ colorScheme: theme, reducedMotion: 'reduce' });
      await page.evaluate((t) => {
        document.documentElement.dataset.theme = t;
      }, theme);
      await page.waitForTimeout(150);
      await page.screenshot({ path: join(SHOTS, `${name}-${width}-${theme}.png`) });
    }
  }
  if (was) await page.setViewportSize(was);
}

async function upload(page: Page, projectId: number, name: string) {
  const up = await page.request.post('/api/library/upload', {
    multipart: { file: { name: `${name}.png`, mimeType: 'image/png', buffer: PICTURE }, project_id: String(projectId) },
  });
  expect(up.ok(), await up.text()).toBe(true);
  return ((await up.json()) as { id: number }).id;
}

const frame = (page: Page, id: number) => page.locator(`[data-frame="${id}"]`);
const bar = (page: Page) => page.locator('[data-selection-bar]');
const at = (el: Locator) =>
  el.evaluate((node) => [parseFloat((node as HTMLElement).style.left), parseFloat((node as HTMLElement).style.top)]);
const stateOf = async (page: Page, id: number) =>
  ((await (await page.request.get(`/api/library/${id}/state`)).json()) as { state: string }).state;

async function more(page: Page, row: string) {
  await bar(page).getByRole('button', { name: 'More' }).click();
  await page.getByRole('menuitem', { name: row, exact: true }).click();
}

let place: { id: number; ref: string };
const ids: Record<string, number> = {};

test.beforeAll(async ({ browser }) => {
  const page = await (await browser.newContext({ extraHTTPHeaders: ADDRESS })).newPage();
  await signIn(page, 'admin'); // the organization's Owner: every state
  place = await project(page, `Approval ${Date.now()}`);
  for (const name of ['Take A', 'Take B', 'Take C', 'Poster']) ids[name] = await upload(page, place.id, name);
  for (const name of ['Take A', 'Take B', 'Take C']) shotOf(ids[name], 1); // three takes of shot 1
  await page.close();
});

async function open(page: Page) {
  await signIn(page, 'admin');
  await page.setViewportSize({ width: 1600, height: 1000 });
  await page.goto(`/canvas/${place.ref}`);
  await expect(frame(page, ids['Take A'])).toBeVisible({ timeout: 20_000 });
  const panel = page.getByRole('complementary', { name: 'Make something' });
  if (await panel.isVisible()) {
    await page.keyboard.press('Control+j');
    await expect(panel).toBeHidden();
  }
  await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
}

test('a state from the More menu shows on the frame; approving another take asks first and moves it', async ({
  page,
}) => {
  await open(page);
  await frame(page, ids['Take A']).click();
  await more(page, 'Approve');
  await expect(frame(page, ids['Take A'])).toHaveAttribute('data-state', 'approved');
  await expect(frame(page, ids['Take A']).getByText('Approved')).toBeVisible();
  expect(await stateOf(page, ids['Take A'])).toBe('approved');

  await page.keyboard.press('Escape');
  await frame(page, ids['Take B']).click();
  await more(page, 'Approve');
  const question = page.getByRole('dialog', { name: 'Approve this take instead?' });
  await expect(question).toBeVisible();
  await expect(question).toContainText('Take A');
  await question.getByRole('button', { name: 'Approve this one' }).click();
  await expect(frame(page, ids['Take B'])).toHaveAttribute('data-state', 'approved');
  await expect(frame(page, ids['Take A'])).not.toHaveAttribute('data-state', 'approved');
  expect(await stateOf(page, ids['Take A'])).toBe('draft');
  // the approved take of the shot comes first in its row
  const [bx] = await at(frame(page, ids['Take B']));
  const [cx] = await at(frame(page, ids['Take C']));
  expect(bx).toBeLessThan(cx);

  // several frames at once: Request changes with one note
  await page.keyboard.press('Escape');
  await frame(page, ids['Take A']).click();
  await frame(page, ids['Take C']).click({ modifiers: ['Shift'] });
  await bar(page).getByRole('button', { name: 'More' }).click();
  await page.getByRole('menuitem', { name: /^Request changes/ }).click();
  const note = page.getByRole('dialog', { name: 'What should change?' });
  await note.getByRole('textbox').fill('Warmer light on the face');
  await note.getByRole('button', { name: 'Request changes' }).click();
  await expect(frame(page, ids['Take A'])).toHaveAttribute('data-state', 'changes');
  await expect(frame(page, ids['Take C'])).toHaveAttribute('data-state', 'changes');
});

test('the viewer shows the state with its note and history, and sets it', async ({ page }) => {
  await open(page);
  await frame(page, ids['Take C']).dblclick();
  const viewer = page.getByRole('dialog', { name: 'Viewer' });
  await expect(viewer).toBeVisible();
  // the state's badge (the history below names the state too)
  await expect(viewer.locator('[data-state="changes"]')).toHaveText('Changes requested');
  await expect(viewer.getByRole('paragraph').filter({ hasText: 'Warmer light on the face' })).toBeVisible();
  await shots(page, 'viewer-state');
  await viewer.getByRole('button', { name: 'Ready for review', exact: true }).click();
  await expect(viewer.getByText('Ready for review', { exact: true }).first()).toBeVisible();
  await viewer.getByText(/^History/).click();
  await expect(viewer.getByRole('listitem')).toHaveCount(2);
  await page.keyboard.press('Escape');
  await expect(frame(page, ids['Take C'])).toHaveAttribute('data-state', 'review');
});

test('deleting an approved item is refused with a clear message, on the page and straight to the server', async ({
  page,
}) => {
  await open(page);
  await frame(page, ids['Take B']).click();
  await page.keyboard.press('Delete');
  await expect(page.getByRole('status').filter({ hasText: 'approved, so locked' })).toBeVisible();
  await expect(frame(page, ids['Take B'])).toBeVisible();
  const refused = await page.request.delete(`/api/library/${ids['Take B']}`); // the bin, straight
  expect(refused.status()).toBe(409);
  expect(((await refused.json()) as { detail: string }).detail).toContain('locked');
  const moved = await page.request.put(`/api/library/${ids['Take B']}`, { data: { project_id: null } });
  expect(moved.status()).toBe(409);
  expect(await stateOf(page, ids['Take B'])).toBe('approved');
});

test('the filter dims the frames of other states and moves nothing', async ({ page }) => {
  await open(page);
  const all = Object.values(ids);
  const before = await Promise.all(all.map((id) => at(frame(page, id))));
  await page.getByRole('button', { name: 'Show: All' }).click();
  await page.getByRole('menuitemradio', { name: 'Approved' }).click();
  const opacity = (id: number) => frame(page, id).evaluate((node) => Number(getComputedStyle(node).opacity));
  await expect.poll(() => opacity(ids['Take A'])).toBeLessThan(0.5);
  expect(await opacity(ids['Take B'])).toBe(1);
  expect(await opacity(ids['Poster'])).toBeLessThan(0.5);
  expect(await Promise.all(all.map((id) => at(frame(page, id))))).toEqual(before);
  await shots(page, 'canvas-filter-approved');
  await page.getByRole('button', { name: 'Show: Approved' }).click();
  await page.getByRole('menuitemradio', { name: 'All' }).click();
  await expect.poll(() => opacity(ids['Take A'])).toBe(1);
  await shots(page, 'canvas-marks');
});

test('Compare opens two pictures side by side and zooms both together', async ({ page }) => {
  await open(page);
  await frame(page, ids['Take B']).click();
  await frame(page, ids['Poster']).click({ modifiers: ['Shift'] });
  await more(page, 'Compare');
  const compare = page.getByRole('dialog', { name: 'Compare' });
  await expect(compare).toBeVisible();
  await expect(compare.getByRole('img')).toHaveCount(2);
  await expect(compare.getByText('Approved', { exact: true })).toBeVisible();
  await page.keyboard.press('+');
  await expect(compare.locator('[data-view]').first()).toHaveAttribute('data-view', /^1\.25,/);
  await expect(compare.locator('[data-view]').last()).toHaveAttribute('data-view', /^1\.25,/);
  await page.keyboard.press('0');
  await shots(page, 'compare');
  await page.keyboard.press('Escape');
  await expect(compare).toBeHidden();
});
