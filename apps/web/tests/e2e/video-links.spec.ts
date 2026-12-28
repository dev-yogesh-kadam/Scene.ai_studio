// Shared video links (Task 3): one video's page, /v/<id>, for the people who may watch it; someone outside asks and is
// let in to that one video, and the page opens by itself; signed out, signing in comes back to the same video; the
// public link opens with no account, with the prompt and model only when the sender says so; the player by keyboard;
// phone width and both themes. The video is a small file uploaded to the project (no provider is asked).

import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { expect, test, type Browser, type Page } from '@playwright/test';
import { madeByModel } from './db';
import { project } from './seed';
import { signIn } from './signin';
import { watch } from './watch';

// Made-up people sign up here: their requests say they come from an address of their own (see links.spec.ts).
const ADDRESS = { 'cf-connecting-ip': `203.0.113.${1 + Math.floor(Math.random() * 250)}` };
test.use({ extraHTTPHeaders: ADDRESS });
test.describe.configure({ mode: 'serial' });

const CLIP = readFileSync(join(dirname(fileURLToPath(import.meta.url)), 'fixtures', 'clip.mp4'));
const PROMPT = 'A red fox runs through fresh snow at dawn';

type Place = { id: number; ref: string; video: number; other: number; pid: string };
let place: Place;

async function someone(page: Page, name: string) {
  const account = {
    email: `video-${Date.now()}-${Math.random().toString(36).slice(2, 6)}@local.test`,
    name,
    password: 'Video-person-2026-pass',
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

async function upload(page: Page, projectId: number, name: string) {
  const up = await page.request.post('/api/library/upload', {
    multipart: { file: { name, mimeType: 'video/mp4', buffer: CLIP }, project_id: String(projectId) },
  });
  expect(up.ok(), await up.text()).toBe(true);
  return ((await up.json()) as { id: number }).id;
}

const heading = (page: Page) => page.getByRole('heading', { level: 1, name: 'Fox run' });
const accessRequired = (page: Page) =>
  expect(page.getByRole('heading', { level: 1, name: 'Access required' })).toBeVisible({ timeout: 20_000 });

test.beforeAll(async ({ browser }) => {
  const page = await owner(browser);
  const made = await project(page, `Video links ${Date.now()}`);
  const video = await upload(page, made.id, 'Fox run.mp4');
  const other = await upload(page, made.id, 'Owl flight.mp4');
  madeByModel(video, 'Fox run', PROMPT, 'MiniMax H3');
  const info = (await (await page.request.get(`/api/library/${video}/share`)).json()) as { watch: string };
  place = { ...made, video, other, pid: info.watch.split('/')[2] };
  await page.context().close();
});

test('someone in the project sees the video with its project, model and prompt', async ({ browser, page }) => {
  const problems = watch(page);
  const person = await someone(page, 'Member person');
  const ownerPage = await owner(browser);
  const added = await ownerPage.request.post(`/api/projects/${place.id}/members`, {
    data: { people: [{ email: person.email, role: 'viewer' }] },
  });
  expect(added.ok()).toBe(true);
  await page.goto(`/v/${place.pid}`);
  await expect(heading(page)).toBeVisible({ timeout: 20_000 });
  await expect(page.getByText('MiniMax H3')).toBeVisible();
  await expect(page.getByText(PROMPT)).toBeVisible();
  await expect(page.getByRole('link', { name: 'Open in canvas' })).toHaveAttribute('href', `/canvas/${place.ref}`);
  await expect(page.getByRole('group', { name: 'Player' })).toBeVisible();
  expect(problems).toEqual([]);
});

test('an old /api/m link opened as a page lands on the video page', async ({ page }) => {
  await signIn(page, 'admin');
  await page.goto(`/api/m/${place.pid}`);
  await expect(heading(page)).toBeVisible({ timeout: 20_000 });
  expect(new URL(page.url()).pathname).toBe(`/v/${place.pid}`);
});

test('someone outside asks, is let in to this one video, and the page opens by itself', async ({ browser, page }) => {
  const person = await someone(page, 'Client person');
  await page.goto(`/v/${place.pid}`);
  await accessRequired(page);
  await expect(page.getByText('Fox run')).toHaveCount(0); // nothing of the video before access
  await page.getByRole('button', { name: 'Request access' }).click();
  await page.getByLabel('Note for the owner (optional)').fill('The client, for the review');
  await page.getByRole('button', { name: 'Send request' }).click();
  await expect(page.getByText("Request sent. If this link is right, the video's owner will see it.")).toBeVisible();

  // the owner approves it from the video's Share button on the canvas, "This video only"
  const ownerPage = await owner(browser);
  await ownerPage.goto(`/canvas/${place.ref}`);
  const share = ownerPage.getByRole('button', { name: 'Share Fox run' });
  await expect(share).toBeVisible({ timeout: 20_000 });
  await share.click();
  const dialog = ownerPage.getByRole('dialog', { name: 'Share Fox run' });
  await expect(dialog.getByText('wants to watch Fox run')).toBeVisible();
  await expect(dialog.getByText('The client, for the review')).toBeVisible();
  await expect(dialog.getByLabel(`What ${person.email} gets`)).toHaveValue('item');
  await dialog.getByRole('button', { name: 'Approve' }).click();
  await expect(dialog.getByText('Can watch this video')).toBeVisible();
  await expect(dialog.getByText(person.email)).toBeVisible();

  await expect(heading(page)).toBeVisible({ timeout: 20_000 }); // no reload: the live connection said so
  await expect(page.getByText(PROMPT)).toHaveCount(0); // nothing of the project
  await expect(page.getByRole('link', { name: 'Open in canvas' })).toHaveCount(0);
  await expect(page.getByText('MiniMax H3')).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Copy link' })).toBeVisible(); // the link, to pass on
  // and nothing else of the project: the other video is still Access required
  const other = (await (await ownerPage.request.get(`/api/library/${place.other}/share`)).json()) as { watch: string };
  await page.goto(other.watch);
  await accessRequired(page);
  // taken away while the page is open: it says Access required by itself
  await page.goto(`/v/${place.pid}`);
  await expect(heading(page)).toBeVisible({ timeout: 20_000 });
  const me = (await (await page.request.get('/api/auth/me')).json()) as { id: number };
  const removed = await ownerPage.request.delete(`/api/library/${place.video}/access/${me.id}`);
  expect(removed.ok(), await removed.text()).toBe(true);
  await accessRequired(page);
});

test('signed out, signing in comes back to the same video', async ({ page }) => {
  await page.context().clearCookies();
  await page.goto(`/v/${place.pid}`);
  await expect(page.getByText('Sign in to watch the shared video.')).toBeVisible();
  await page.getByPlaceholder('you@company.com').fill('e2e-admin@local.test');
  await page.getByPlaceholder('Your password').fill('E2E-test-2026-pass');
  await page.getByRole('button', { name: 'Sign in', exact: true }).click();
  await expect(heading(page)).toBeVisible({ timeout: 20_000 });
  expect(new URL(page.url()).pathname).toBe(`/v/${place.pid}`);
});

test('the public link opens with no account, the prompt and model only when the sender says so', async ({
  browser,
  page,
}) => {
  await signIn(page, 'admin');
  const made = await page.request.post(`/api/library/${place.video}/share`, { data: { days: 7 } });
  expect(made.ok(), await made.text()).toBe(true);
  const { path } = (await made.json()) as { path: string };
  const stranger = await (await browser.newContext()).newPage();
  const problems = watch(stranger);
  await stranger.goto(path);
  await expect(stranger).toHaveTitle('Shared video · Scene.ai');
  await expect(stranger.getByRole('heading', { level: 1, name: 'Fox run' })).toBeVisible();
  await expect(stranger.getByText(PROMPT)).toHaveCount(0);
  await expect(stranger.getByText('MiniMax H3')).toHaveCount(0);
  await expect(stranger.getByRole('button', { name: /^Share/ })).toBeVisible();
  await expect(stranger.getByRole('link', { name: 'Download video' })).toBeVisible();
  await expect(stranger.locator('header img[src="/img/logo.svg"]')).toBeVisible();
  await expect(stranger.getByRole('group', { name: 'Player' })).toBeVisible();
  // loading the page counted no view; the first play counts one, a second play none
  const views = async () =>
    ((await (await page.request.get(`/api/library/${place.video}/share`)).json()) as { public: { views: number } })
      .public.views;
  expect(await views()).toBe(0);
  const video = stranger.locator('video');
  expect(await video.evaluate((v: HTMLVideoElement) => v.paused)).toBe(true); // nothing plays by itself
  await stranger.getByRole('group', { name: 'Player' }).getByRole('button', { name: 'Play' }).click();
  await expect.poll(views).toBe(1);
  await stranger.getByRole('group', { name: 'Player' }).getByRole('button', { name: 'Pause' }).click();
  await stranger.getByRole('group', { name: 'Player' }).getByRole('button', { name: 'Play' }).click();
  await stranger.waitForTimeout(500);
  expect(await views()).toBe(1);

  // the sender turns on "Show prompt and model" and off "Allow download": the same address shows the change
  const changed = await page.request.put(`/api/library/${place.video}/share`, {
    data: { show_prompt: true, allow_download: false },
  });
  expect(changed.ok()).toBe(true);
  await stranger.reload();
  await expect(stranger.getByText(PROMPT)).toBeVisible();
  await expect(stranger.getByText('MiniMax H3')).toBeVisible();
  await expect(stranger.getByRole('link', { name: 'Download video' })).toHaveCount(0);
  expect(problems).toEqual([]);

  // turned off: the link says it doesn't work any more
  await page.request.delete(`/api/library/${place.video}/share`);
  await page.request.put(`/api/library/${place.video}/share`, { data: { allow_download: true } });
  await stranger.reload();
  await expect(stranger.getByRole('heading', { name: "This link doesn't work any more." })).toBeVisible();
  await stranger.context().close();
});

test('the player works by keyboard: Space plays and pauses, the arrows move 5 seconds', async ({ page }) => {
  await signIn(page, 'admin');
  await page.goto(`/v/${place.pid}`);
  await expect(heading(page)).toBeVisible({ timeout: 20_000 });
  const video = page.locator('video');
  await expect
    .poll(() => video.evaluate((v: HTMLVideoElement) => v.readyState), { timeout: 15_000 })
    .toBeGreaterThan(0);
  expect(await video.evaluate((v: HTMLVideoElement) => v.paused)).toBe(true); // nothing starts by itself
  await page.locator('body').click({ position: { x: 5, y: 5 } });
  await page.keyboard.press('Space');
  await expect.poll(() => video.evaluate((v: HTMLVideoElement) => !v.paused)).toBe(true);
  await expect(page.getByRole('button', { name: 'Pause', exact: true })).toBeVisible();
  await page.keyboard.press('Space');
  await expect.poll(() => video.evaluate((v: HTMLVideoElement) => v.paused)).toBe(true);
  // from 1.5 s in (the 10-second clip): → is 6.5 s exactly, ← back to 1.5 s
  await video.evaluate((v: HTMLVideoElement) => (v.currentTime = 1.5));
  await expect.poll(() => video.evaluate((v: HTMLVideoElement) => v.currentTime)).toBe(1.5);
  await page.keyboard.press('ArrowRight');
  await expect.poll(() => video.evaluate((v: HTMLVideoElement) => v.currentTime)).toBeCloseTo(6.5, 2);
  await page.keyboard.press('ArrowLeft');
  await expect.poll(() => video.evaluate((v: HTMLVideoElement) => v.currentTime)).toBeCloseTo(1.5, 2);
  // the timeline is a slider of its own, reached by Tab, and moves by the arrow keys
  const timeline = page.getByRole('slider', { name: 'Timeline' });
  await timeline.focus();
  await page.keyboard.press('End');
  await expect(timeline).toHaveAttribute('aria-valuenow', '10');
  await page.keyboard.press('Home');
  await expect(timeline).toHaveAttribute('aria-valuenow', '0');
  // mute, speed and full screen are there, each named
  await page.getByRole('button', { name: 'Mute' }).click();
  await expect(page.getByRole('button', { name: 'Unmute' })).toBeVisible();
  await page.getByLabel('Speed').selectOption('1.5');
  expect(await video.evaluate((v: HTMLVideoElement) => v.playbackRate)).toBe(1.5);
  // full screen shows the picture and its controls together, and its button says how to leave
  await page.getByRole('button', { name: 'Full screen' }).click();
  await expect(page.getByRole('button', { name: 'Exit full screen' })).toBeVisible();
  expect(await page.evaluate(() => !!document.fullscreenElement?.querySelector('video, [role="slider"]'))).toBe(true);
  await page.getByRole('button', { name: 'Exit full screen' }).click();
  await expect(page.getByRole('button', { name: 'Full screen' })).toBeVisible();
});

test('the file answers range requests with 206, so the timeline can seek', async ({ page }) => {
  await signIn(page, 'admin');
  const part = await page.request.get(`/api/v/${place.pid}/file`, { headers: { Range: 'bytes=0-99' } });
  expect(part.status()).toBe(206);
  expect((await part.body()).length).toBe(100);
});

test('at phone width the video comes first, then its controls, then the details; light and dark', async ({ page }) => {
  await signIn(page, 'admin');
  await page.setViewportSize({ width: 390, height: 844 });
  const grounds: string[] = [];
  for (const scheme of ['light', 'dark'] as const) {
    await page.emulateMedia({ colorScheme: scheme });
    await page.goto(`/v/${place.pid}`);
    await expect(heading(page)).toBeVisible({ timeout: 20_000 });
    const video = await page.locator('video').boundingBox();
    const bar = await page.getByRole('group', { name: 'Player' }).boundingBox();
    const title = await heading(page).boundingBox();
    expect(video && bar && title).toBeTruthy();
    expect(video!.y).toBeLessThan(bar!.y);
    expect(bar!.y).toBeLessThan(title!.y);
    const wide = await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1);
    expect(wide).toBe(true); // no sideways scroll
    grounds.push(
      await page.evaluate(() => {
        const of = (el: Element) => getComputedStyle(el).backgroundColor;
        const body = of(document.body);
        return body === 'rgba(0, 0, 0, 0)' ? of(document.documentElement) : body;
      }),
    );
  }
  expect(grounds[0]).not.toBe(grounds[1]); // the light theme and the dark one really differ
  // wide: details on the left, the video on the right
  await page.setViewportSize({ width: 1400, height: 900 });
  await page.goto(`/v/${place.pid}`);
  await expect(heading(page)).toBeVisible({ timeout: 20_000 });
  const video = await page.locator('video').boundingBox();
  const title = await heading(page).boundingBox();
  expect(title!.x).toBeLessThan(video!.x);
});
