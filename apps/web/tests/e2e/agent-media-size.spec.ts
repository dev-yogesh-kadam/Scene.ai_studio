// A video or a picture a reply hands over ([[show:item:12]], Task 20 Part 1): the card is as wide as the file in its
// own shape, inside 360 x 320 and never wider than the panel, with no black bars; its buttons are icons that fit a
// 180 px card and each still does its job; a sound card stays as it was. Small clips made with ffmpeg (fixtures/
// shape-*.mp4, shape-4x3.png): no model is asked and nothing is made. Pictures (normal and expanded panel, and a
// 320 px one) go to SCENE_SHOTS_DIR.

import { mkdirSync, readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { expect, test, type Locator, type Page } from '@playwright/test';
import { runSql } from './db';
import { project } from './seed';
import { signIn } from './signin';
import { watch } from './watch';

const HERE = dirname(fileURLToPath(import.meta.url));
const SHOTS = process.env.SCENE_SHOTS_DIR || join(HERE, '..', '..', 'test-results', 'shots');
const FIXTURE = (name: string) => readFileSync(join(HERE, 'fixtures', name));

type Seeded = { ref: string; id: number; ids: Record<string, number>; asset: number };
const CLIPS = {
  wide: { file: 'shape-16x9.mp4', w: 640, h: 360, kind: 'video', type: 'video/mp4' },
  tall: { file: 'shape-9x16.mp4', w: 360, h: 640, kind: 'video', type: 'video/mp4' },
  square: { file: 'shape-1x1.mp4', w: 400, h: 400, kind: 'video', type: 'video/mp4' },
  picture: { file: 'shape-4x3.png', w: 480, h: 360, kind: 'image', type: 'image/png' },
  sound: { file: 'hover-sound.ogg', w: 0, h: 0, kind: 'audio', type: 'audio/ogg' },
} as const;
type Clip = keyof typeof CLIPS;

const LONG = Array.from({ length: 14 }, (_, i) => `Line ${i + 1} of the notes on the cut, so the chat scrolls.`).join(
  '\n\n',
);

const AFTER = Array.from({ length: 30 }, (_, i) => `After ${i + 1}: what comes next in the cut.`).join('\n\n');

/** A project with the clips in its library, a NeuralCore entry made from the picture, and one reply handing them over. */
async function seed(page: Page, name: string, order: Clip[] = ['wide', 'tall', 'square', 'picture', 'sound']) {
  const place = await project(page, `${name} ${Date.now()}`);
  const ids = {} as Record<Clip, number>;
  for (const key of Object.keys(CLIPS) as Clip[]) {
    const clip = CLIPS[key];
    const up = await page.request.post('/api/library/upload', {
      multipart: {
        file: {
          name: `Shape ${key}${clip.file.slice(clip.file.lastIndexOf('.'))}`,
          mimeType: clip.type,
          buffer: FIXTURE(clip.file),
        },
        project_id: String(place.id),
      },
    });
    expect(up.ok(), await up.text()).toBe(true);
    ids[key] = ((await up.json()) as { id: number }).id;
  }
  const kit = await page.request.post('/api/kit', {
    data: { project_id: place.id, name: 'Moodboard', type: 'location', item: ids.picture },
  });
  expect(kit.ok(), await kit.text()).toBe(true);
  const asset = ((await kit.json()) as { id: number }).id;
  const chips: Record<string, { name: string; kind: string }> = {};
  for (const key of Object.keys(CLIPS) as Clip[])
    chips[`item:${ids[key]}`] = { name: `Shape ${key} with a long name that will not fit`, kind: CLIPS[key].kind };
  chips[`asset:${asset}`] = { name: 'Moodboard', kind: 'image' };
  const reply = [
    'Here is what I made.',
    LONG,
    ...order.map((key) => `[[show:item:${ids[key]}]]`),
    `[[show:asset:${asset}]]`,
    'That is all for now.',
    AFTER,
  ].join('\n\n');
  const put = (board: string, data: unknown) =>
    page.request.put(`/api/boards/${board}?project=${place.id}`, { data: { project: place.id, data } });
  await put('agent', {
    tabs: [{ id: 'tab1', name: 'Agent 1', created: 1, updated: 1, spent: null }],
    open: ['tab1'],
    active: 'tab1',
  });
  await put('agent-tab1', {
    runs: [
      {
        instruction: 'Show me the clips',
        parts: [{ text: 'Show me the clips' }],
        reply,
        thought: '',
        activity: [],
        seconds: 3,
        chips,
        memoryUsed: [],
        steps: [],
        total: 0,
        state: 'answered',
        at: 1_700_000_000_000,
        ui: {},
        llm: null,
        question: null,
        questions: [],
        continues: false,
        context: null,
      },
    ],
  });
  return { ref: place.ref, id: place.id, ids, asset } as Seeded;
}

async function open(page: Page, place: Seeded) {
  await page.goto(`/canvas/${place.ref}`);
  await expect(page.getByRole('textbox', { name: 'Message' })).toBeVisible({ timeout: 15_000 });
}

const card = (page: Page, src: string) => page.locator('figure').filter({ has: page.locator(`[src="${src}"]`) });
const itemCard = (page: Page, place: Seeded, key: Clip) => card(page, `/api/library/${place.ids[key]}/file`);
const log = (page: Page) =>
  page.locator('aside[aria-label="Make something"] [class*="agent-log"]:not([class*="agent-log-wrap"])').first();
const panel = (page: Page) => page.locator('aside[aria-label="Make something"]');

async function shaped(page: Page) {
  await expect(page.locator('figure[data-shape="unknown"]')).toHaveCount(0, { timeout: 20_000 });
}

async function boxOf(node: Locator) {
  const box = await node.boundingBox();
  expect(box).not.toBeNull();
  return box!;
}

/** The video box has the clip's shape within 1 px, fits 360 x 320, and the card is no wider than it. */
async function fits(page: Page, place: Seeded, key: Clip) {
  const clip = CLIPS[key];
  const figure = itemCard(page, place, key);
  const view = figure.locator(clip.kind === 'video' ? 'video' : 'img');
  const v = await boxOf(view);
  const c = await boxOf(figure);
  expect(Math.abs(v.width - (v.height * clip.w) / clip.h)).toBeLessThanOrEqual(1);
  expect(v.width).toBeLessThanOrEqual(360.5);
  expect(v.height).toBeLessThanOrEqual(320.5);
  expect(c.width).toBeLessThanOrEqual(v.width + 0.5);
  return v;
}

async function shot(page: Page, place: Seeded, key: Clip, name: string) {
  await itemCard(page, place, key).scrollIntoViewIfNeeded();
  await page.waitForTimeout(150);
  await panel(page).screenshot({ path: join(SHOTS, name) });
}

test.beforeAll(() => mkdirSync(SHOTS, { recursive: true }));

test.beforeEach(async ({ page }) => {
  await signIn(page);
  await page.addInitScript(() => localStorage.setItem('scene.panel.last-tab', 'agent'));
});

test('each video and picture has its own shape, inside 360 x 320, with no black bars', async ({ page }) => {
  const problems = watch(page);
  await page.setViewportSize({ width: 1440, height: 900 });
  const place = await seed(page, 'Shapes');
  await open(page, place);
  await shaped(page);
  const wide = await fits(page, place, 'wide');
  const tall = await fits(page, place, 'tall');
  const square = await fits(page, place, 'square');
  await fits(page, place, 'picture');
  expect(Math.round(tall.height)).toBe(320);
  expect(Math.round(tall.width)).toBe(180);
  expect(Math.round(square.height)).toBeLessThanOrEqual(320);
  expect(wide.width).toBeGreaterThan(tall.width);
  // the NeuralCore picture's card too; a sound card stays a full-width player
  const asset = card(page, `/api/kit/${place.asset}/file`);
  await expect(asset).toHaveAttribute('data-shape', 'known');
  const sound = itemCard(page, place, 'sound');
  await expect(sound.getByRole('button', { name: /play/i }).first()).toBeVisible();
  await expect(sound.getByRole('link', { name: 'Download' })).toContainText('Download'); // its buttons keep their words
  await shot(page, place, 'wide', 'chat-16x9.png');
  await shot(page, place, 'tall', 'chat-9x16.png');
  await shot(page, place, 'square', 'chat-1x1.png');
  await shot(page, place, 'picture', 'chat-picture.png');
  await shot(page, place, 'sound', 'chat-sound.png');

  // the expanded panel: the cards keep their size
  await page.evaluate(() => localStorage.setItem('scene.panel.width', '900'));
  await page.reload();
  await expect(page.getByRole('textbox', { name: 'Message' })).toBeVisible({ timeout: 15_000 });
  expect((await boxOf(panel(page))).width).toBeGreaterThan(800);
  await shaped(page);
  for (const key of ['wide', 'tall', 'square', 'picture'] as Clip[]) await fits(page, place, key);
  expect(Math.round((await boxOf(itemCard(page, place, 'wide').locator('video'))).width)).toBe(360);
  await shot(page, place, 'wide', 'chat-16x9-wide.png');
  await shot(page, place, 'tall', 'chat-9x16-wide.png');
  await shot(page, place, 'square', 'chat-1x1-wide.png');

  // the conversation in full screen: the same sizes
  await page.getByRole('button', { name: 'Full screen' }).click();
  await expect(page.getByRole('button', { name: 'Exit full screen' })).toBeVisible();
  for (const key of ['wide', 'tall', 'square', 'picture'] as Clip[]) await fits(page, place, key);
  for (const [key, name] of [
    ['wide', 'chat-16x9-full.png'],
    ['tall', 'chat-9x16-full.png'],
  ] as [Clip, string][]) {
    await itemCard(page, place, key).scrollIntoViewIfNeeded();
    await page.waitForTimeout(150);
    await page.screenshot({ path: join(SHOTS, name) });
  }
  expect(problems).toEqual([]);
});

test('every button fits the 9:16 card and each still does its job', async ({ page, context }) => {
  const problems = watch(page);
  await context.grantPermissions(['clipboard-read', 'clipboard-write']);
  await page.setViewportSize({ width: 1440, height: 900 });
  const place = await seed(page, 'Buttons');
  await open(page, place);
  await shaped(page);
  const tall = itemCard(page, place, 'tall');
  await tall.scrollIntoViewIfNeeded();
  const c = await boxOf(tall);
  const names = ['Download', 'Premiere XML: export for Adobe Premiere', 'Share', 'Open large', 'Show on canvas'];
  for (const name of names) {
    const button = tall.getByRole(name === 'Download' ? 'link' : 'button', { name, exact: true });
    await expect(button).toHaveAttribute('title', name);
    const b = await boxOf(button);
    expect(b.x).toBeGreaterThanOrEqual(c.x);
    expect(b.x + b.width).toBeLessThanOrEqual(c.x + c.width + 0.5);
    expect(b.y + b.height).toBeLessThanOrEqual(c.y + c.height + 0.5);
  }
  // the name on its own line, cut with "…", above the buttons; it can still be dragged into the message box
  const name = tall.locator('[data-drag-item]');
  await expect(name).toHaveAttribute('draggable', 'true');
  await expect(name).toHaveCSS('text-overflow', 'ellipsis');
  expect((await boxOf(name)).y + 4).toBeLessThan((await boxOf(tall.getByRole('link', { name: 'Download' }))).y);
  // Download and Premiere XML have different icons
  const icon = (label: string) =>
    tall
      .getByRole(label === 'Download' ? 'link' : 'button', { name: label, exact: true })
      .locator('svg')
      .innerHTML();
  expect(await icon('Download')).not.toEqual(await icon('Premiere XML: export for Adobe Premiere'));
  // a keyboard focus is seen
  await tall.getByRole('button', { name: 'Share', exact: true }).focus();
  await page.keyboard.press('Shift+Tab');
  await page.keyboard.press('Tab');
  await expect(tall.getByRole('button', { name: 'Share', exact: true })).toHaveCSS('outline-style', 'solid');

  const saved = page.waitForEvent('download');
  await tall.getByRole('link', { name: 'Download' }).click();
  expect((await saved).suggestedFilename()).toMatch(/\.mp4$/);
  await tall.getByRole('button', { name: 'Premiere XML: export for Adobe Premiere' }).click();
  await expect(page.getByRole('dialog', { name: 'Export for Adobe Premiere' })).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('dialog', { name: 'Export for Adobe Premiere' })).toBeHidden();
  await tall.getByRole('button', { name: 'Share', exact: true }).click();
  await expect(page.getByRole('dialog', { name: /^Share / })).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('dialog', { name: /^Share / })).toBeHidden();
  await expect(page.getByRole('button', { name: 'Info', exact: true })).toBeHidden();
  await tall.getByRole('button', { name: 'Show on canvas' }).click();
  await expect(page.getByRole('button', { name: 'Info', exact: true })).toBeVisible(); // selected on the canvas

  // a NeuralCore entry: Copy link, and "Copied" / "Could not copy" are seen
  const asset = card(page, `/api/kit/${place.asset}/file`);
  await asset.scrollIntoViewIfNeeded();
  await asset.getByRole('button', { name: 'Copy link' }).click();
  await expect(asset.getByRole('status')).toHaveText('Copied');
  await expect(asset.getByRole('status')).toBeVisible();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toMatch(
    new RegExp(`/api/kit/${place.asset}/file$`),
  );
  await expect(asset.getByRole('status')).toHaveText('', { timeout: 4000 });
  await page.evaluate(() => {
    navigator.clipboard.writeText = () => Promise.reject(new Error('no'));
  });
  await asset.getByRole('button', { name: 'Copy link' }).click();
  await expect(asset.getByRole('status')).toHaveText('Could not copy');
  await expect(asset.getByRole('status')).toBeVisible();
  expect(problems).toEqual([]);
});

/** Task 29 Fix 4: the reply shows these too, after the clips: [[show:item:N]] each, and a name in a sentence. */
async function moreInReply(page: Page, place: Seeded, extra: { id: number; name: string; kind: string }[], line = '') {
  const board = (await (await page.request.get(`/api/boards/agent-tab1?project=${place.id}`)).json()) as {
    data: { runs: { reply: string; chips: Record<string, unknown> }[] };
  };
  const run = board.data.runs[0];
  run.reply = [line, ...extra.map((e) => `[[show:item:${e.id}]]`), run.reply].filter(Boolean).join('\n\n');
  for (const e of extra) run.chips[`item:${e.id}`] = { name: e.name, kind: e.kind };
  const put = await page.request.put(`/api/boards/agent-tab1?project=${place.id}`, {
    data: { project: place.id, data: board.data },
  });
  expect(put.ok(), await put.text()).toBe(true);
}

async function upload(page: Page, projectId: number, key: Clip, name: string) {
  const clip = CLIPS[key];
  const up = await page.request.post('/api/library/upload', {
    multipart: {
      file: {
        name: name + clip.file.slice(clip.file.lastIndexOf('.')),
        mimeType: clip.type,
        buffer: FIXTURE(clip.file),
      },
      project_id: String(projectId),
    },
  });
  expect(up.ok(), await up.text()).toBe(true);
  return ((await up.json()) as { id: number }).id;
}

const viewer = (page: Page) => page.getByRole('dialog', { name: 'Viewer' });

test('Open large opens the video big from where the card was, wherever the item is; Show on canvas goes to its frame', async ({
  page,
}) => {
  const problems = watch(page);
  await page.setViewportSize({ width: 1440, height: 900 });
  const place = await seed(page, 'Large');
  // a finished cut kept with the conversation (a working file of its run, as the agent's ffmpeg cut was), and a clip
  // of another project's module
  const cut = await upload(page, place.id, 'tall', 'Final Diwali cut v2');
  runSql("UPDATE generations SET workflow = 'edit/ffmpeg', run = 'tab1-abc' WHERE id = %s", [cut]);
  const elsewhere = await project(page, `Elsewhere ${Date.now()}`);
  const away = await upload(page, elsewhere.id, 'wide', 'Clip elsewhere');
  await moreInReply(
    page,
    place,
    [
      { id: cut, name: 'Final Diwali cut v2', kind: 'video' },
      { id: away, name: 'Clip elsewhere', kind: 'video' },
    ],
    `Here is [[item:${cut}]], made in this chat.`,
  );
  await open(page, place);
  await shaped(page);

  // 9:16, on this canvas: the card's player stops and the viewer starts where it was
  const tall = itemCard(page, place, 'tall');
  await tall.scrollIntoViewIfNeeded();
  const clip = tall.locator('video');
  await clip.evaluate(async (v: HTMLVideoElement) => {
    v.muted = true;
    v.currentTime = 1;
    await v.play();
  });
  const big = tall.getByRole('button', { name: 'Open large' });
  await expect(big).toHaveAttribute('title', 'Open large');
  await big.dblclick(); // a second press while it is fetched opens nothing twice
  await expect(viewer(page)).toBeVisible();
  await expect(page.locator('dialog[aria-label="Viewer"]')).toHaveCount(1);
  expect(await clip.evaluate((v: HTMLVideoElement) => v.paused)).toBe(true);
  await expect
    .poll(() =>
      viewer(page)
        .locator('video')
        .evaluate((v: HTMLVideoElement) => v.currentTime),
    )
    .toBeGreaterThanOrEqual(0.9);
  await page.keyboard.press('Escape');
  await expect(viewer(page)).toBeHidden();
  await expect(big).toBeFocused(); // back in the chat, on the button

  // the keyboard opens it too; the viewer's own Show on canvas goes to the frame
  await page.keyboard.press('Enter');
  await expect(viewer(page)).toBeVisible();
  await viewer(page).getByRole('button', { name: 'Show on canvas' }).click();
  await expect(viewer(page)).toBeHidden();
  await expect(page.getByRole('button', { name: 'Info', exact: true })).toBeVisible(); // selected on the canvas
  await page.keyboard.press('Escape');

  // 16:9 and a picture
  for (const key of ['wide', 'picture'] as Clip[]) {
    const card = itemCard(page, place, key);
    await card.scrollIntoViewIfNeeded();
    await card.getByRole('button', { name: 'Open large' }).click();
    await expect(viewer(page).locator(key === 'picture' ? 'img[alt^="Shape picture"]' : 'video')).toBeVisible();
    await viewer(page).getByRole('button', { name: 'Close' }).click();
    await expect(viewer(page)).toBeHidden();
  }

  // the finished cut kept with the conversation: not drawn on the canvas, it still opens large, and Show on canvas
  // says truly where it is, with Open large beside it (never "Pick All work")
  const kept = card(page, `/api/library/${cut}/file`);
  await kept.scrollIntoViewIfNeeded();
  await kept.getByRole('button', { name: 'Open large' }).click();
  await expect(viewer(page)).toBeVisible();
  await expect(viewer(page).getByRole('heading', { name: 'Final Diwali cut v2' })).toBeVisible();
  await page.keyboard.press('Escape');
  await kept.getByRole('button', { name: 'Show on canvas' }).click();
  const note = page.getByRole('status').filter({ hasText: 'kept with the conversation' });
  await expect(note).toBeVisible();
  await expect(page.getByText('Pick All work')).toHaveCount(0);
  await note.getByRole('button', { name: 'Open large' }).click();
  await expect(viewer(page)).toBeVisible();
  await page.keyboard.press('Escape');
  // its name in the text opens it large too, instead of an error
  await page.locator('[class*="md-chip"]').filter({ hasText: 'Final Diwali cut v2' }).first().click();
  await expect(viewer(page)).toBeVisible();
  await page.keyboard.press('Escape');

  // a clip of another module opens large; Show on canvas names the module, with a button to go there
  const there = card(page, `/api/library/${away}/file`);
  await there.scrollIntoViewIfNeeded();
  await there.getByRole('button', { name: 'Open large' }).click();
  await expect(viewer(page)).toBeVisible();
  await page.keyboard.press('Escape');
  await there.getByRole('button', { name: 'Show on canvas' }).click();
  const moved = page.getByRole('status').filter({ hasText: /That one is in Elsewhere \d+ › / });
  await expect(moved).toBeVisible();

  // a deleted item says so in plain words, on its card
  const gone = itemCard(page, place, 'square');
  await gone.scrollIntoViewIfNeeded();
  expect((await page.request.delete(`/api/library/${place.ids.square}`)).ok()).toBe(true);
  await gone.getByRole('button', { name: 'Open large' }).click();
  await expect(gone.getByRole('status')).toHaveText('That one is no longer in the library.');
  await expect(viewer(page)).toBeHidden();

  await moved.getByRole('button', { name: 'Go there' }).click();
  await expect(page).toHaveURL(new RegExp(`/canvas/${elsewhere.ref}`));
  expect(problems.filter((p) => !/404/.test(p))).toEqual([]);
});

test('a 320 px panel never scrolls sideways', async ({ page }) => {
  const problems = watch(page);
  await page.setViewportSize({ width: 1100, height: 800 });
  await page.addInitScript(() => localStorage.setItem('scene.panel.width', '320'));
  const place = await seed(page, 'Narrow');
  await open(page, place);
  await shaped(page);
  expect(Math.round((await boxOf(panel(page))).width)).toBeLessThanOrEqual(330);
  const node = log(page);
  const sideways = await node.evaluate((n) => n.scrollWidth - n.clientWidth);
  expect(sideways).toBeLessThanOrEqual(0);
  const l = await boxOf(node);
  for (const key of ['wide', 'tall', 'square', 'picture'] as Clip[]) {
    await fits(page, place, key);
    const c = await boxOf(itemCard(page, place, key));
    expect(c.x + c.width).toBeLessThanOrEqual(l.x + l.width + 0.5);
  }
  await shot(page, place, 'wide', 'chat-narrow-320.png');
  expect(problems).toEqual([]);
});

test('at the end of the chat, a video taking its shape leaves you at the end; scrolled up, you keep your place', async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const place = await seed(page, 'Scroll', ['wide', 'square', 'picture', 'sound', 'tall']);
  // the clips' files wait until let go, so their shapes arrive after the chat is drawn
  let release = () => {};
  const held = new Promise<void>((done) => (release = done));
  await page.route(/\/api\/library\/\d+\/file$/, async (route) => {
    await held;
    await route.continue();
  });
  await open(page, place);
  const node = log(page);
  await expect(page.locator('figure[data-shape="unknown"]')).not.toHaveCount(0);
  await node.evaluate((n) => n.scrollTo({ top: n.scrollHeight }));
  await page.waitForTimeout(200);
  const left = () => node.evaluate((n) => n.scrollHeight - n.scrollTop - n.clientHeight);
  expect(await left()).toBeLessThan(2);
  release();
  await shaped(page);
  await page.waitForTimeout(200);
  expect(await left()).toBeLessThan(2);

  // again, scrolled up so the cards above change while a line below them is being read
  await page.unroute(/\/api\/library\/\d+\/file$/);
  let again = () => {};
  const heldAgain = new Promise<void>((done) => (again = done));
  await page.route(/\/api\/library\/\d+\/file$/, async (route) => {
    await heldAgain;
    await route.continue();
  });
  await page.reload();
  await expect(page.getByRole('textbox', { name: 'Message' })).toBeVisible({ timeout: 15_000 });
  await expect(page.locator('figure[data-shape="unknown"]')).not.toHaveCount(0);
  const reading = page.getByText('After 2: what comes next in the cut.', { exact: true });
  // every card above the line read: scroll so the line is near the top of the chat
  await reading.evaluate((p) => {
    const scroller = p.closest('[class*="agent-log"]:not([class*="agent-log-wrap"])') as HTMLElement;
    scroller.scrollTop += p.getBoundingClientRect().top - scroller.getBoundingClientRect().top - 40;
  });
  await page.waitForTimeout(200);
  expect(await left()).toBeGreaterThan(48);
  const before = (await boxOf(reading)).y;
  again();
  await shaped(page);
  await page.waitForTimeout(200);
  expect(Math.abs((await boxOf(reading)).y - before)).toBeLessThanOrEqual(1);
});
