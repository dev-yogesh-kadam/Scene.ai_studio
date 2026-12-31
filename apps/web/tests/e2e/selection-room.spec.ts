// Task 16 and Task 19: the info panel shows only true facts, and the selection bar is fixed under its frame. On an
// Outputs board of nine shots with three takes each, close together as arrange.ts lays them, the middle take of Shot 5
// is selected at 35, 50, 100 and 150 %: the bar is directly under it, as wide as it, inside the board, and meets no
// other frame, name or divider. Pan and zoom carry it with the frame; selecting moves nothing; every button works at
// 35 and 100 %; several frames, a freely moved frame, the Final video board, landscape and portrait frames; below 25 %
// there is no bar. The take is a copy of item 913 (an older job of a workflow of several models): its info panel says
// exactly the expected facts. 500 frames: panning with a selection stays smooth. Pictures in SCENE_SHOTS_DIR (else
// test-results/shots).

import { spawnSync } from 'node:child_process';
import { mkdirSync, readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { expect, test, type Page } from '@playwright/test';
import { REPO } from '../support/studio.mjs';
import { placeOnBoard, runSql } from './db';
import { project } from './seed';
import { signIn } from './signin';
import { watch } from './watch';

const ADDRESS = { 'cf-connecting-ip': `198.51.100.${1 + Math.floor(Math.random() * 250)}` };
test.use({ extraHTTPHeaders: ADDRESS });
test.describe.configure({ mode: 'serial' });

const HERE = dirname(fileURLToPath(import.meta.url));
const CLIP = readFileSync(join(HERE, 'fixtures', 'clip.mp4'));
const PNG = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==',
  'base64',
);
const ITEM_913 = JSON.parse(
  readFileSync(join(HERE, '..', '..', 'src', 'common', 'media', 'item913.fixture.json'), 'utf8'),
) as { settings: Record<string, unknown>; context: Record<string, unknown>; summary: string; workflow: string };
const SHOTS = process.env.SCENE_SHOTS_DIR || join(HERE, '..', '..', 'test-results', 'shots');
// made-up takes: what each shot of a festive short shows
const SCENES = [
  'Lamps at the door',
  'Rangoli by the gate',
  'Sweets on a brass plate',
  'Grandfather at the window',
  'Diya together',
  'Sparklers on the roof',
  'Cousins on the stairs',
  'Fireworks over the lane',
  'Goodnight wave',
];
// the bar in canvas units (geometry.ts): FRAME wide, BAR_H high, BAR_GAP under the line of facts (SLATE)
const FRAME = 240;
const SLATE = 24;
const BAR_GAP = 8;
const BAR_H = 52;

type Box = { x: number; y: number; width: number; height: number };
let place: {
  id: number;
  ref: string;
  chosen: number;
  takes: number[][]; // [shot][take]: the ids on Outputs
  final: number; // a finished cut on Final video
  dense: { id: number; ref: string; first: number };
};

const meets = (a: Box, b: Box) =>
  a.x < b.x + b.width - 0.5 && b.x < a.x + a.width - 0.5 && a.y < b.y + b.height - 0.5 && b.y < a.y + a.height - 0.5;
const inside = (a: Box, b: Box) =>
  a.x >= b.x - 0.5 &&
  a.y >= b.y - 0.5 &&
  a.x + a.width <= b.x + b.width + 0.5 &&
  a.y + a.height <= b.y + b.height + 0.5;
const bar = (page: Page) => page.getByRole('toolbar', { name: /^Actions for/ });
const frame = (page: Page, id: number) => page.locator(`[data-frame="${id}"]`);

async function upload(page: Page, projectId: number, name: string, video = true) {
  const up = await page.request.post('/api/library/upload', {
    multipart: {
      file: video
        ? { name: `${name}.mp4`, mimeType: 'video/mp4', buffer: CLIP }
        : { name: `${name}.png`, mimeType: 'image/png', buffer: PNG },
      project_id: String(projectId),
    },
  });
  expect(up.ok(), await up.text()).toBe(true);
  return ((await up.json()) as { id: number }).id;
}

const COPIES = `
import os, sys, psycopg
item, n = int(sys.argv[1]), int(sys.argv[2])
with psycopg.connect(os.environ["E2E_DATABASE_URL"], autocommit=True) as conn:
    conn.execute("SELECT set_config('app.user_id', 'all', false)")
    cols = [r[0] for r in conn.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_name = 'generations' AND is_generated = 'NEVER' "
        "AND is_identity = 'NO' AND column_name NOT IN ('id', 'public_id', 'name') ORDER BY ordinal_position")]
    names = ", ".join(cols)
    conn.execute("INSERT INTO generations (name, " + names + ") SELECT g.name || ' ' || s, " + ", ".join("g." + c for c in cols)
                 + " FROM generations g, generate_series(1, %s) s WHERE g.id = %s", (n, item))
`;

/** `n` more frames on the canvas: copies of a picture already uploaded (same file), straight in the test database. */
function copies(item: number, n: number) {
  const python = join(REPO, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python');
  const done = spawnSync(python, ['-c', COPIES, String(item), String(n)], { encoding: 'utf8', env: process.env });
  if (done.status !== 0) throw new Error(`Could not copy the item: ${done.stderr || done.stdout}`);
}

async function openCanvas(page: Page, ref: string, first: number, width = 1280, height = 800) {
  await page.setViewportSize({ width, height });
  await page.goto(`/canvas/${ref}`);
  await expect(frame(page, first)).toBeVisible({ timeout: 30_000 });
  await panel(page, false);
  await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
}

/** The agent panel on the right: opened or closed. */
async function panel(page: Page, open: boolean) {
  const side = page.getByRole('complementary', { name: 'Make something' });
  if ((await side.isVisible()) !== open) {
    await page.locator('body').press('Control+j');
    await expect(side).toBeVisible({ visible: open });
  }
  return side;
}

/** Drags the board with the hand, slowly, so it does not carry on after the drag. */
async function pan(page: Page, dx: number, dy: number) {
  const view = page.viewportSize()!;
  const x = Math.round(view.width / 2);
  const y = Math.round(view.height / 2);
  await page.keyboard.press('h');
  await page.mouse.move(x, y);
  await page.mouse.down();
  for (let i = 1; i <= 12; i++) await page.mouse.move(x + (dx * i) / 12, y + (dy * i) / 12);
  await page.waitForTimeout(200);
  await page.mouse.up();
  await page.waitForTimeout(400);
  await page.keyboard.press('v');
}

/** The zoom set exactly (Ctrl + the wheel, around the frame, so it stays where it is), then the frame put in the middle
 *  of the free part of the screen (the wheel alone moves the board, without carrying on). */
async function zoomTo(page: Page, k: number, id: number, covered = 0) {
  await page.evaluate(
    ({ k, id, covered }) => {
      const stage = document.querySelector('[data-tool]')!;
      const el = document.querySelector(`[data-frame="${id}"]`)!;
      const wheel = (init: WheelEventInit) =>
        stage.dispatchEvent(new WheelEvent('wheel', { bubbles: true, cancelable: true, ...init }));
      for (let i = 0; i < 60; i++) {
        const r = el.getBoundingClientRect();
        const now = r.width / 240;
        if (Math.abs(now - k) / k < 0.0005) break;
        const deltaY = Math.max(-100, Math.min(100, (-Math.log(k / now) / 0.15) * 100));
        wheel({ deltaY, ctrlKey: true, clientX: r.left + r.width / 2, clientY: r.top + r.height / 2 });
      }
      const r = el.getBoundingClientRect();
      wheel({
        deltaX: r.left + r.width / 2 - (innerWidth - covered) / 2,
        deltaY: r.top + r.height / 2 - innerHeight / 2,
      });
    },
    { k, id, covered },
  );
  await page.waitForTimeout(250);
}

/** The bar and its frame as drawn now, and what else is near: the other frames with their line of facts, the names
 *  over frames, the dividers and the names of the shots on Outputs, the boards' titles, and the board it is on. */
async function layoutOf(page: Page, id: number) {
  return page.evaluate((id) => {
    const box = (el: Element) => {
      const r = el.getBoundingClientRect();
      return { x: r.left, y: r.top, width: r.width, height: r.height };
    };
    const el = document.querySelector(`[data-frame="${id}"]`)!;
    const shot = box(el.firstElementChild!); // the picture, without its line of facts
    const strip = document.querySelector('[data-selection-bar]');
    const card = [...document.querySelectorAll('[class*="board-card"]')].find((c) => {
      const b = c.getBoundingClientRect();
      return b.left <= shot.x && shot.x + shot.width <= b.right && b.top <= shot.y && shot.y <= b.bottom;
    });
    const seen = (b: { x: number; y: number; width: number; height: number }) =>
      b.width > 0 && b.height > 0 && b.x < innerWidth && b.y < innerHeight && b.x + b.width > 0 && b.y + b.height > 0;
    return {
      k: shot.width / 240,
      frame: box(el),
      shot,
      bar: strip ? box(strip) : null,
      card: card ? box(card) : null,
      others: [
        ...[...document.querySelectorAll('[data-picture]')].filter((f) => f !== el).map(box),
        ...[
          ...document.querySelectorAll(
            '[class*="board-name"], [class*="lane-divider"], [class*="board-shot"], [class*="board-chip"], [class*="shot-label"]',
          ),
        ].map(box),
      ].filter(seen),
    };
  }, id);
}

/** The bar is directly under its frame's line of facts, its left edge on the frame's, as wide as the frame (within
 *  1 px) and BAR_H high at this zoom; inside its board; meeting no other frame, name or divider. */
async function expectUnder(page: Page, id: number, board = true) {
  const at = await layoutOf(page, id);
  expect(at.bar, 'the bar is drawn').not.toBeNull();
  const b = at.bar!;
  const { k, shot } = at;
  expect(Math.abs(b.x - shot.x)).toBeLessThanOrEqual(1);
  expect(Math.abs(b.width - shot.width)).toBeLessThanOrEqual(1);
  expect(Math.abs(b.width - FRAME * k)).toBeLessThanOrEqual(1);
  expect(Math.abs(b.height - BAR_H * k)).toBeLessThanOrEqual(1);
  expect(Math.abs(b.y - (shot.y + shot.height + (SLATE + BAR_GAP) * k))).toBeLessThanOrEqual(1.5);
  expect(b.y).toBeGreaterThanOrEqual(at.frame.y + at.frame.height - 0.5); // below the line of facts
  if (board) {
    expect(at.card, 'the frame is on a board').not.toBeNull();
    expect(inside(b, at.card!), `the bar ${JSON.stringify(b)} inside ${JSON.stringify(at.card)}`).toBe(true);
  }
  for (const o of at.others) expect(meets(b, o), `the bar ${JSON.stringify(b)} meets ${JSON.stringify(o)}`).toBe(false);
  return at;
}

test.beforeAll(async ({ browser }) => {
  test.setTimeout(300_000);
  mkdirSync(SHOTS, { recursive: true });
  const page = await (await browser.newContext({ extraHTTPHeaders: ADDRESS })).newPage();
  await signIn(page, 'admin');
  const made = await project(page, `Selection room ${Date.now()}`);
  let chosen = 0;
  const takes: number[][] = [];
  for (const [s, scene] of SCENES.entries()) {
    takes.push([]);
    for (let take = 1; take <= 3; take++) {
      const middle = s === 4 && take === 2;
      const id = await upload(page, made.id, middle ? 'Diya_together_20261113_151953' : `${scene} take ${take}`);
      placeOnBoard(id, 'Outputs', s + 1);
      takes[s].push(id);
      if (middle) chosen = id;
    }
  }
  // the chosen take: a copy of item 913 (an older job of a workflow of several models), its own project and file;
  // portrait (720 x 1280), the others landscape (the clip is 320 x 180)
  const settings = { ...ITEM_913.settings, project_id: made.id, board: 'Outputs', shot_number: 5 };
  for (const key of ['run_of', 'save_to_state', 'shot', 'placement_group', 'review_refs']) delete settings[key];
  runSql(
    'UPDATE generations SET workflow = %s, name = %s, settings = %s::jsonb, context = %s::jsonb, summary = %s, ' +
      'seconds = %s WHERE id = %s',
    [
      ITEM_913.workflow,
      'Diya together',
      JSON.stringify(settings),
      JSON.stringify(ITEM_913.context),
      ITEM_913.summary,
      607.8,
      chosen,
    ],
  );
  // a finished cut: on the Final video board
  const final = await upload(page, made.id, 'Festival film');
  runSql("UPDATE generations SET workflow = 'edit/film' WHERE id = %s", [final]);
  // 500 frames for the speed check: one picture and 499 copies of it
  const dense = await project(page, `Selection speed ${Date.now()}`);
  const first = await upload(page, dense.id, 'Frame', false);
  copies(first, 499);
  place = { ...made, chosen, takes, final, dense: { ...dense, first } };
  await page.context().close();
});

test('the info panel of a copy of item 913 says exactly the true facts', async ({ page }) => {
  await signIn(page, 'admin');
  const problems = watch(page);
  await openCanvas(page, place.ref, place.chosen, 1440, 900);
  await frame(page, place.chosen).click();
  await bar(page).getByRole('button', { name: 'Info', exact: true }).click();
  const viewer = page.getByRole('dialog', { name: 'Viewer' });
  await expect(viewer).toBeVisible();
  const facts = viewer.locator('dl').first();
  // the canvas lists its items light (Task 46B): the viewer shows the light facts at once and the whole item's when
  // GET /api/library/{id} has come (wholeItem.ts); the facts are read once it has, and it must come
  await expect(viewer.getByTestId('viewer-prompt-loading')).toHaveCount(0, { timeout: 15_000 });
  await expect(viewer.getByTestId('viewer-details-failed')).toHaveCount(0);
  const labels = await facts.locator('dt').allInnerTexts();
  const values = await facts.locator('dd').allInnerTexts();
  const rows = Object.fromEntries(labels.map((label, i) => [label.trim(), values[i].trim()]));
  // (no Made by: a project of one person; no Credits or Job ID: the copy was uploaded, no job made it)
  expect(labels.map((l) => l.trim())).toEqual([
    'Type',
    'Model',
    'Resolution',
    'Length',
    'Sound',
    'References',
    'Project',
    'Date',
    'Time',
    'Render time',
    'File',
    'Generation ID',
  ]);
  expect(rows).toMatchObject({
    Type: 'Video',
    Model: 'Seedance 2.5',
    Resolution: '720p · 720 × 1280 · 9:16',
    Length: '6 s',
    Sound: 'On',
    'Generation ID': String(place.chosen),
  });
  expect(rows.File).toMatch(/^[^/\\]*Diya_together_20261113_151953\.mp4 · \d+ KB$/); // its name and size, no folders
  for (const theme of ['light', 'dark'] as const) {
    await page.emulateMedia({ colorScheme: theme, reducedMotion: 'reduce' });
    await page.waitForTimeout(300);
    await page.screenshot({ path: join(SHOTS, `info-panel-${theme}.png`) });
  }
  expect(problems).toEqual([]);
});

test('the bar is directly under the middle shot at 35, 50, 100 and 150 %, as wide as it, inside Outputs', async ({
  page,
}) => {
  await signIn(page, 'admin');
  const problems = watch(page);
  await openCanvas(page, place.ref, place.chosen);
  await zoomTo(page, 0.35, place.chosen); // the whole board in view is below 25 %: no bar there
  await frame(page, place.chosen).click();
  await expect(bar(page)).toBeVisible();
  for (const k of [0.35, 0.5, 1, 1.5]) {
    await zoomTo(page, k, place.chosen);
    const at = await expectUnder(page, place.chosen);
    expect(Math.abs(at.k - k)).toBeLessThan(0.005);
    if (k <= 1) await page.screenshot({ path: join(SHOTS, `bar-${Math.round(k * 100)}.png`) });
  }
  // a smaller screen with the agent panel open: the same place
  await page.setViewportSize({ width: 1366, height: 768 });
  const side = await panel(page, true);
  await zoomTo(page, 1, place.chosen, (await side.boundingBox())!.width);
  await expectUnder(page, place.chosen);
  await panel(page, false);
  expect(problems).toEqual([]);
});

test('pan and zoom keep its place and size next to the frame; selecting and clearing moves no frame', async ({
  page,
}) => {
  await signIn(page, 'admin');
  await openCanvas(page, place.ref, place.chosen);
  await zoomTo(page, 0.5, place.chosen);
  const frames = () =>
    page.evaluate(() =>
      [...document.querySelectorAll('[data-picture]')].map((el) => {
        const r = el.getBoundingClientRect();
        return [el.getAttribute('data-frame'), Math.round(r.left), Math.round(r.top), Math.round(r.width)].join(':');
      }),
    );
  const before = await frames();
  await frame(page, place.chosen).click();
  await expect(bar(page)).toBeVisible();
  expect(await frames()).toEqual(before); // selected: nothing moved
  /** The bar next to the frame, in canvas units: the same at every pan and zoom. */
  const relative = async () => {
    const at = await layoutOf(page, place.chosen);
    return [at.bar!.x - at.shot.x, at.bar!.y - at.shot.y, at.bar!.width, at.bar!.height].map((n) =>
      Math.round(n / at.k),
    );
  };
  const start = await relative();
  expect(start).toEqual([0, 427 + SLATE + BAR_GAP, FRAME, BAR_H]); // a portrait frame is 427 high
  // during a pan with the hand: half way, and let go
  const view = page.viewportSize()!;
  await page.keyboard.press('h');
  await page.mouse.move(view.width / 2, view.height / 2);
  await page.mouse.down();
  for (let i = 1; i <= 6; i++) await page.mouse.move(view.width / 2 + i * 12, view.height / 2 - i * 8);
  expect(await relative()).toEqual(start);
  await page.mouse.up();
  await page.keyboard.press('v');
  expect(await relative()).toEqual(start);
  // the wheel, and a zoom by Ctrl + the wheel and by the buttons
  await zoomTo(page, 0.8, place.chosen);
  expect(await relative()).toEqual(start);
  await page.getByRole('button', { name: 'Zoom in', exact: true }).click();
  await page.waitForTimeout(500);
  expect(await relative()).toEqual(start);
  await expectUnder(page, place.chosen);
  // cleared (Escape): the bar goes, nothing moves
  await zoomTo(page, 0.5, place.chosen);
  const selected = await frames();
  await page.keyboard.press('Escape');
  await expect(bar(page)).toHaveCount(0);
  expect(await frames()).toEqual(selected);
});

test('every button works at 35 % and 100 %; More opens readable; a press on the bar moves and clears nothing', async ({
  page,
}) => {
  await signIn(page, 'admin');
  for (const k of [0.35, 1]) {
    await openCanvas(page, place.ref, place.chosen);
    await frame(page, place.chosen).click();
    await zoomTo(page, k, place.chosen);
    await expectUnder(page, place.chosen);
    const button = (name: string) => bar(page).getByRole('button', { name, exact: true });
    for (const name of ['Info', 'Re-run', 'Share', 'Download', 'More']) await expect(button(name)).toBeVisible();
    // each button is pressable: at 35 % still about 15 px wide or more
    for (const name of ['Info', 'Re-run', 'Share', 'Download', 'More'])
      expect((await button(name).boundingBox())!.width).toBeGreaterThanOrEqual(14);
    // a press dragged across the bar: no frame dragged, no pan, still selected
    const home = (await frame(page, place.chosen).boundingBox())!;
    const info = (await button('Info').boundingBox())!;
    await page.mouse.move(info.x + info.width / 2, info.y + info.height / 2);
    await page.mouse.down();
    for (let i = 1; i <= 8; i++)
      await page.mouse.move(info.x + info.width / 2 + i * 10, info.y + info.height / 2 + i * 6);
    await page.mouse.up();
    await page.waitForTimeout(300);
    expect(await frame(page, place.chosen).boundingBox()).toEqual(home);
    await expect(bar(page)).toBeVisible();
    // the brush: a press on the bar draws nothing
    const strokes = await page.locator('[data-ink]').count();
    await page.keyboard.press('b');
    await button('Download').hover();
    const download = page.waitForEvent('download');
    await button('Download').click();
    expect((await download).suggestedFilename()).toMatch(/Diya_together/);
    await page.waitForTimeout(200);
    expect(await page.locator('[data-ink]').count()).toBe(strokes);
    await page.keyboard.press('v');
    await expect(bar(page)).toBeVisible();
    // Info
    await button('Info').click();
    const viewer = page.getByRole('dialog', { name: 'Viewer' });
    await expect(viewer).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(viewer).toHaveCount(0);
    // Share
    await button('Share').click();
    const share = page.getByRole('dialog', { name: 'Share Diya together' });
    await expect(share).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(share).toHaveCount(0);
    // More: its menu at its normal size, whatever the zoom
    await button('More').click();
    const menu = page.getByRole('menu');
    const item = menu.getByRole('menuitem', { name: /Add to NeuralCore/ });
    await expect(item).toBeVisible();
    const size = await item.evaluate((el) => parseFloat(getComputedStyle(el).fontSize));
    expect(size).toBeGreaterThanOrEqual(12);
    expect((await item.boundingBox())!.height).toBeGreaterThanOrEqual(24);
    expect(await button('More').getAttribute('title')).toBeTruthy(); // its tooltip
    if (k === 0.35) await page.screenshot({ path: join(SHOTS, 'bar-35-more.png') });
    await page.keyboard.press('Escape');
    await expect(menu).toHaveCount(0);
    // Re-run: Create with the same settings
    await button('Re-run').click();
    await expect(page).toHaveURL(/\/create/);
  }
});

test('a press on the bar in Pan and Text, and by touch, moves, clears, draws and pans nothing; the Library stays open; the middle button pans from over it', async ({
  browser,
  page,
}) => {
  await signIn(page, 'admin');
  await openCanvas(page, place.ref, place.chosen);
  await zoomTo(page, 1, place.chosen);
  await frame(page, place.chosen).click();
  await expectUnder(page, place.chosen);
  const frames = () =>
    page.evaluate(() =>
      [...document.querySelectorAll('[data-picture]')].map((el) => {
        const r = el.getBoundingClientRect();
        return [el.getAttribute('data-frame'), Math.round(r.left), Math.round(r.top)].join(':');
      }),
    );
  const button = (name: string) => bar(page).getByRole('button', { name, exact: true });
  const marks = () => page.locator('[data-ink]').count();
  const before = await frames();
  const inks = await marks();
  /** A press on a button of the bar, dragged off it a little, let go. */
  const pressDrag = async (name: string) => {
    const b = (await button(name).boundingBox())!;
    await page.mouse.move(b.x + b.width / 2, b.y + b.height / 2);
    await page.mouse.down();
    for (let i = 1; i <= 8; i++) await page.mouse.move(b.x + b.width / 2 + i * 8, b.y + b.height / 2 + i * 5);
    await page.mouse.up();
    await page.waitForTimeout(300);
  };
  for (const tool of ['h', 't']) {
    await page.keyboard.press(tool); // Pan, then Text
    await pressDrag('Info');
    expect(await frames()).toEqual(before);
    expect(await marks()).toBe(inks);
    await expect(bar(page)).toBeVisible();
    const download = page.waitForEvent('download');
    await button('Download').click(); // and a plain click still works
    await download;
    expect(await frames()).toEqual(before);
    expect(await marks()).toBe(inks);
    await expect(page.getByRole('textbox')).toHaveCount(0); // no new text started
  }
  await page.keyboard.press('v');

  // the Library stays open when the bar is pressed; a press on the canvas still closes it (Task 13)
  await page
    .getByRole('toolbar', { name: 'Canvas tools' })
    .getByRole('button', { name: 'Library', exact: true })
    .click();
  const library = page.getByRole('dialog', { name: 'Library' });
  await expect(library).toBeVisible();
  const download = page.waitForEvent('download');
  await button('Download').click();
  await download;
  await pressDrag('Share');
  await expect(library).toBeVisible();
  await expect(bar(page)).toBeVisible();
  expect(await frames()).toEqual(before);

  // the middle button pans the board from over the bar: frame and bar move together, still selected
  const start = await layoutOf(page, place.chosen);
  const b = (await button('Info').boundingBox())!;
  await page.mouse.move(b.x + b.width / 2, b.y + b.height / 2);
  await page.mouse.down({ button: 'middle' });
  for (let i = 1; i <= 10; i++) await page.mouse.move(b.x + b.width / 2 + i * 6, b.y + b.height / 2 - i * 4);
  await page.waitForTimeout(200);
  await page.mouse.up({ button: 'middle' });
  await page.waitForTimeout(800);
  const end = await layoutOf(page, place.chosen);
  expect(end.shot.x - start.shot.x).toBeGreaterThan(40);
  expect(Math.abs(end.bar!.x - start.bar!.x - (end.shot.x - start.shot.x))).toBeLessThan(1.5);
  expect(Math.abs(end.bar!.y - start.bar!.y - (end.shot.y - start.shot.y))).toBeLessThan(1.5);
  await expectUnder(page, place.chosen);
  await page.keyboard.press('Escape'); // the Library
  await page.mouse.click(5, 400); // a press on the canvas closes the Library (if still open)
  await expect(library).toHaveCount(0);

  // a finger: a tap on the bar works, and moves, clears and pans nothing
  const touch = await (await browser.newContext({ extraHTTPHeaders: ADDRESS, hasTouch: true })).newPage();
  await signIn(touch, 'admin');
  await openCanvas(touch, place.ref, place.chosen);
  await zoomTo(touch, 1, place.chosen);
  await touch.locator(`[data-frame="${place.chosen}"]`).tap();
  await expect(bar(touch)).toBeVisible();
  const was = await touch.evaluate(() =>
    [...document.querySelectorAll('[data-picture]')].map((el) => Math.round(el.getBoundingClientRect().top)),
  );
  await bar(touch).getByRole('button', { name: 'Info', exact: true }).tap();
  await expect(touch.getByRole('dialog', { name: 'Viewer' })).toBeVisible();
  await touch.keyboard.press('Escape');
  await expect(bar(touch)).toBeVisible();
  expect(
    await touch.evaluate(() =>
      [...document.querySelectorAll('[data-picture]')].map((el) => Math.round(el.getBoundingClientRect().top)),
    ),
  ).toEqual(was);
  await touch.context().close();
});

test('several frames: one bar under the lowest, the leftmost of the lowest; as wide as one frame', async ({ page }) => {
  await signIn(page, 'admin');
  await openCanvas(page, place.ref, place.chosen);
  const [shot4, shot5] = [place.takes[3], place.takes[4]];
  await zoomTo(page, 0.5, place.chosen);
  // take 2 of shot 4, takes 3 and 1 of shot 5 (landscape, equally low): under take 1 of shot 5
  await frame(page, shot4[1]).click();
  await frame(page, shot5[2]).click({ modifiers: ['Shift'] });
  await frame(page, shot5[0]).click({ modifiers: ['Shift'] });
  await expect(bar(page)).toHaveAccessibleName('Actions for 3 selected');
  await expect(bar(page).getByText('3 selected')).toBeVisible();
  await expect(bar(page).getByRole('button', { name: 'Download 3' })).toBeVisible();
  await expectUnder(page, shot5[0]);
  await page.screenshot({ path: join(SHOTS, 'bar-several.png') });
  // with the portrait take too, the lowest is that one
  await frame(page, place.chosen).click({ modifiers: ['Shift'] });
  await expect(bar(page)).toHaveAccessibleName('Actions for 4 selected');
  await expectUnder(page, place.chosen);
  const download = page.waitForEvent('download');
  await bar(page).getByRole('button', { name: 'Download 4' }).click();
  await download;
});

test('a freely moved frame, the Final video board, a landscape and a portrait frame', async ({ page }) => {
  await signIn(page, 'admin');
  await openCanvas(page, place.ref, place.chosen);
  // landscape (320 x 180) and portrait (720 x 1280)
  const landscape = place.takes[4][0];
  for (const id of [landscape, place.chosen]) {
    await frame(page, id).click();
    await zoomTo(page, 0.75, id);
    const at = await expectUnder(page, id);
    expect(at.shot.height > at.shot.width).toBe(id === place.chosen);
  }
  // the finished cut on Final video
  await page.keyboard.press('1'); // everything in view again
  await page.waitForTimeout(900);
  await frame(page, place.final).click();
  await zoomTo(page, 0.75, place.final);
  await expectUnder(page, place.final);
  await expect(page.locator('[class*="board-chip"]', { hasText: 'Final video' })).toBeVisible();
  // the last take of the last shot moved freely, below the board: the bar under it, with Put back
  const last = place.takes[8][2];
  await page.keyboard.press('1');
  await page.waitForTimeout(900);
  await frame(page, last).click();
  await zoomTo(page, 0.5, last);
  const box = (await frame(page, last).boundingBox())!;
  const x = box.x + box.width / 2;
  const y = box.y + 30;
  await page.mouse.move(x, y);
  await page.mouse.down();
  for (let i = 1; i <= 12; i++) await page.mouse.move(x + (40 * i) / 12, y + (box.height * 3.5 * i) / 12);
  await page.mouse.up();
  await page.waitForTimeout(800);
  const moved = (await frame(page, last).boundingBox())!;
  expect(moved.y).toBeGreaterThan(box.y + box.height);
  await frame(page, last).click();
  await expectUnder(page, last, false);
  await expect(bar(page).getByRole('button', { name: 'Put back in its place', exact: true })).toBeVisible();
  await page.screenshot({ path: join(SHOTS, 'bar-free.png') });
  await bar(page).getByRole('button', { name: 'Put back in its place', exact: true }).click();
  await page.waitForTimeout(800);
  await frame(page, last).click();
  await expectUnder(page, last);
});

test('below 25 % there is no bar; from 25 % it is always there', async ({ page }) => {
  await signIn(page, 'admin');
  await openCanvas(page, place.ref, place.chosen);
  await frame(page, place.chosen).click();
  await zoomTo(page, 0.24, place.chosen);
  await expect(bar(page)).toHaveCount(0);
  await zoomTo(page, 0.25, place.chosen);
  await expect(bar(page)).toBeVisible();
  await expectUnder(page, place.chosen);
  await zoomTo(page, 0.3, place.chosen);
  await expectUnder(page, place.chosen);
});

test('500 frames: panning with a selection stays smooth', async ({ page }) => {
  test.setTimeout(120_000);
  await signIn(page, 'admin');
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto(`/canvas/${place.dense.ref}`);
  // 500 frames in the layout (only those near the screen are drawn: Board.tsx)
  await expect(page.getByRole('button', { name: 'Shot 500', exact: true })).toBeAttached({ timeout: 30_000 });
  await expect(page.locator('[data-picture]').first()).toBeVisible({ timeout: 30_000 });
  await panel(page, false);
  /** The frames of a slow pan, timed: [average ms, longest ms]. */
  const timed = async () => {
    await page.evaluate(() => {
      const w = window as unknown as { gaps: number[]; timing: boolean };
      w.gaps = [];
      w.timing = true;
      let last = performance.now();
      const tick = (now: number) => {
        w.gaps.push(now - last);
        last = now;
        if (w.timing) requestAnimationFrame(tick);
      };
      requestAnimationFrame(tick);
    });
    await pan(page, -300, -150);
    await pan(page, 300, 150);
    return page.evaluate(() => {
      const w = window as unknown as { gaps: number[]; timing: boolean };
      w.timing = false;
      const gaps = w.gaps.slice(2).sort((a, b) => a - b);
      return [gaps.reduce((a, b) => a + b, 0) / gaps.length, gaps[Math.floor(gaps.length * 0.95)]];
    });
  };
  // near enough for the bar (it isn't shown below 25 %, where the whole canvas is fitted), both timings at that zoom
  const pick = Number(await page.locator('[data-picture]').nth(3).getAttribute('data-frame'));
  await zoomTo(page, 0.5, pick);
  const [plain] = await timed();
  await frame(page, pick).click();
  await expect(bar(page)).toBeVisible();
  const [selected, slowest] = await timed();
  console.log(
    `500 frames: a frame of a pan ${plain.toFixed(1)} ms, with a selection ${selected.toFixed(1)} ms (95th ${slowest.toFixed(1)} ms)`,
  );
  expect(selected).toBeLessThan(plain * 1.25 + 4); // no visible slowdown
  expect(slowest).toBeLessThan(100);
});
