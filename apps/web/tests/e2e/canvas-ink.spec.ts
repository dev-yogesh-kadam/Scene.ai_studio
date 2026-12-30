// Texts and drawings on the canvas (Task 12 Part 3): the side bar's order and keys, a text typed, kept, edited (Hindi
// and ₹, words that look like HTML shown as words, sizes 8 and 500), the brush (a stroke over a frame, the eraser,
// Space held in the middle), undo and redo (after someone else's change too), copy and delete, typing that never
// changes the tool, and a viewer's canvas. Screenshots for the report go to C:\Scene\wt\env\shots\task12 when
// SHOTS_DIR names it. The canvas is made of uploaded pictures (no provider is asked).

import { expect, test, type Browser, type Page } from '@playwright/test';
import { mkdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { REPO } from '../support/studio.mjs';
import { addGuest, cloneItem } from './db';
import { project } from './seed';
import { signIn } from './signin';
import { watch } from './watch';

const ADDRESS = { 'cf-connecting-ip': `203.0.113.${1 + Math.floor(Math.random() * 250)}` };
test.use({ extraHTTPHeaders: ADDRESS });

const PNG = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==',
  'base64',
);
type Ink = {
  type: string;
  text?: string;
  size?: number;
  font?: string;
  bold?: boolean;
  points?: number[];
  color?: string;
  w?: number;
  z?: number;
};
const FONT = join(REPO, 'apps', 'web', 'public', 'fonts', 'NotoSansDevanagari.ttf');

/** Whether a TrueType font has a glyph for the character (its cmap table, format 4 or 12). */
function hasGlyph(file: string, char: string) {
  const b = readFileSync(file);
  const code = char.codePointAt(0)!;
  const tables = b.readUInt16BE(4);
  let cmap = -1;
  for (let i = 0; i < tables; i++)
    if (b.toString('latin1', 12 + i * 16, 16 + i * 16) === 'cmap') cmap = b.readUInt32BE(20 + i * 16);
  if (cmap < 0) return false;
  for (let i = 0; i < b.readUInt16BE(cmap + 2); i++) {
    const at = cmap + b.readUInt32BE(cmap + 8 + i * 8);
    const format = b.readUInt16BE(at);
    if (format === 4) {
      const segs = b.readUInt16BE(at + 6) / 2;
      const ends = at + 14;
      const starts = ends + segs * 2 + 2;
      const deltas = starts + segs * 2;
      const ranges = deltas + segs * 2;
      for (let s = 0; s < segs; s++) {
        const end = b.readUInt16BE(ends + s * 2);
        const start = b.readUInt16BE(starts + s * 2);
        if (code < start || code > end) continue;
        const range = b.readUInt16BE(ranges + s * 2);
        if (!range) return ((code + b.readInt16BE(deltas + s * 2)) & 0xffff) !== 0;
        const glyph = b.readUInt16BE(ranges + s * 2 + range + (code - start) * 2);
        return glyph !== 0;
      }
    } else if (format === 12) {
      const groups = b.readUInt32BE(at + 12);
      for (let g = 0; g < groups; g++) {
        const start = b.readUInt32BE(at + 16 + g * 12);
        const end = b.readUInt32BE(at + 20 + g * 12);
        if (code >= start && code <= end) return true;
      }
    }
  }
  return false;
}
type Marks = { data: { free?: Record<string, unknown>; items?: Record<string, Ink> }; rev: number };
const SHOTS = process.env.SHOTS_DIR ?? '';

async function owner(browser: Browser) {
  const page = await (await browser.newContext({ extraHTTPHeaders: ADDRESS })).newPage();
  await signIn(page, 'admin');
  return page;
}

async function person(browser: Browser, name: string) {
  const page = await (await browser.newContext({ extraHTTPHeaders: ADDRESS })).newPage();
  const account = {
    email: `ink-${Date.now()}-${Math.random().toString(36).slice(2, 6)}@local.test`,
    name,
    password: 'Canvas-person-2026-pass',
  };
  const made = await page.request.post('/api/auth/register', { data: account });
  expect(made.ok(), await made.text()).toBe(true);
  return { page, ...account };
}

async function frames(page: Page, name: string, letters: string[]) {
  const place = await project(page, `${name} ${Date.now()}`);
  const ids: Record<string, number> = {};
  for (const letter of letters) {
    const up = await page.request.post('/api/library/upload', {
      multipart: { file: { name: `${letter}.png`, mimeType: 'image/png', buffer: PNG }, project_id: String(place.id) },
    });
    expect(up.ok(), await up.text()).toBe(true);
    ids[letter] = ((await up.json()) as { id: number }).id;
  }
  return { ...place, ids };
}

const marks = async (page: Page, id: number) =>
  (await (await page.request.get(`/api/boards/canvas-marks?project=${id}`)).json()) as Marks;
const inks = async (page: Page, id: number) => Object.entries((await marks(page, id)).data.items ?? {});
const frame = (page: Page, id: number | string) => page.locator(`[data-frame="${id}"]`);
const tool = (page: Page, name: string) =>
  page.getByRole('toolbar', { name: 'Canvas tools' }).getByRole('button', { name, exact: true });
const stage = (page: Page) => page.locator('[data-tool]');

async function open(page: Page, ref: string, first: number) {
  await page.goto(`/canvas/${ref}`);
  await expect(frame(page, first)).toBeVisible({ timeout: 20_000 });
  const panel = page.getByRole('complementary', { name: 'Make something' });
  if (await panel.isVisible()) {
    await page.keyboard.press('Control+j');
    await expect(panel).toBeHidden();
  }
  await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
}

/** A point on the empty canvas: right of the frames, at the height of the first one. */
async function empty(page: Page, id: number, right = 2.5) {
  const box = (await frame(page, id).boundingBox())!;
  return { x: box.x + box.width * right, y: box.y + box.height / 2 };
}

async function stroke(page: Page, from: { x: number; y: number }, to: { x: number; y: number }, shift = false) {
  await page.mouse.move(from.x, from.y);
  await page.mouse.down();
  if (shift) await page.keyboard.down('Shift');
  for (let i = 1; i <= 12; i++)
    await page.mouse.move(from.x + ((to.x - from.x) * i) / 12, from.y + ((to.y - from.y) * i) / 12);
  await page.mouse.up();
  if (shift) await page.keyboard.up('Shift');
}

async function shot(page: Page, name: string, theme: 'light' | 'dark') {
  if (!SHOTS) return;
  mkdirSync(SHOTS, { recursive: true });
  await page.evaluate((t) => (document.documentElement.dataset.theme = t), theme);
  await page.waitForTimeout(300);
  await page.screenshot({ path: join(SHOTS, `${name}-${theme}.png`) });
}

test('the side bar: Move · Pan | Brush · Text | Upload · Library | Show · Earlier versions | Report bug; B and T switch', async ({
  browser,
}) => {
  const page = await owner(browser);
  const place = await frames(page, 'Ink tools', ['A']);
  await open(page, place.ref, place.ids.A);
  const bar = page.getByRole('toolbar', { name: 'Canvas tools' });
  const names = await bar.locator('button').evaluateAll((all) => all.map((b) => b.getAttribute('aria-label')));
  expect(names).toEqual([
    'Move',
    'Pan',
    'Brush',
    'Text',
    'Upload an image, video or sound',
    'Library',
    'Show: All', // the shots' state filter (Task 57)
    'Earlier versions', // the canvas's saved versions (Task 40B): the project's Owner, Manager or Creator
    'Report bug',
  ]);
  const seps = await bar.evaluate((el) =>
    [...el.children].map((c) => (c.tagName === 'I' ? '|' : (c.getAttribute('aria-label') ?? ''))).join(','),
  );
  expect(seps).toContain('Pan,|,Brush,Text,|,Upload');
  expect(seps).toContain('Library,|,Show: All,Earlier versions,|,Report bug');
  await expect(tool(page, 'Brush')).toHaveAttribute('data-tip', 'Brush (B)');
  await expect(tool(page, 'Text')).toHaveAttribute('data-tip', 'Text (T)');
  await page.keyboard.press('b');
  await expect(stage(page)).toHaveAttribute('data-tool', 'brush');
  await expect(tool(page, 'Brush')).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByRole('toolbar', { name: 'Brush' })).toBeVisible();
  for (const theme of ['light', 'dark'] as const) await shot(page, 'side-bar-brush', theme);
  await page.keyboard.press('t');
  await expect(stage(page)).toHaveAttribute('data-tool', 'text');
  await expect(page.getByRole('toolbar', { name: 'Brush' })).toBeHidden();
  await page.keyboard.press('v');
  await expect(stage(page)).toHaveAttribute('data-tool', 'move');
});

test('a text: typed, kept, edited again; Hindi, ₹ and <script> shown as words; sizes 8 and 500; its bar', async ({
  browser,
}) => {
  const page = await owner(browser);
  const fonts: string[] = [];
  page.on('request', (r) => {
    if (/fonts\.(googleapis|gstatic)\.com/.test(r.url())) fonts.push(r.url());
  });
  const problems = watch(page);
  const place = await frames(page, 'Ink text', ['A']);
  await open(page, place.ref, place.ids.A);
  await page.keyboard.press('t');
  const fa = (await frame(page, place.ids.A).boundingBox())!;
  await page.mouse.click(fa.x - 120, fa.y + fa.height + 120); // well inside the screen: its bar has room
  await expect(stage(page)).toHaveAttribute('data-tool', 'move'); // one text placed: the arrow again
  const box = page.getByRole('textbox', { name: 'Text on the canvas' });
  await expect(box).toBeFocused();
  // typing in it changes no tool, and Space is a space
  await page.keyboard.type('नमस्ते ₹500 v h b t');
  await page.keyboard.press('Enter');
  await page.keyboard.type('<script>alert(1)</script>');
  await expect(stage(page)).toHaveAttribute('data-tool', 'move');
  await page.keyboard.press('Escape');
  const typed = 'नमस्ते ₹500 v h b t\n<script>alert(1)</script>';
  await expect.poll(async () => (await inks(page, place.id)).map(([, m]) => m.text)).toEqual([typed]);
  const [[id]] = await inks(page, place.id);
  const text = page.locator(`[data-ink="${id}"]`);
  await expect(text).toHaveText(typed);
  expect(await page.locator('.canvas-world script, [data-ink] script').count()).toBe(0); // words, not HTML
  // Hindi and ₹ in the app's own font (no call to Google): the font file has a glyph for each, and it is loaded
  for (const c of 'नमस्ते₹') expect(hasGlyph(FONT, c), c).toBe(true);
  await page.evaluate(() => document.fonts.load('40px "Scene Devanagari"', 'नमस्ते ₹'));
  await page.evaluate(() => document.fonts.ready);
  expect(await page.evaluate(() => document.fonts.check('40px "Scene Devanagari"', 'नमस्ते ₹'))).toBe(true);
  expect(fonts).toEqual([]);

  // an empty text goes
  await page.keyboard.press('t');
  await page.mouse.click(fa.x - 120, fa.y - 120);
  await page.keyboard.press('Escape');
  await page.waitForTimeout(800);
  expect((await inks(page, place.id)).length).toBe(1);

  // after a reload it is there; a double click edits it again; Enter on it selected does too
  await page.reload();
  await expect(text).toHaveText(typed, { timeout: 20_000 });
  await text.dblclick();
  await expect(box).toBeFocused();
  await page.keyboard.press('End');
  await page.keyboard.type('!');
  await page.mouse.click(5, 300); // a click elsewhere ends it
  await expect.poll(async () => (await inks(page, place.id))[0][1].text).toBe(typed + '!');
  await text.click();
  const bar = page.getByRole('toolbar', { name: 'Text', exact: true });
  await expect(bar).toBeVisible();
  for (const theme of ['light', 'dark'] as const) await shot(page, 'text-with-bar', theme);
  await page.keyboard.press('Enter');
  await expect(box).toBeFocused();
  await page.keyboard.press('Escape');

  // the bar: size typed (8 and 500, never past them), − and +, bold, font
  await text.click();
  const size = bar.getByRole('spinbutton', { name: 'Size' });
  await size.fill('500');
  await size.press('Enter');
  await expect.poll(async () => (await inks(page, place.id))[0][1].size).toBe(500);
  await expect(bar.getByRole('button', { name: 'Larger' })).toBeDisabled();
  await size.fill('3');
  await size.press('Enter');
  await expect.poll(async () => (await inks(page, place.id))[0][1].size).toBe(8);
  await bar.getByRole('button', { name: 'Larger' }).click();
  await expect.poll(async () => (await inks(page, place.id))[0][1].size).toBe(9);
  await bar.getByRole('button', { name: 'Bold' }).click();
  await bar.getByRole('button', { name: 'Italic' }).click();
  await bar.getByRole('button', { name: 'Underline' }).click();
  await bar.getByRole('button', { name: 'Align center' }).click();
  await bar.getByRole('combobox', { name: 'Font' }).selectOption('poppins');
  await expect
    .poll(async () => (await inks(page, place.id))[0][1])
    .toMatchObject({ bold: true, italic: true, underline: true, align: 'center', font: 'poppins' });
  await expect(text).toHaveCSS('font-style', 'italic');
  await expect(text).toHaveCSS('text-align', 'center');
  // the colour: taken when the picker closes, one change
  await bar.getByLabel('Colour').evaluate((input: HTMLInputElement) => {
    input.value = '#32d74b';
    input.dispatchEvent(new Event('input', { bubbles: true }));
    input.dispatchEvent(new Event('change', { bubbles: true }));
  });
  await expect.poll(async () => (await inks(page, place.id))[0][1].color).toBe('#32d74b');
  // a size box cleared and left: the size it had
  await size.fill('');
  await page.mouse.click(5, 300);
  await expect(size).toBeHidden(); // the click elsewhere let go of the text
  expect((await inks(page, place.id))[0][1].size).toBe(9);
  await text.click();
  // the width handle: dragged, the text wraps at that width
  const handle = page.getByRole('slider', { name: 'Width of the text' });
  const hb = (await handle.boundingBox())!;
  await page.mouse.move(hb.x + hb.width / 2, hb.y + hb.height / 2);
  await page.mouse.down();
  await page.mouse.move(hb.x + 80, hb.y + hb.height / 2, { steps: 5 });
  await page.mouse.up();
  await expect.poll(async () => (await inks(page, place.id))[0][1].w ?? 0).toBeGreaterThan(40);
  await bar.getByRole('button', { name: 'Delete text' }).click();
  await expect.poll(async () => (await inks(page, place.id)).length).toBe(0);
  await expect(page.getByRole('dialog')).toHaveCount(0); // a text goes without a question
  expect(problems).toEqual([]);
});

test('the brush: a stroke over a frame, the frame still clickable; the eraser; Space held in the middle pans', async ({
  browser,
}) => {
  const page = await owner(browser);
  const place = await frames(page, 'Ink brush', ['A', 'B']);
  await open(page, place.ref, place.ids.A);
  const a = (await frame(page, place.ids.A).boundingBox())!;
  await page.keyboard.press('b');
  await page.getByRole('toolbar', { name: 'Brush' }).getByRole('button', { name: 'Blue' }).click();
  await page.getByRole('toolbar', { name: 'Brush' }).getByRole('button', { name: 'Thick' }).click();
  // across the frame, through its middle
  await stroke(page, { x: a.x - 40, y: a.y + a.height / 2 }, { x: a.x + a.width + 40, y: a.y + a.height / 2 });
  await expect.poll(async () => (await inks(page, place.id)).length).toBe(1);
  const [[, drawn]] = await inks(page, place.id);
  expect(drawn).toMatchObject({ type: 'stroke', color: '#0a84ff', width: 24 });
  expect(drawn.points!.length).toBeLessThanOrEqual(8); // simplified: a straight hand is a few points, not 13
  await expect(stage(page)).toHaveAttribute('data-tool', 'brush'); // the brush stays on
  for (const theme of ['light', 'dark'] as const) await shot(page, 'drawing', theme);

  // a straight line with Shift
  await stroke(page, { x: a.x, y: a.y + a.height + 60 }, { x: a.x + 200, y: a.y + a.height + 120 }, true);
  await expect.poll(async () => (await inks(page, place.id)).length).toBe(2);
  const straight = (await inks(page, place.id)).find(([, m]) => m.points!.length === 4);
  expect(straight).toBeTruthy();

  // Space held in the middle of the brush: it pans, nothing is drawn, the brush comes back
  const before = (await inks(page, place.id)).length;
  await page.keyboard.down(' ');
  await expect(stage(page)).toHaveAttribute('data-tool', 'pan');
  await stroke(page, { x: a.x + 20, y: a.y - 80 }, { x: a.x + 180, y: a.y - 40 });
  await page.keyboard.up(' ');
  await expect(stage(page)).toHaveAttribute('data-tool', 'brush');
  await page.waitForTimeout(800);
  expect((await inks(page, place.id)).length).toBe(before);

  // with Move, a click on the frame away from the line selects the frame; on the line, the stroke
  await page.keyboard.press('v');
  await page.keyboard.press('1');
  await page.waitForTimeout(800);
  const fa = (await frame(page, place.ids.A).boundingBox())!;
  await page.mouse.click(fa.x + fa.width / 2, fa.y + 6);
  await expect(page.getByRole('button', { name: 'Info', exact: true })).toBeVisible();
  // the first stroke (drawn across the frame): the lower z
  const blue = (await inks(page, place.id)).sort(([, a], [, b]) => (a.z ?? 0) - (b.z ?? 0))[0][0];
  const line = (await page.locator(`path[data-ink="${blue}"]`).boundingBox())!;
  await page.mouse.click(line.x + line.width / 2, line.y + line.height / 2); // on the line, over the frame
  await expect(page.getByRole('button', { name: 'Info', exact: true })).toBeHidden(); // the frame no longer selected
  await page.keyboard.press('Delete'); // the stroke selected: it goes, with no question
  await expect.poll(async () => (await inks(page, place.id)).map(([id]) => id)).not.toContain(blue);
  await expect(page.getByRole('dialog')).toHaveCount(0);

  // the eraser takes away the whole stroke it goes over, even in one fast swipe (two samples, far apart)
  await page.keyboard.press('b');
  await page.getByRole('toolbar', { name: 'Brush' }).getByRole('button', { name: 'Eraser' }).click();
  const left = (await inks(page, place.id))[0][0];
  const across = (await page.locator(`path[data-ink="${left}"]`).boundingBox())!;
  const mx = across.x + across.width / 2;
  await page.mouse.move(mx, across.y - 60);
  await page.mouse.down();
  await page.mouse.move(mx, across.y + across.height + 60);
  await page.mouse.up();
  await expect.poll(async () => (await inks(page, place.id)).length).toBe(0);
});

test("undo and redo: a drag, a text and a stroke, also after someone else's change; never a library item", async ({
  browser,
}) => {
  const page = await owner(browser);
  const place = await frames(page, 'Ink undo', ['A', 'B']);
  await open(page, place.ref, place.ids.A);
  // a frame moved freely
  const a = frame(page, place.ids.A);
  const box = (await a.boundingBox())!;
  const to = await empty(page, place.ids.A, 3.2); // beyond the shots: free
  await page.mouse.move(box.x + box.width / 2, box.y + 20);
  await page.mouse.down();
  for (let i = 1; i <= 10; i++)
    await page.mouse.move(box.x + box.width / 2 + ((to.x - box.x - box.width / 2) * i) / 10, box.y + 20);
  await page.mouse.up();
  await expect.poll(async () => Object.keys((await marks(page, place.id)).data.free ?? {}).length).toBe(1);
  // a text
  await page.keyboard.press('t');
  await page.mouse.click(to.x - 300, to.y + 140);
  await page.keyboard.type('note');
  await page.keyboard.press('Escape');
  // a stroke
  await page.keyboard.press('b');
  await stroke(page, { x: to.x - 400, y: to.y + 220 }, { x: to.x - 200, y: to.y + 240 });
  await expect.poll(async () => (await inks(page, place.id)).length).toBe(2);
  await page.keyboard.press('v');

  // someone else adds a text meanwhile
  const kept = await marks(page, place.id);
  const theirs = {
    type: 'text',
    x: 0,
    y: -400,
    w: 0,
    text: 'theirs',
    size: 40,
    font: 'archivo',
    color: '#ffffff',
    z: 50,
    at: 1,
  };
  const put = await page.request.put('/api/boards/canvas-marks', {
    data: { project: place.id, data: { ...kept.data, items: { ...kept.data.items, theirs } }, rev: kept.rev },
  });
  expect(put.ok()).toBe(true);
  await expect(page.locator('[data-ink="theirs"]')).toBeVisible({ timeout: 15_000 });

  await page.keyboard.press('Control+z'); // the stroke
  await expect.poll(async () => (await inks(page, place.id)).map(([, m]) => m.type).sort()).toEqual(['text', 'text']);
  await page.keyboard.press('Control+z'); // the text
  await expect.poll(async () => (await inks(page, place.id)).map(([id]) => id)).toEqual(['theirs']);
  await page.keyboard.press('Control+z'); // the drag
  await expect.poll(async () => Object.keys((await marks(page, place.id)).data.free ?? {}).length).toBe(0);
  await page.keyboard.press('Control+Shift+z');
  await expect.poll(async () => Object.keys((await marks(page, place.id)).data.free ?? {}).length).toBe(1);
  await page.keyboard.press('Control+y');
  await expect.poll(async () => (await inks(page, place.id)).length).toBe(2);
  expect((await inks(page, place.id)).some(([id]) => id === 'theirs')).toBe(true); // theirs never undone
  const library = (await (await page.request.get(`/api/library?project=${place.id}`)).json()) as { items: unknown[] };
  expect(library.items.length).toBe(2);
});

test('copy (Ctrl+D) and delete: texts and drawings go at once; with frames it asks, saying how many library items', async ({
  browser,
}) => {
  const page = await owner(browser);
  const place = await frames(page, 'Ink delete', ['A']);
  await open(page, place.ref, place.ids.A);
  await page.keyboard.press('t');
  const at = await empty(page, place.ids.A);
  await page.mouse.click(at.x, at.y);
  await page.keyboard.type('copy me');
  await page.keyboard.press('Escape');
  await expect.poll(async () => (await inks(page, place.id)).length).toBe(1);
  const [[id]] = await inks(page, place.id);
  await page.locator(`[data-ink="${id}"]`).click();
  await page.evaluate(() =>
    window.addEventListener('keydown', (e) => {
      if (e.ctrlKey && e.key === 'd') (window as unknown as { bookmark?: boolean }).bookmark = !e.defaultPrevented;
    }),
  );
  await page.keyboard.press('Control+d'); // not the browser's bookmark
  await expect.poll(async () => (await inks(page, place.id)).length).toBe(2);
  expect(await page.evaluate(() => (window as unknown as { bookmark?: boolean }).bookmark)).toBe(false);
  await page.keyboard.press('Delete'); // the copy, selected: no question
  await expect.poll(async () => (await inks(page, place.id)).length).toBe(1);
  await expect(page.getByRole('dialog')).toHaveCount(0);

  // a text and a frame: it asks, naming the library item
  await page.locator(`[data-ink="${id}"]`).click();
  await frame(page, place.ids.A).click({ modifiers: ['Shift'] });
  await page.keyboard.press('Delete');
  const dialog = page.getByRole('dialog');
  await expect(dialog).toContainText('This library item is deleted from the library');
  await expect(dialog).toContainText('text or drawing selected go too');
  await dialog.getByRole('button', { name: 'Cancel' }).click();
  expect((await inks(page, place.id)).length).toBe(1);
});

test('a viewer sees texts and drawings, has no Brush or Text, B and T do nothing, and the server refuses', async ({
  browser,
}) => {
  const ownerPage = await owner(browser);
  const place = await frames(ownerPage, 'Ink viewer', ['A']);
  const items = {
    t1: {
      type: 'text',
      x: 0,
      y: -200,
      w: 0,
      text: 'for the viewer',
      size: 40,
      font: 'archivo',
      color: '#ffffff',
      z: 1,
      at: 1,
    },
    s1: { type: 'stroke', points: [0, -100, 200, -100], color: '#ff453a', width: 10, z: 2, at: 1 },
  };
  expect(
    (
      await ownerPage.request.put('/api/boards/canvas-marks', { data: { project: place.id, data: { items }, rev: 0 } })
    ).ok(),
  ).toBe(true);
  const viewer = await person(browser, 'Ink viewer');
  // added from outside before Task 33 (part 4): a guest keeps the place; a project's Add now takes only its organization's people
  addGuest(place.id, viewer.email, 'viewer');
  const page = viewer.page;
  const problems = watch(page);
  await open(page, place.ref, place.ids.A);
  await expect(page.locator('[data-ink="t1"]')).toHaveText('for the viewer');
  await expect(page.locator('[data-ink="s1"]')).toHaveCount(1);
  await expect(tool(page, 'Brush')).toHaveCount(0);
  await expect(tool(page, 'Text')).toHaveCount(0);
  await expect(tool(page, 'Earlier versions')).toHaveCount(0); // Task 40B: not a viewer's
  await page.keyboard.press('b');
  await page.keyboard.press('t');
  await expect(stage(page)).toHaveAttribute('data-tool', 'move');
  await page.locator('[data-ink="t1"]').click();
  await expect(page.getByRole('toolbar', { name: 'Text', exact: true })).toHaveCount(0);
  await page.keyboard.press('Delete');
  await page.keyboard.press('Control+z');
  await page.waitForTimeout(1000);
  expect((await marks(page, place.id)).rev).toBe(1);
  const refused = await page.request.put('/api/boards/canvas-marks', {
    data: { project: place.id, data: { items: {} }, rev: 1 },
  });
  expect(refused.status()).toBe(403);
  expect(problems).toEqual([]);
});

for (const [frames, p90] of [
  [1, 25],
  [300, 35],
] as const)
  test(`a thousand strokes and ${frames} frame(s) pan smoothly (90th percentile frame under ${p90} ms)`, async ({
    browser,
  }) => {
    test.setTimeout(240_000);
    const page = await owner(browser);
    const place = await project(page, `Ink many ${Date.now()}`);
    const up = await page.request.post('/api/library/upload', {
      multipart: { file: { name: 'F.png', mimeType: 'image/png', buffer: PNG }, project_id: String(place.id) },
    });
    expect(up.ok(), await up.text()).toBe(true);
    if (frames > 1) cloneItem(((await up.json()) as { id: number }).id, frames - 1); // without hundreds of uploads
    const items: Record<string, unknown> = {};
    for (let i = 0; i < 1000; i++) {
      const x = (i % 40) * 60 - 1200;
      const y = Math.floor(i / 40) * 80 - 2400;
      const points = Array.from({ length: 12 }, (_, j) => [x + j * 5, y + Math.sin(j + i) * 20]).flat();
      items['s' + i] = { type: 'stroke', points, color: '#ff9f0a', width: 4, z: i + 1, at: 1 };
    }
    const put = await page.request.put('/api/boards/canvas-marks', {
      data: { project: place.id, data: { items }, rev: 0 },
    });
    expect(put.ok(), await put.text()).toBe(true);
    await page.goto(`/canvas/${place.ref}`);
    await expect(page.locator('[data-ink="s999"]')).toHaveCount(1, { timeout: 30_000 });
    await expect(page.locator('[data-frame]').first()).toBeVisible({ timeout: 30_000 });
    const box = (await page.locator('[data-tool]').boundingBox())!;
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    const gaps = await page.evaluate(async () => {
      const times: number[] = [];
      let last = performance.now();
      let on = true;
      const tick = () => {
        const now = performance.now();
        times.push(now - last);
        last = now;
        if (on) requestAnimationFrame(tick);
      };
      requestAnimationFrame(tick);
      const stage = document.querySelector('[data-tool]')!;
      for (let i = 0; i < 90; i++) {
        stage.dispatchEvent(new WheelEvent('wheel', { deltaY: 40, deltaX: 25, bubbles: true, cancelable: true }));
        await new Promise((done) => requestAnimationFrame(done));
      }
      on = false;
      return times.slice(2).sort((a, b) => a - b);
    });
    const median = gaps[Math.floor(gaps.length / 2)];
    console.log(
      `pan frames: median ${median.toFixed(1)} ms, 90th ${gaps[Math.floor(gaps.length * 0.9)].toFixed(1)} ms`,
    );
    expect(median).toBeLessThan(50);
    // 300 frames alone (no strokes) measured 22.5 ms at the 90th percentile on this PC: the frames' own share
    expect(gaps[Math.floor(gaps.length * 0.9)]).toBeLessThan(p90);
  });
