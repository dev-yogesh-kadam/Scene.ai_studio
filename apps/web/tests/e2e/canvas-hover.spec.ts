// Task 13: the Library closes by itself (a press on the canvas, Esc), keeping its tab and words; frames play when the
// pointer rests on them (a clip silent and repeating, its sound button for this visit, a sound with sound), the play
// button pins, never two sounds, nothing loads before the pointer rests, and nothing plays while dragging, drawing,
// with the setting off or with reduced motion. Small made-up clips (fixtures/hover-*.webm, hover-sound.ogg, made with
// ffmpeg's test patterns). Screenshots for the report go to SHOTS_DIR when it is set.

import { expect, test, type Browser, type Page } from '@playwright/test';
import { spawnSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, readFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { REPO } from '../support/studio.mjs';
import { cloneItem, forgetSound, runSql } from './db';
import { project } from './seed';
import { signIn } from './signin';
import { watch } from './watch';

const ADDRESS = { 'cf-connecting-ip': `203.0.113.${1 + Math.floor(Math.random() * 250)}` };
test.use({ extraHTTPHeaders: ADDRESS });

const FIXTURES = join(REPO, 'apps', 'web', 'tests', 'e2e', 'fixtures');
const PNG = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==',
  'base64',
);
const SHOTS = process.env.SHOTS_DIR ?? '';
const files = {
  loud: { name: 'Loud.webm', mime: 'video/webm', data: readFileSync(join(FIXTURES, 'hover-sound.webm')) },
  quiet: { name: 'Quiet.webm', mime: 'video/webm', data: readFileSync(join(FIXTURES, 'hover-silent.webm')) },
  song: { name: 'Song.ogg', mime: 'audio/ogg', data: readFileSync(join(FIXTURES, 'hover-sound.ogg')) },
  pic: { name: 'Pic.png', mime: 'image/png', data: PNG },
};

async function owner(browser: Browser, options: Parameters<Browser['newContext']>[0] = {}) {
  const page = await (await browser.newContext({ extraHTTPHeaders: ADDRESS, ...options })).newPage();
  await signIn(page, 'admin');
  return page;
}

async function upload(page: Page, projectId: number | null, file: (typeof files)['loud']) {
  const up = await page.request.post('/api/library/upload', {
    multipart: {
      file: { name: file.name, mimeType: file.mime, buffer: file.data },
      project_id: projectId ? String(projectId) : '',
    },
  });
  expect(up.ok(), await up.text()).toBe(true);
  return ((await up.json()) as { id: number }).id;
}

async function canvas(page: Page, name: string, which: (keyof typeof files)[]) {
  const place = await project(page, `${name} ${Date.now()}`);
  const ids: Record<string, number> = {};
  for (const key of which) ids[key] = await upload(page, place.id, files[key]);
  return { ...place, ids };
}

const frame = (page: Page, id: number) => page.locator(`[data-frame="${id}"]`);
const library = (page: Page) => page.getByRole('dialog', { name: 'Library' });
const libraryButton = (page: Page) =>
  page.getByRole('toolbar', { name: 'Canvas tools' }).getByRole('button', { name: 'Library', exact: true });
const fileAsks = (page: Page) => {
  const asked: string[] = [];
  page.on('request', (r) => {
    if (/\/api\/(library|kit)\/\d+\/file/.test(r.url())) asked.push(r.url());
  });
  return asked;
};
/** The clip element of a frame: whether it plays, silent or heard, and its source. */
const clip = async (page: Page, id: number) => {
  const video = frame(page, id).locator('video');
  if (!(await video.count())) return null; // never played: no clip element yet
  return video.evaluate((v: HTMLVideoElement) => ({ paused: v.paused, muted: v.muted, src: v.getAttribute('src') }));
};

/** The board no longer moves under the pointer (a fit's glide is over): its transform stays the same. */
async function still(page: Page) {
  const world = page.locator('[data-tool] > div').first();
  let was = '';
  await expect
    .poll(
      async () => {
        const now = await world.evaluate((el) => (el as HTMLElement).style.transform);
        const same = now === was;
        was = now;
        return same;
      },
      { intervals: [300] },
    )
    .toBe(true);
}

async function open(page: Page, ref: string, first: number) {
  await page.goto(`/canvas/${ref}`);
  await expect(frame(page, first)).toBeVisible({ timeout: 20_000 });
  const panel = page.getByRole('complementary', { name: 'Make something' });
  if (await panel.isVisible()) {
    await page.keyboard.press('Control+j');
    await expect(panel).toBeHidden();
  }
  await still(page);
}

/** The pointer onto the middle of a frame (moving there, as a hand does), for `rest` ms. */
async function rest(page: Page, id: number, ms: number) {
  const box = (await frame(page, id).boundingBox())!;
  await page.mouse.move(box.x + box.width / 2 - 10, box.y + box.height / 3);
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 3, { steps: 3 });
  await page.waitForTimeout(ms);
}
const away = (page: Page) => page.mouse.move(8, 400, { steps: 4 });

async function shot(page: Page, name: string, theme: 'light' | 'dark') {
  if (!SHOTS) return;
  mkdirSync(SHOTS, { recursive: true });
  await page.evaluate((t) => (document.documentElement.dataset.theme = t), theme);
  await page.waitForTimeout(300);
  await page.screenshot({ path: join(SHOTS, `${name}-${theme}.png`) });
}

test('the Library closes with a press on the canvas or Esc, stays open for the wheel and adding, keeps its tab and words', async ({
  browser,
}) => {
  const page = await owner(browser);
  const problems = watch(page);
  const place = await canvas(page, 'Library closes', ['pic']);
  const elsewhere = await upload(page, null, files.pic); // in no project: "+ Add to canvas"
  const another = await upload(page, null, { ...files.pic, name: 'Other.png' });
  await open(page, place.ref, place.ids.pic);

  // the layout: the title at the left, × in the right corner, the search field the full width
  await libraryButton(page).click();
  await expect(library(page)).toBeVisible();
  const panel = (await library(page).boundingBox())!;
  const close = (await library(page).getByRole('button', { name: 'Close the library' }).boundingBox())!;
  const title = (await library(page).getByText('Library', { exact: true }).boundingBox())!;
  const search = library(page).getByRole('textbox', { name: 'Search the library' });
  const field = (await search.boundingBox())!;
  expect(panel.x + panel.width - (close.x + close.width)).toBeLessThan(20);
  expect(title.x - panel.x).toBeLessThan(20);
  expect(field.width).toBeGreaterThan(panel.width - 40);
  await expect(search).toHaveCSS('border-top-style', 'solid');
  for (const theme of ['light', 'dark'] as const) await shot(page, 'library', theme);

  // the tab and the words, then a press on the empty board: closed; opened again: as it was
  await library(page).getByRole('button', { name: 'Images' }).click();
  await search.fill('Pic');
  const stage = (await page.locator('[data-tool]').boundingBox())!;
  await page.mouse.click(stage.x + stage.width - 420, stage.y + stage.height - 120);
  await expect(library(page)).toBeHidden();
  await page.keyboard.press('h'); // the keys work at once
  await expect(page.locator('[data-tool]')).toHaveAttribute('data-tool', 'pan');
  await page.keyboard.press('v');
  await libraryButton(page).click();
  await expect(search).toHaveValue('Pic');
  await expect(library(page).getByRole('button', { name: 'Images' })).toHaveAttribute('aria-pressed', 'true');

  // the wheel, Ctrl+wheel and the middle button keep it open
  await page.mouse.move(stage.x + stage.width - 420, stage.y + stage.height - 120);
  await page.mouse.wheel(0, 120);
  await page.keyboard.down('Control');
  await page.mouse.wheel(0, -120);
  await page.keyboard.up('Control');
  await page.mouse.down({ button: 'middle' });
  await page.mouse.move(stage.x + stage.width - 380, stage.y + stage.height - 100);
  await page.mouse.up({ button: 'middle' });
  await expect(library(page)).toBeVisible();

  // adding two items keeps it open
  await search.fill('');
  await library(page).getByRole('button', { name: 'All' }).click();
  // each by its name: the list comes again a moment after the words change, so its order is no guide
  for (const [id, name] of [
    [elsewhere, 'Pic'],
    [another, 'Other'],
  ] as const) {
    await library(page).locator('button', { hasText: '+ Add to canvas' }).filter({ hasText: name }).click();
    await expect(frame(page, id)).toBeVisible({ timeout: 15_000 });
  }
  await expect(library(page)).toBeVisible();

  // Esc: with words in the box, the words go first; then the Library, the focus on its button
  await search.fill('zzz');
  await search.press('Escape');
  await expect(search).toHaveValue('');
  await expect(library(page)).toBeVisible();
  await search.press('Escape');
  await expect(library(page)).toBeHidden();
  await expect(libraryButton(page)).toBeFocused();

  // the button opens and closes it, once each press
  await libraryButton(page).click();
  await expect(library(page)).toBeVisible();
  await libraryButton(page).click();
  await expect(library(page)).toBeHidden();

  // a press on a frame closes it, and selects the frame
  await libraryButton(page).click();
  await frame(page, place.ids.pic).click();
  await expect(library(page)).toBeHidden();
  await expect(page.getByRole('button', { name: 'Info', exact: true })).toBeVisible();
  expect(problems).toEqual([]);
});

test('a clip plays silent on rest, stops and stops loading on leave; its sound button lasts the visit', async ({
  browser,
}) => {
  const page = await owner(browser);
  const asked = fileAsks(page);
  const place = await canvas(page, 'Hover video', ['loud', 'quiet']);
  // the files come slowly, so leaving one is leaving it half-loaded
  await page.route(/\/api\/library\/\d+\/file/, async (route) => {
    await new Promise((done) => setTimeout(done, 1500));
    await route.continue().catch(() => {}); // a clip left meanwhile: its request was dropped (that is the point)
  });
  await open(page, place.ref, place.ids.loud);
  expect(asked).toEqual([]); // posters only

  await rest(page, place.ids.loud, 100); // passing over plays nothing
  await away(page);
  await page.waitForTimeout(300);
  expect(asked).toEqual([]);

  await rest(page, place.ids.loud, 400);
  await expect.poll(() => clip(page, place.ids.loud)).toMatchObject({ paused: false, muted: true });
  expect(asked.length).toBeGreaterThan(0);
  await away(page);
  await expect.poll(() => clip(page, place.ids.loud)).toMatchObject({ paused: true, src: null }); // download stopped

  // the sound button: on the clip with sound only (its context says so), "Turn sound on"
  await page.unroute(/\/api\/library\/\d+\/file/);
  const button = frame(page, place.ids.loud).getByRole('button', { name: 'Turn sound on for Loud' });
  await expect(button).toHaveCount(1);
  await expect(frame(page, place.ids.quiet).locator('[data-sound]')).toHaveCount(0);
  await rest(page, place.ids.quiet, 600);
  await expect.poll(() => clip(page, place.ids.quiet)).toMatchObject({ paused: false });
  await expect(frame(page, place.ids.quiet).locator('[data-sound]')).toHaveCount(0); // none found when it plays
  await away(page);

  await rest(page, place.ids.loud, 500);
  await button.click(); // sound on, for the one playing, without starting again
  await expect.poll(() => clip(page, place.ids.loud)).toMatchObject({ paused: false, muted: false });
  await expect(frame(page, place.ids.loud).getByRole('button', { name: 'Turn sound off for Loud' })).toBeVisible();
  for (const theme of ['light', 'dark'] as const) await shot(page, 'hovered-frame-sound', theme);
  await away(page);
  await rest(page, place.ids.loud, 500); // the next time: heard, as chosen
  await expect.poll(() => clip(page, place.ids.loud)).toMatchObject({ paused: false, muted: false });
  await away(page);

  await page.reload(); // a new visit starts silent
  await expect(frame(page, place.ids.loud)).toBeVisible({ timeout: 20_000 });
  await page.waitForTimeout(500);
  await rest(page, place.ids.loud, 500);
  await expect.poll(() => clip(page, place.ids.loud)).toMatchObject({ paused: false, muted: true });
});

test('a sound plays on rest, fades and goes on from there; a refused play asks for a click, no error', async ({
  browser,
}) => {
  const page = await owner(browser);
  const problems = watch(page);
  const place = await canvas(page, 'Hover sound', ['song']);
  await open(page, place.ref, place.ids.song);
  await page.mouse.click(8, 400); // the page may make sound now (a click)
  const play = frame(page, place.ids.song).locator('[data-play]');
  const where = frame(page, place.ids.song).getByRole('slider', { name: 'Where Song is' });
  await rest(page, place.ids.song, 1300);
  await expect(play).toHaveAttribute('aria-label', 'Pause Song');
  await away(page);
  await expect(play).toHaveAttribute('aria-label', 'Play Song'); // faded and paused
  const was = Number(await where.getAttribute('aria-valuenow'));
  expect(was).toBeGreaterThan(0);
  await rest(page, place.ids.song, 600);
  await expect(play).toHaveAttribute('aria-label', 'Pause Song');
  expect(Number(await where.getAttribute('aria-valuenow'))).toBeGreaterThanOrEqual(was); // on from where it was
  await away(page);

  // a browser that refuses sound before the first click: the hint on the play button, nothing said as an error
  const strict = await owner(browser);
  const strictProblems = watch(strict);
  await strict.addInitScript(() => {
    const real = HTMLMediaElement.prototype.play;
    HTMLMediaElement.prototype.play = function (this: HTMLMediaElement) {
      if (!this.muted) return Promise.reject(new DOMException('Sound needs a click first.', 'NotAllowedError'));
      return real.call(this);
    };
    Object.defineProperty(navigator, 'userActivation', { value: { hasBeenActive: false, isActive: false } });
  });
  await open(strict, place.ref, place.ids.song);
  await rest(strict, place.ids.song, 600);
  await expect(frame(strict, place.ids.song).locator('[data-play]')).toHaveAttribute(
    'title',
    'Click once to allow sound',
  );
  expect(strictProblems).toEqual([]);
  expect(problems).toEqual([]);
});

test('the play button pins: it goes on after leaving, another hover plays silent beside it, never two sounds', async ({
  browser,
}) => {
  const page = await owner(browser);
  const place = await canvas(page, 'Hover pin', ['loud', 'quiet']);
  await open(page, place.ref, place.ids.loud);
  // Quiet pinned (pressed with the keyboard: no hover first), heard
  await frame(page, place.ids.quiet).locator('[data-play]').focus();
  await page.keyboard.press('Enter');
  await expect.poll(() => clip(page, place.ids.quiet)).toMatchObject({ paused: false, muted: false });
  await away(page);
  await page.waitForTimeout(400);
  expect(await clip(page, place.ids.quiet)).toMatchObject({ paused: false, muted: false }); // pinned: goes on
  // Loud hovered beside it: silent, and Quiet goes on
  await rest(page, place.ids.loud, 600);
  await expect.poll(() => clip(page, place.ids.loud)).toMatchObject({ paused: false, muted: true });
  expect(await clip(page, place.ids.quiet)).toMatchObject({ paused: false });
  // Loud's sound turned on while Quiet is pinned and heard: Quiet stops, one sound only
  await frame(page, place.ids.loud).getByRole('button', { name: 'Turn sound on for Loud' }).click();
  await expect.poll(() => clip(page, place.ids.loud)).toMatchObject({ paused: false, muted: false });
  await expect.poll(() => clip(page, place.ids.quiet)).toMatchObject({ paused: true });
  const heard = await page.evaluate(
    () => [...document.querySelectorAll('video')].filter((v) => !v.paused && !v.muted).length,
  );
  expect(heard).toBe(1);
  // the bar of the hovered (not pinned) clip: a click jumps and pins nothing; leaving stops it
  const bar = frame(page, place.ids.loud).getByRole('slider', { name: 'Where Loud is' });
  const b = (await bar.boundingBox())!;
  await page.mouse.move(b.x + b.width * 0.2, b.y + b.height / 2, { steps: 2 });
  await page.mouse.click(b.x + b.width * 0.2, b.y + b.height / 2);
  await away(page);
  await expect.poll(() => clip(page, place.ids.loud)).toMatchObject({ paused: true });
});

test('a pinned clip says its sound right; Tab, Space and Enter work the buttons, named for the clip', async ({
  browser,
}) => {
  const page = await owner(browser);
  const place = await canvas(page, 'Hover keys', ['loud']);
  await open(page, place.ref, place.ids.loud);
  const play = frame(page, place.ids.loud).getByRole('button', { name: 'Play Loud' });
  await play.focus();
  await page.waitForTimeout(500);
  expect(await clip(page, place.ids.loud)).toBeNull(); // focus alone plays nothing
  await page.keyboard.press(' ');
  await expect.poll(() => clip(page, place.ids.loud)).toMatchObject({ paused: false, muted: false });
  // pinned, heard: the speaker says so, with no hover at all
  const speaker = frame(page, place.ids.loud).locator('[data-sound]');
  await expect(speaker).toHaveAttribute('aria-label', 'Turn sound off for Loud');
  await page.keyboard.press('Tab'); // from play to its speaker
  await expect(speaker).toBeFocused();
  await page.keyboard.press('Enter');
  await expect.poll(() => clip(page, place.ids.loud)).toMatchObject({ muted: true });
  await expect(speaker).toHaveAttribute('aria-label', 'Turn sound on for Loud');
  await frame(page, place.ids.loud).getByRole('button', { name: 'Pause Loud' }).click();
  await expect.poll(() => clip(page, place.ids.loud)).toMatchObject({ paused: true });
});

test('hover stops at once and starts nothing on zoom, a pan, Text, a dialog, the viewer; the Library closes on a drag', async ({
  browser,
}) => {
  const page = await owner(browser);
  const asked = fileAsks(page);
  const place = await canvas(page, 'Hover stops', ['loud', 'quiet']);
  await open(page, place.ref, place.ids.loud);
  const playingNow = async () => (await clip(page, place.ids.quiet))?.paused === false;
  const startHover = async () => {
    await rest(page, place.ids.quiet, 600);
    await expect.poll(playingNow).toBe(true);
  };
  // zoom with Ctrl+wheel: stops, and nothing starts until the pointer moves
  await startHover();
  await page.keyboard.down('Control');
  await page.mouse.wheel(0, -100);
  await page.keyboard.up('Control');
  await expect.poll(playingNow).toBe(false);
  await page.waitForTimeout(500);
  expect(await playingNow()).toBe(false);
  await away(page);
  await page.keyboard.press('1');
  await still(page);
  // a pan with the middle button
  await startHover();
  const box = (await frame(page, place.ids.quiet).boundingBox())!;
  await page.mouse.down({ button: 'middle' });
  await page.mouse.move(box.x + 60, box.y + 60, { steps: 4 });
  await page.mouse.up({ button: 'middle' });
  await expect.poll(playingNow).toBe(false);
  await page.keyboard.press('1');
  await still(page);
  // the Text tool
  await startHover();
  await page.keyboard.press('t');
  await expect.poll(playingNow).toBe(false);
  await rest(page, place.ids.quiet, 600);
  expect(await playingNow()).toBe(false);
  await page.keyboard.press('v');
  // a dialog (the keyboard sheet)
  await startHover();
  await page.keyboard.press('?');
  await expect(page.locator('dialog[open]')).toHaveCount(1);
  await expect.poll(playingNow).toBe(false);
  await page.keyboard.press('Escape');
  await expect(page.locator('dialog[open]')).toHaveCount(0);
  // the viewer (a double click), with something pinned: both stop
  await frame(page, place.ids.loud).locator('[data-play]').click();
  await expect.poll(() => clip(page, place.ids.loud)).toMatchObject({ paused: false });
  await startHover();
  await frame(page, place.ids.quiet).dblclick({ position: { x: 120, y: 20 } });
  await expect(page.locator('dialog[open]')).toHaveCount(1);
  await expect.poll(playingNow).toBe(false);
  await expect.poll(() => clip(page, place.ids.loud)).toMatchObject({ paused: true });
  await page.keyboard.press('Escape');
  await expect(page.locator('dialog[open]')).toHaveCount(0);
  expect(asked.length).toBeGreaterThan(0);

  // a drag on the canvas while the Library is open: it closes, and the drag happens (the frame moves freely)
  await libraryButton(page).click();
  await expect(library(page)).toBeVisible();
  const f = (await frame(page, place.ids.quiet).boundingBox())!;
  await page.mouse.move(f.x + f.width / 2, f.y + 20);
  await page.mouse.down();
  await page.mouse.move(f.x + f.width * 3.5, f.y + 20, { steps: 8 });
  await page.mouse.up();
  await expect(library(page)).toBeHidden();
  await expect
    .poll(async () => {
      const marks = (await (await page.request.get(`/api/boards/canvas-marks?project=${place.id}`)).json()) as {
        data: { free?: Record<string, unknown> };
      };
      return Object.keys(marks.data.free ?? {});
    })
    .toContain(String(place.ids.quiet));
});

test('a NeuralCore clip plays; an old clip finds its sound after it plays; at most three clips stay loaded', async ({
  browser,
}) => {
  const page = await owner(browser);
  const place = await canvas(page, 'Hover more', ['quiet']);
  // a NeuralCore entry that is a clip of its own
  const entry = await page.request.post('/api/kit', {
    multipart: {
      file: { name: 'scene.webm', mimeType: 'video/webm', buffer: files.loud.data },
      name: 'Scene clip',
      type: 'location',
      project_id: String(place.id),
    },
  });
  expect(entry.ok(), await entry.text()).toBe(true);
  const kit = 'kit:' + ((await entry.json()) as { id: number }).id;
  // an item made before Studio kept whether it has sound
  const old = await upload(page, place.id, { ...files.loud, name: 'Old.webm' });
  forgetSound(old);
  const more = [];
  for (let i = 0; i < 4; i++) more.push(await upload(page, place.id, { ...files.quiet, name: `Q${i}.webm` }));
  await open(page, place.ref, place.ids.quiet);

  const kitFrame = page.locator(`[data-frame="${kit}"]`);
  await expect(kitFrame).toBeVisible();
  const kb = (await kitFrame.boundingBox())!;
  await page.mouse.move(kb.x + kb.width / 2 - 10, kb.y + kb.height / 3);
  await page.mouse.move(kb.x + kb.width / 2, kb.y + kb.height / 3, { steps: 3 });
  await expect
    .poll(() =>
      kitFrame
        .locator('video')
        .evaluate((v: HTMLVideoElement) => !v.paused)
        .catch(() => false),
    )
    .toBe(true);
  await away(page);

  await expect(frame(page, old).locator('[data-sound]')).toHaveCount(0); // not known yet
  await rest(page, old, 1500);
  await expect(frame(page, old).getByRole('button', { name: 'Turn sound on for Old' })).toBeVisible();
  await away(page);

  // five clips played and left: at most three keep their source
  for (const id of [place.ids.quiet, ...more]) {
    await rest(page, id, 900);
    await away(page);
    await page.waitForTimeout(200);
  }
  const loaded = await page.evaluate(
    () => [...document.querySelectorAll('[data-frame] video')].filter((v) => v.getAttribute('src')).length,
  );
  expect(loaded).toBeLessThanOrEqual(3);
});

test('nothing plays while dragging, with Brush or Space, with the setting off or with reduced motion', async ({
  browser,
}) => {
  const page = await owner(browser);
  const asked = fileAsks(page);
  const place = await canvas(page, 'Hover never', ['loud', 'quiet']);
  await open(page, place.ref, place.ids.loud);
  // a drag: the press and the move, then a rest on it while held
  const box = (await frame(page, place.ids.loud).boundingBox())!;
  await page.mouse.move(box.x + box.width / 2, box.y + 30);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width / 2 + 60, box.y + 60, { steps: 5 });
  await page.waitForTimeout(500);
  await page.mouse.up();
  await page.keyboard.press('Control+z'); // the frame back where it was
  await away(page);
  // Brush on
  await page.keyboard.press('b');
  await rest(page, place.ids.quiet, 500);
  await away(page);
  await page.keyboard.press('v');
  // Space held (a pan)
  await page.keyboard.down(' ');
  await rest(page, place.ids.quiet, 500);
  await page.keyboard.up(' ');
  await away(page);
  await page.waitForTimeout(300);
  expect(asked).toEqual([]);

  // the setting off (Settings: "Play frames when I point at them")
  await page.goto('/settings');
  const toggle = page.getByRole('switch', { name: 'Play frames when I point at them' });
  await expect(toggle).toBeChecked();
  await toggle.click();
  await expect.poll(async () => (await (await page.request.get('/api/preferences')).json()).hover_play).toBe(false);
  await open(page, place.ref, place.ids.loud);
  await rest(page, place.ids.loud, 600);
  await away(page);
  expect(asked).toEqual([]);
  await page.request.put('/api/preferences', { data: { hover_play: true } });

  // reduced motion on the computer: clips don't start by themselves; play still works
  const calm = await owner(browser, { reducedMotion: 'reduce' });
  const calmAsked = fileAsks(calm);
  await open(calm, place.ref, place.ids.loud);
  await rest(calm, place.ids.loud, 600);
  expect(calmAsked).toEqual([]);
  await frame(calm, place.ids.loud).locator('[data-play]').click();
  await expect.poll(() => clip(calm, place.ids.loud)).toMatchObject({ paused: false });
});

test('three hundred frames: moving the pointer across them asks for no clip', async ({ browser }) => {
  test.setTimeout(120_000);
  const page = await owner(browser);
  const asked = fileAsks(page);
  const place = await canvas(page, 'Hover many', ['quiet']);
  cloneItem(place.ids.quiet, 299);
  await page.goto(`/canvas/${place.ref}`);
  await expect(page.locator('[data-frame]').nth(40)).toBeAttached({ timeout: 30_000 });
  const panel = page.getByRole('complementary', { name: 'Make something' });
  if (await panel.isVisible()) await page.keyboard.press('Control+j');
  await page.keyboard.press('0'); // 100%: frames full size, where hover could play
  await page.waitForTimeout(600);
  const stage = (await page.locator('[data-tool]').boundingBox())!;
  for (let y = stage.y + 80; y < stage.y + stage.height - 80; y += 60)
    for (let x = stage.x + 100; x < stage.x + stage.width - 100; x += 90) {
      await page.mouse.move(x, y);
      await page.waitForTimeout(25);
    }
  await away(page);
  await page.waitForTimeout(400);
  expect(asked).toEqual([]);
});

/** A made-up clip larger than a preview (Task 48), made here with ffmpeg's test sources: 1280 x 720, 2 s, with sound. */
function wideClip(name: string) {
  const python = join(REPO, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python');
  const exe = spawnSync(python, ['-c', 'import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())'], {
    encoding: 'utf8',
  }).stdout.trim();
  const file = join(mkdtempSync(join(tmpdir(), 'scene-preview-')), name);
  const made = spawnSync(exe, [
    '-y',
    '-loglevel',
    'error',
    '-f',
    'lavfi',
    '-i',
    'testsrc2=d=2:s=1280x720:r=30',
    '-f',
    'lavfi',
    '-i',
    'sine=d=2',
    '-c:v',
    'libx264',
    '-pix_fmt',
    'yuv420p',
    '-c:a',
    'aac',
    '-shortest',
    file,
  ]);
  expect(made.status, String(made.stderr)).toBe(0);
  return { name, mime: 'video/mp4', data: readFileSync(file) };
}

const hasPreview = async (page: Page, id: number) =>
  ((await (await page.request.get(`/api/library/${id}`)).json()) as { has_preview?: boolean }).has_preview;

test('Task 48: hover plays the small preview; the viewer and the download have the original; an older clip asks for one', async ({
  browser,
}) => {
  test.setTimeout(120_000);
  const page = await owner(browser);
  const place = await project(page, `Previews ${Date.now()}`);
  const wide = wideClip('Wide.mp4');
  const made = await upload(page, place.id, wide);
  const older = await upload(page, place.id, wideClip('Older.mp4'));
  await expect.poll(() => hasPreview(page, made), { timeout: 60_000 }).toBe(true);
  await expect.poll(() => hasPreview(page, older), { timeout: 60_000 }).toBe(true);
  // the second stands for a video from before previews: none known yet
  runSql('UPDATE generations SET preview_bytes = NULL, preview_seconds = NULL WHERE id = %s', [older]);
  expect(await hasPreview(page, older)).toBe(false);

  const asks: string[] = [];
  page.on('request', (r) => {
    if (/\/api\/library\/\d+\/preview$/.test(new URL(r.url()).pathname))
      asks.push(`${r.method()} ${new URL(r.url()).pathname}`);
  });
  await open(page, place.ref, made);
  await rest(page, made, 900);
  await expect.poll(async () => (await clip(page, made))?.src).toBe(`/api/library/${made}/preview`);
  await expect.poll(async () => (await clip(page, made))?.paused).toBe(false);
  await away(page);

  // the viewer plays the original
  await frame(page, made).dblclick();
  const viewer = page.getByRole('dialog', { name: 'Viewer' });
  await expect(viewer).toBeVisible();
  await expect(viewer.locator('video')).toHaveAttribute('src', new RegExp(`/api/library/${made}/file`));
  await page.keyboard.press('Escape');
  await expect(viewer).toHaveCount(0);
  // the download is the original, byte for byte
  const down = await page.request.get(`/api/library/${made}/file?download=true`);
  expect(Buffer.compare(await down.body(), wide.data)).toBe(0);

  // an older clip: the original plays, and its preview is asked for once
  await rest(page, older, 900);
  await expect.poll(async () => (await clip(page, older))?.src).toBe(`/api/library/${older}/file`);
  await expect.poll(() => asks).toContain(`POST /api/library/${older}/preview`);
  await away(page);
  await rest(page, older, 400);
  await away(page);
  expect(asks.filter((a) => a === `POST /api/library/${older}/preview`)).toHaveLength(1);
  await expect.poll(() => hasPreview(page, older), { timeout: 60_000 }).toBe(true);
});
