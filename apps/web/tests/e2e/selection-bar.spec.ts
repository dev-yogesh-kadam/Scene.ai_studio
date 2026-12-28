// The bar of a selected frame and the video's Share (Task 3 extras): icon buttons fixed under the frame (Task 19: part
// of the canvas, as wide as the frame, under its line of facts at every zoom, also at the screen's edge); by keyboard;
// in both tools, following the frame; Info opens the viewer (Made by, ratio, Share); a viewer's buttons; one Share per
// frame; and the public link's choices made in the Share dialog.

import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { expect, test, type Browser, type Page } from '@playwright/test';
import { madeByModel } from './db';
import { project } from './seed';
import { signIn } from './signin';

const ADDRESS = { 'cf-connecting-ip': `198.51.100.${1 + Math.floor(Math.random() * 250)}` };
test.use({ extraHTTPHeaders: ADDRESS });
test.describe.configure({ mode: 'serial' });

const CLIP = readFileSync(join(dirname(fileURLToPath(import.meta.url)), 'fixtures', 'clip.mp4'));
const PROMPT = 'Lanterns drift over a dark river';

type Box = { x: number; y: number; width: number; height: number };
let place: { id: number; ref: string; video: number };

const overlap = (a: Box, b: Box) =>
  a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height;
const frame = (page: Page) => page.locator('[data-picture][title="Lantern river"]').first();
const bar = (page: Page) => page.getByRole('toolbar', { name: /^Actions for/ });
const slate = (page: Page) =>
  frame(page)
    .locator('div', { hasText: /video ·/ })
    .last();

async function owner(browser: Browser) {
  const page = await (await browser.newContext({ extraHTTPHeaders: ADDRESS })).newPage();
  await signIn(page, 'admin');
  return page;
}

async function openCanvas(page: Page) {
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto(`/canvas/${place.ref}`);
  await expect(frame(page)).toBeVisible({ timeout: 20_000 });
  const panel = page.getByRole('complementary', { name: 'Make something' });
  if (await panel.isVisible()) {
    await page.keyboard.press('Control+j');
    await expect(panel).toBeHidden();
  }
  await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
}

/** The bar is fixed under the frame (Task 19): its left edge on the frame's, as wide as the frame, below its line of
 *  facts, clear of its play button. (No longer kept on screen: it is part of the canvas, like the frame.) */
async function expectClear(page: Page) {
  // measured at once, so a board still gliding moves both the same
  const { at, picture, play, facts } = await page.evaluate(() => {
    const box = (el: Element | null | undefined) => {
      if (!el) return null;
      const r = el.getBoundingClientRect();
      return { x: r.left, y: r.top, width: r.width, height: r.height };
    };
    const el = document.querySelector('[data-picture][title="Lantern river"]');
    return {
      at: box(document.querySelector('[data-selection-bar]'))!,
      picture: box(el)!,
      play: box(el?.querySelector('[data-play]')),
      facts: box(el?.querySelector('[data-slate]')),
    };
  });
  expect(play && facts).toBeTruthy();
  expect(overlap(at, play!)).toBe(false);
  expect(overlap(at, facts!)).toBe(false);
  expect(Math.abs(at.x - picture.x)).toBeLessThanOrEqual(1);
  expect(Math.abs(at.width - picture.width)).toBeLessThanOrEqual(1);
  expect(at.y).toBeGreaterThanOrEqual(picture.y + picture.height - 0.5); // under the frame and its facts
  expect(at.y - (picture.y + picture.height)).toBeLessThanOrEqual((at.width / 240) * 16 + 1); // close under them
  return { at, picture };
}

/** Drag the board with the hand by (dx, dy). */
async function pan(page: Page, dx: number, dy: number) {
  const x = 640;
  const y = 120;
  await page.mouse.move(x, y);
  await page.mouse.down();
  for (let i = 1; i <= 10; i++) await page.mouse.move(x + (dx * i) / 10, y + (dy * i) / 10);
  await page.mouse.up();
}

test.beforeAll(async ({ browser }) => {
  const page = await owner(browser);
  const made = await project(page, `Selection bar ${Date.now()}`);
  const up = await page.request.post('/api/library/upload', {
    multipart: {
      file: { name: 'Lantern river.mp4', mimeType: 'video/mp4', buffer: CLIP },
      project_id: String(made.id),
    },
  });
  expect(up.ok(), await up.text()).toBe(true);
  const video = ((await up.json()) as { id: number }).id;
  madeByModel(video, 'Lantern river', PROMPT, 'MiniMax H3');
  place = { ...made, video };
  await page.context().close();
});

test('one Share per frame: on the line under it, then in the bar once it is selected', async ({ page }) => {
  await signIn(page, 'admin');
  await openCanvas(page);
  await expect(frame(page).getByRole('button', { name: 'Share Lantern river' })).toHaveCount(1);
  await expect(bar(page)).toHaveCount(0);
  await frame(page).click();
  await expect(bar(page)).toBeVisible();
  await expect(frame(page).getByRole('button', { name: /^Share/ })).toHaveCount(0);
  await expect(bar(page).getByRole('button', { name: 'Share' })).toHaveCount(1);
  for (const name of ['Info', 'Re-run', 'Share', 'Download', 'More'])
    await expect(bar(page).getByRole('button', { name, exact: true })).toBeVisible();
});

test('the bar sits under the frame, also at the bottom edge, at every zoom, and follows it in pan', async ({
  page,
}) => {
  await signIn(page, 'admin');
  await openCanvas(page);
  await frame(page).click();
  const first = await expectClear(page);
  expect(first.at.y).toBeGreaterThan(first.picture.y + first.picture.height); // under it, below its line of facts
  const facts = (await slate(page).boundingBox()) as Box;
  expect(overlap(first.at, facts)).toBe(false);
  // a shot on the open canvas: the bar inside its lane (the lane takes in the bar's room)
  const lane = await page.evaluate(() => {
    // the lane behind the shots: the element of the class "lane" (not lane-divider or lane-over)
    const el = [...document.querySelectorAll('[class*="lane"]')].find((e) =>
      [...e.classList].some((c) => /(^|_)lane(_|$)/.test(c)),
    )!;
    const r = el.getBoundingClientRect();
    return { x: r.left, y: r.top, width: r.width, height: r.height };
  });
  expect(first.at.y + first.at.height).toBeLessThanOrEqual(lane.y + lane.height + 0.5);
  expect(first.at.x).toBeGreaterThanOrEqual(lane.x);

  // the frame at the bottom edge of the screen: the bar stays under it (Task 19: it never moves to another side)
  await page.keyboard.press('h');
  const view = page.viewportSize()!;
  await pan(page, 0, view.height - 120 - (first.picture.y + first.picture.height));
  await page.keyboard.press('v');
  await page.waitForTimeout(800);
  const low = await expectClear(page);
  expect(low.at.y).toBeGreaterThan(low.picture.y + low.picture.height); // still under the frame

  // two zooms: 100% and much nearer; the bar stays under the frame, as wide as it
  await page.keyboard.press('0');
  await expectClear(page);
  await page.getByRole('button', { name: 'Zoom in' }).click();
  await page.getByRole('button', { name: 'Zoom in' }).click();
  await page.waitForTimeout(400);
  await expectClear(page);
  // so near that the frame fills the screen: the bar is still under it, clear of its play button and facts
  await page.keyboard.press('Shift+2'); // zoom to the selection
  await page.waitForTimeout(600);
  for (let i = 0; i < 6; i++) await page.getByRole('button', { name: 'Zoom in' }).click();
  await page.waitForTimeout(600);
  await expectClear(page);
  await page.keyboard.press('1'); // fit
  await page.waitForTimeout(1200);

  // in pan, the bar follows the frame as the board moves
  await page.keyboard.press('h');
  const before = await expectClear(page);
  await pan(page, 60, -40);
  await page.waitForTimeout(800); // a flicked board carries on a little, then settles
  const after = (await bar(page).boundingBox()) as Box;
  const moved = (await frame(page).boundingBox()) as Box;
  expect(moved.x - before.picture.x).toBeGreaterThan(50); // the board moved
  expect(Math.abs(after.x - before.at.x - (moved.x - before.picture.x))).toBeLessThan(2); // and the bar with it
  expect(Math.abs(after.y - before.at.y - (moved.y - before.picture.y))).toBeLessThan(2);
  await page.keyboard.press('v');
});

test('by keyboard: Info opens the viewer, More opens its menu and Escape gives the focus back', async ({ page }) => {
  await signIn(page, 'admin');
  await openCanvas(page);
  await frame(page).click();
  const more = bar(page).getByRole('button', { name: 'More', exact: true });
  await more.focus();
  await page.keyboard.press('Enter');
  const menu = page.getByRole('menu');
  await expect(menu.getByRole('menuitem', { name: /Add to NeuralCore/ })).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(menu).toHaveCount(0);
  await expect(more).toBeFocused();

  await bar(page).getByRole('button', { name: 'Info', exact: true }).focus();
  await page.keyboard.press('Enter');
  const viewer = page.getByRole('dialog', { name: 'Viewer' });
  await expect(viewer).toBeVisible();
  await expect(viewer.getByText(PROMPT)).toBeVisible();
  await expect(viewer.getByText('MiniMax H3')).toBeVisible();
  await expect(viewer.getByText('320 × 180 · 16:9')).toBeVisible(); // the ratio beside the size
  await expect(viewer.getByRole('button', { name: 'Share' })).toBeVisible();
  await viewer.getByRole('button', { name: 'Share' }).click();
  await expect(page.getByRole('dialog', { name: 'Share Lantern river' })).toBeVisible();
});

test("a viewer's bar: Info, Share and Download only", async ({ browser, page }) => {
  const person = {
    email: `bar-viewer-${Date.now()}@local.test`,
    name: 'Bar viewer',
    password: 'Bar-viewer-2026-pass',
  };
  const made = await page.request.post('/api/auth/register', { data: person });
  expect(made.ok(), await made.text()).toBe(true);
  const ownerPage = await owner(browser);
  await ownerPage.request.post(`/api/projects/${place.id}/members`, {
    data: { people: [{ email: person.email, role: 'viewer' }] },
  });
  await openCanvas(page);
  await frame(page).click();
  await expect(bar(page)).toBeVisible();
  await expectClear(page); // the same place under the frame, three buttons sharing its width
  for (const name of ['Info', 'Share', 'Download'])
    await expect(bar(page).getByRole('button', { name, exact: true })).toBeVisible();
  for (const name of ['Re-run', 'More'])
    await expect(bar(page).getByRole('button', { name, exact: true })).toHaveCount(0);
  // a viewer copies the link, and sees no public link or download switch
  await bar(page).getByRole('button', { name: 'Share', exact: true }).click();
  const dialog = page.getByRole('dialog', { name: 'Share Lantern river' });
  await expect(dialog.getByRole('button', { name: 'Copy link' })).toBeVisible();
  await expect(dialog.getByText('Anyone with the link')).toHaveCount(0);
  await expect(dialog.getByText('Allow download')).toHaveCount(0);
});

test('the Share dialog makes a public link with or without the prompt, shown once, then its state', async ({
  browser,
  page,
}) => {
  await signIn(page, 'admin');
  await openCanvas(page);
  await frame(page).getByRole('button', { name: 'Share Lantern river' }).click();
  const dialog = page.getByRole('dialog', { name: 'Share Lantern river' });
  await dialog.getByText('Anyone with the link').click();
  await expect(dialog.getByLabel('Link ends after')).toHaveValue('30');
  await dialog.getByLabel('Link ends after').selectOption('7');
  await expect(dialog.getByRole('switch', { name: 'Show prompt and model' })).not.toBeChecked();
  await dialog.getByRole('button', { name: 'Create public link' }).click();
  await expect(dialog.getByText('Copy it now: this link is shown only once.')).toBeVisible();
  await expect(dialog.getByRole('status').getByText(/^Public link on, ends .+, 0 views$/)).toBeVisible();
  const link = await (async () => {
    await page.context().grantPermissions(['clipboard-read', 'clipboard-write']);
    await dialog.getByRole('button', { name: 'Copy link' }).first().click();
    return page.evaluate(() => navigator.clipboard.readText());
  })();
  expect(link).toMatch(/\/s\/[\w-]+$/);
  const stranger = await (await browser.newContext()).newPage();
  await stranger.goto(link);
  await expect(stranger.getByRole('heading', { level: 1, name: 'Lantern river' })).toBeVisible();
  await expect(stranger.getByText(PROMPT)).toHaveCount(0);
  // the prompt turned on for the live link: the same address shows it
  await dialog.getByRole('switch', { name: 'Show prompt and model' }).click(); // saved, then shown on
  await expect(dialog.getByRole('switch', { name: 'Show prompt and model' })).toBeChecked();
  await stranger.reload();
  await expect(stranger.getByText(PROMPT)).toBeVisible();
  await expect(stranger.getByText('MiniMax H3')).toBeVisible();
  // Turn off ends it for everyone
  await dialog.getByRole('button', { name: 'Turn off' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Turn off' }).last().click();
  await expect(dialog.getByRole('button', { name: 'Copy link' })).toBeVisible();
  await stranger.reload();
  await expect(stranger.getByRole('heading', { name: "This link doesn't work any more." })).toBeVisible();
  await stranger.context().close();
});
