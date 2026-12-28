// Pictures of the shared-video pages and dialogs (Task 3), wide and at phone width, light and dark, with made-up people
// only: the /v page, Access required, the video's Share dialog, the bar of a selected frame, the viewer, and the public
// link's page and its ended page. Saved in SCENE_SHOTS_DIR (else test-results/shots) for the report; each picture is
// also a check that the page draws without an error in both themes.

import { mkdirSync, readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { expect, test, type Page } from '@playwright/test';
import { madeByModel } from './db';
import { project } from './seed';
import { signIn } from './signin';
import { watch } from './watch';

const ADDRESS = { 'cf-connecting-ip': `192.0.2.${1 + Math.floor(Math.random() * 250)}` };
test.use({ extraHTTPHeaders: ADDRESS });
test.describe.configure({ mode: 'serial' });

const HERE = dirname(fileURLToPath(import.meta.url));
const CLIP = readFileSync(join(HERE, 'fixtures', 'clip.mp4'));
const SHOTS = process.env.SCENE_SHOTS_DIR || join(HERE, '..', '..', 'test-results', 'shots');
const SIZES = { wide: { width: 1440, height: 900 }, phone: { width: 390, height: 844 } };
const THEMES = ['light', 'dark'] as const;

let place: { id: number; ref: string; video: number; pid: string; link: string };

/** Draws `name` four times (wide and phone, light and dark) and saves each. `expected`: errors the page is meant to
 *  log (the 404 behind Access required, an ended link's page). */
async function each(page: Page, name: string, draw: () => Promise<void>, expected?: RegExp) {
  const problems = watch(page);
  for (const [size, viewport] of Object.entries(SIZES))
    for (const theme of THEMES) {
      await page.setViewportSize(viewport);
      await page.emulateMedia({ colorScheme: theme, reducedMotion: 'reduce' });
      await draw();
      await page.waitForTimeout(300);
      await page.screenshot({ path: join(SHOTS, `${name}-${size}-${theme}.png`) });
    }
  expect(problems.filter((p) => !expected?.test(p))).toEqual([]);
}

test.beforeAll(async ({ browser }) => {
  mkdirSync(SHOTS, { recursive: true });
  const page = await (await browser.newContext({ extraHTTPHeaders: ADDRESS })).newPage();
  await signIn(page, 'admin');
  const made = await project(page, `Shots ${Date.now()}`);
  const up = await page.request.post('/api/library/upload', {
    multipart: { file: { name: 'Harbour dawn.mp4', mimeType: 'video/mp4', buffer: CLIP }, project_id: String(made.id) },
  });
  expect(up.ok()).toBe(true);
  const video = ((await up.json()) as { id: number }).id;
  madeByModel(video, 'Harbour dawn', 'Fishing boats leave a misty harbour at dawn, slow dolly forward', 'MiniMax H3');
  const share = await page.request.post(`/api/library/${video}/share`, { data: { days: 30, show_prompt: true } });
  const { path, watch: at } = (await share.json()) as { path: string; watch: string };
  place = { ...made, video, pid: at.split('/')[2], link: path };
  await page.context().close();
});

test('the video page', async ({ page }) => {
  await signIn(page, 'admin');
  await each(page, 'v-page', async () => {
    await page.goto(`/v/${place.pid}`);
    await expect(page.getByRole('heading', { level: 1, name: 'Harbour dawn' })).toBeVisible({ timeout: 20_000 });
  });
});

test('Access required for a video', async ({ page }) => {
  const made = await page.request.post('/api/auth/register', {
    data: { email: `shots-${Date.now()}@local.test`, name: 'Sam Example', password: 'Shots-person-2026-pass' },
  });
  expect(made.ok()).toBe(true);
  await each(
    page,
    'v-access-required',
    async () => {
      await page.goto(`/v/${place.pid}`);
      await expect(page.getByRole('heading', { level: 1, name: 'Access required' })).toBeVisible({ timeout: 20_000 });
    },
    /404 \(Not Found\) \S+\/api\/v\//,
  );
});

test('signed out at a video link', async ({ page }) => {
  await each(page, 'v-sign-in', async () => {
    await page.goto(`/v/${place.pid}`);
    await expect(page.getByText('Sign in to watch the shared video.')).toBeVisible({ timeout: 20_000 });
  });
});

test("the video's Share dialog, the bar of a selected frame and the viewer", async ({ page }) => {
  await signIn(page, 'admin');
  const open = async () => {
    await page.goto(`/canvas/${place.ref}`);
    const frame = page.locator('[data-picture][title="Harbour dawn"]').first();
    await expect(frame).toBeVisible({ timeout: 20_000 });
    const panel = page.getByRole('complementary', { name: 'Make something' });
    if (await panel.isVisible()) await page.keyboard.press('Control+j');
    return frame;
  };
  await each(page, 'canvas-selection-bar', async () => {
    const frame = await open();
    await frame.click();
    await expect(page.getByRole('toolbar', { name: /^Actions for/ })).toBeVisible();
  });
  await each(page, 'share-dialog', async () => {
    const frame = await open();
    await frame.getByRole('button', { name: 'Share Harbour dawn' }).click();
    await expect(page.getByRole('dialog', { name: 'Share Harbour dawn' }).getByText(/^Public link on/)).toBeVisible();
  });
  await each(page, 'viewer', async () => {
    const frame = await open();
    await frame.click();
    await page
      .getByRole('toolbar', { name: /^Actions for/ })
      .getByRole('button', { name: 'Info' })
      .click();
    await expect(page.getByRole('dialog', { name: 'Viewer' })).toBeVisible();
  });
});

test("the public link's page, and its page once ended", async ({ browser }) => {
  const page = await (await browser.newContext()).newPage();
  await each(page, 's-public-page', async () => {
    await page.goto(place.link);
    await expect(page.getByRole('heading', { level: 1, name: 'Harbour dawn' })).toBeVisible();
  });
  await each(
    page,
    's-link-ended',
    async () => {
      await page.goto('/s/this-link-has-ended');
      await expect(page.getByRole('heading', { name: "This link doesn't work any more." })).toBeVisible();
    },
    /404 \(Not Found\) \S+\/s\//,
  );
  await page.context().close();
});
