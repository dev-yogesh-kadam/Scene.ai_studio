// Task 46B: the canvas loads light. Its list (GET /api/library?all=1&view=canvas) has no prompt; a double click opens
// the viewer at once and the prompt fills in when the one item comes; a frame selected for a moment is asked for ahead;
// Re-run hands the item to Create by its id; a frame's poster address names the file's version.

import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { expect, test, type Page } from '@playwright/test';
import { madeByModel } from './db';
import { project } from './seed';
import { signIn } from './signin';
import { watch } from './watch';

const ADDRESS = { 'cf-connecting-ip': `198.51.100.${1 + Math.floor(Math.random() * 250)}` };
test.use({ extraHTTPHeaders: ADDRESS });
test.describe.configure({ mode: 'serial' });

const CLIP = readFileSync(join(dirname(fileURLToPath(import.meta.url)), 'fixtures', 'clip.mp4'));
const PROMPT = 'Paper boats drift past a lighthouse at dusk';

let place: { id: number; ref: string; video: number };
const frame = (page: Page) => page.locator('[data-picture][title="Paper boats"]').first();

test.beforeAll(async ({ browser }) => {
  const page = await (await browser.newContext({ extraHTTPHeaders: ADDRESS })).newPage();
  await signIn(page, 'admin');
  const made = await project(page, `Light canvas ${Date.now()}`);
  const up = await page.request.post('/api/library/upload', {
    multipart: { file: { name: 'Paper boats.mp4', mimeType: 'video/mp4', buffer: CLIP }, project_id: String(made.id) },
  });
  expect(up.ok(), await up.text()).toBe(true);
  const video = ((await up.json()) as { id: number }).id;
  madeByModel(video, 'Paper boats', PROMPT, 'MiniMax H3');
  place = { ...made, video };
  await page.context().close();
});

test('the canvas list is light; the viewer fills the prompt from the one item; Re-run goes by id', async ({ page }) => {
  const problems = watch(page);
  await signIn(page, 'admin');
  const lists: string[] = [];
  const ones: string[] = [];
  page.on('response', (r) => {
    const url = new URL(r.url());
    if (url.pathname === '/api/library' && url.searchParams.get('view') === 'canvas') lists.push(url.search);
    if (url.pathname === `/api/library/${place.video}`) ones.push(url.search);
  });
  const listed = page.waitForResponse(
    (r) => new URL(r.url()).pathname === '/api/library' && new URL(r.url()).searchParams.get('view') === 'canvas',
  );
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto(`/canvas/${place.ref}`);
  const body = await (await listed).text();
  expect(body).not.toContain(PROMPT);
  expect(JSON.parse(body).items.map((i: { id: number }) => i.id)).toContain(place.video);
  await expect(frame(page)).toBeVisible({ timeout: 20_000 });
  // the frame's poster names its version
  await expect(frame(page).locator('img').first()).toHaveAttribute('src', /\/api\/library\/\d+\/poster\?v=\d+-/);

  // the viewer opens at once and fills in the prompt
  await frame(page).dblclick();
  const viewer = page.getByRole('dialog', { name: 'Viewer' });
  await expect(viewer).toBeVisible();
  await expect(viewer.getByText(PROMPT)).toBeVisible();
  await expect(viewer.getByText('MiniMax H3')).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(viewer).toBeHidden();

  // selected for a moment: already kept, so Info and Re-run ask for nothing more than once
  await frame(page).click();
  const bar = page.getByRole('toolbar', { name: /^Actions for/ });
  await bar.getByRole('button', { name: 'Info', exact: true }).click();
  await expect(viewer.getByText(PROMPT)).toBeVisible();
  await page.keyboard.press('Escape');
  expect(ones.length).toBeLessThanOrEqual(2);
  await frame(page).click();
  await page
    .getByRole('toolbar', { name: /^Actions for/ })
    .getByRole('button', { name: 'Re-run', exact: true })
    .click();
  await expect(page).toHaveURL(new RegExp(`/create\\?rerun=${place.video}`));
  expect(lists.length).toBeGreaterThan(0);
  expect(problems).toEqual([]);
});
