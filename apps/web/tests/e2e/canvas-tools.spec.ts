// The canvas's two tools (CanvasPage, Board, tools.ts): Move (the arrow, V) and Pan (the hand, H), and Space held to
// pan for a moment. The canvas is made of uploaded pictures (no provider is asked): four frames, each a shot of its own.
// A viewer's tools are in shared-canvas.spec.ts.

import { expect, test, type Page } from '@playwright/test';
import { project } from './seed';
import { signIn } from './signin';
import { watch } from './watch';

const PNG = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==',
  'base64',
);
type Rows = { keys: (string | number)[] }[];
type Place = { id: number; ref: string; ids: Record<string, number> };

let place: Place;

const board = async (page: Page) =>
  (await (await page.request.get(`/api/boards/canvas?project=${place.id}`)).json()) as {
    data: { rows?: Rows };
    rev: number;
  };
const frame = (page: Page, letter: string) => page.locator(`[title="${letter}"], [title="${letter}.png"]`).first();
const move = (page: Page) => page.getByRole('button', { name: 'Move', exact: true });
const hand = (page: Page) => page.getByRole('button', { name: 'Pan', exact: true });
const stage = (page: Page) => page.locator('[data-tool]');

async function expectTool(page: Page, tool: 'move' | 'pan') {
  await expect(move(page)).toHaveAttribute('aria-pressed', String(tool === 'move'));
  await expect(hand(page)).toHaveAttribute('aria-pressed', String(tool === 'pan'));
  await expect(stage(page)).toHaveAttribute('data-tool', tool);
}

/** The canvas open, its layout saved once (so a change shows as a new rev), nothing focused. */
async function openCanvas(page: Page) {
  await page.goto(`/canvas/${place.ref}`);
  await expect(frame(page, 'A')).toBeVisible({ timeout: 20_000 });
  await expect.poll(async () => (await board(page)).rev, { timeout: 20_000 }).toBeGreaterThan(0);
  await expectTool(page, 'move'); // the canvas always opens on the arrow
  // The panel closed (its agent puts the focus in its message box when it is ready, and the keys are then the box's),
  // and nothing focused, as after a click on the board.
  const panel = page.getByRole('complementary', { name: 'Make something' });
  if (await panel.isVisible()) {
    await page.keyboard.press('Control+j');
    await expect(panel).toBeHidden();
  }
  await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
}

/** A drag with the left button from the middle of a box, by (dx, dy), in small steps. */
async function drag(page: Page, box: { x: number; y: number; width: number; height: number }, dx: number, dy: number) {
  const x = box.x + box.width / 2;
  const y = box.y + box.height / 2;
  await page.mouse.move(x, y);
  await page.mouse.down();
  for (let i = 1; i <= 10; i++) await page.mouse.move(x + (dx * i) / 10, y + (dy * i) / 10);
  await page.mouse.up();
}

test.beforeAll(async ({ browser }) => {
  const page = await browser.newPage();
  await signIn(page);
  const made = await project(page, `Canvas tools ${Date.now()}`);
  const ids: Record<string, number> = {};
  for (const letter of ['A', 'B', 'C', 'D']) {
    const up = await page.request.post('/api/library/upload', {
      multipart: { file: { name: `${letter}.png`, mimeType: 'image/png', buffer: PNG }, project_id: String(made.id) },
    });
    expect(up.ok(), await up.text()).toBe(true);
    ids[letter] = ((await up.json()) as { id: number }).id;
  }
  place = { ...made, ids };
  await page.close();
});

test.beforeEach(async ({ page }) => {
  await signIn(page);
});

test('Move and Pan are at the top of the tools; V and H switch, Space held pans and letting go returns', async ({
  page,
}) => {
  const problems = watch(page);
  await openCanvas(page);
  const tools = page.getByRole('toolbar', { name: 'Canvas tools' }).getByRole('button');
  await expect(tools.nth(0)).toHaveAccessibleName('Move');
  await expect(tools.nth(1)).toHaveAccessibleName('Pan');
  await expect(tools.nth(2)).toHaveAccessibleName('Brush'); // Task 12: Brush and Text come next
  await expect(tools.nth(3)).toHaveAccessibleName('Text');
  await expect(tools.nth(4)).toHaveAccessibleName('Upload an image, video or sound');
  await expect(move(page)).toHaveAttribute('data-tip', 'Move (V)');
  await expect(hand(page)).toHaveAttribute('data-tip', 'Pan (H)');

  await page.keyboard.press('h');
  await expectTool(page, 'pan');
  await page.keyboard.press('v');
  await expectTool(page, 'move');

  // Space held: the hand, until it is let go; then the arrow again
  await page.keyboard.down(' ');
  await expectTool(page, 'pan');
  await page.keyboard.up(' ');
  await expectTool(page, 'move');

  // with H on, letting go of Space returns to Pan
  await page.keyboard.press('h');
  await page.keyboard.down(' ');
  await expectTool(page, 'pan');
  await page.keyboard.up(' ');
  await expectTool(page, 'pan');

  // the buttons switch too, and a click with the mouse does not focus them (Space would press them again)
  await move(page).click();
  await expectTool(page, 'move');
  await expect(move(page)).not.toBeFocused();
  expect(await page.evaluate(() => document.activeElement === document.body)).toBe(true);
  await page.getByRole('button', { name: 'Zoom out' }).click();
  await expect(page.getByRole('button', { name: 'Zoom out' })).not.toBeFocused();
  await page.keyboard.down(' ');
  await expectTool(page, 'pan');
  await page.keyboard.up(' ');
  await expectTool(page, 'move');
  // the page did not scroll for Space
  expect(await page.evaluate(() => [window.scrollY, document.scrollingElement?.scrollTop ?? 0])).toEqual([0, 0]);
  expect(problems).toEqual([]);
});

test('in Pan a drag over a frame moves the board, not the frame, and the selection stays; in Move it moves the frame', async ({
  page,
}) => {
  await openCanvas(page);
  await frame(page, 'A').click(); // selected, with the arrow
  await expect(page.getByRole('button', { name: 'Info', exact: true })).toBeVisible();
  const before = await board(page);

  await page.keyboard.press('h');
  await expectTool(page, 'pan');
  const from = (await frame(page, 'B').boundingBox())!;
  const aFrom = (await frame(page, 'A').boundingBox())!;
  await drag(page, from, 120, 90);
  await page.waitForTimeout(800); // the throw settles, and a save would have gone (400 ms)
  const to = (await frame(page, 'B').boundingBox())!;
  expect(Math.abs(to.x - from.x) + Math.abs(to.y - from.y)).toBeGreaterThan(60); // the board moved under the pointer
  const aTo = (await frame(page, 'A').boundingBox())!;
  // the whole board moved: A by as much as B (B was not dragged out of its place)
  expect(Math.abs(aTo.x - aFrom.x - (to.x - from.x))).toBeLessThan(2);
  expect(Math.abs(aTo.y - aFrom.y - (to.y - from.y))).toBeLessThan(2);
  await expect(page.getByRole('button', { name: 'Info', exact: true })).toBeVisible(); // A still selected, B not
  await expect(page.getByText('2 selected', { exact: true })).toBeHidden();
  const after = await board(page);
  expect(after.rev).toBe(before.rev);
  expect(after.data.rows).toEqual(before.data.rows);
  // nothing opened
  await expect(page.getByRole('dialog')).toHaveCount(0);

  // a click without moving in Pan leaves the selection too
  await page.mouse.click(to.x + to.width / 2, to.y + to.height / 2);
  await expect(page.getByRole('button', { name: 'Info', exact: true })).toBeVisible();

  // the same drag with the arrow moves the frame into another shot, and the layout is saved
  await page.keyboard.press('v');
  await expectTool(page, 'move');
  const rows = before.data.rows!.filter((r) => r.keys.length);
  const nameOf = (key: string | number) => Object.entries(place.ids).find(([, id]) => id === key)?.[0] ?? '';
  const top = nameOf(rows[0].keys[0]);
  const third = nameOf(rows[2].keys[0]);
  const start = (await frame(page, top).boundingBox())!;
  const target = (await frame(page, third).boundingBox())!;
  await drag(page, start, target.x - start.x + 10, target.y - start.y + 10);
  await expect.poll(async () => (await board(page)).rev, { timeout: 10_000 }).toBeGreaterThan(before.rev);
  const moved = (await board(page)).data.rows ?? [];
  expect(moved.some((r) => r.keys.includes(place.ids[top]) && r.keys.includes(place.ids[third]))).toBe(true);
});

test('letting go of Space in the middle of a pan ends the drag first; Space during a frame drag does nothing', async ({
  page,
}) => {
  await openCanvas(page);
  const before = await board(page);
  const box = (await frame(page, 'C').boundingBox())!;
  const x = box.x + box.width / 2;
  const y = box.y + box.height / 2;

  await page.keyboard.down(' ');
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x + 40, y + 30);
  await page.keyboard.up(' ');
  await expectTool(page, 'pan'); // the drag is still the hand's
  await page.mouse.move(x + 80, y + 60);
  await page.mouse.up();
  await expectTool(page, 'move');
  await page.waitForTimeout(800); // the throw settles, and a save would have gone (400 ms)
  const panned = (await frame(page, 'C').boundingBox())!;
  expect(Math.abs(panned.x - box.x) + Math.abs(panned.y - box.y)).toBeGreaterThan(60); // the board moved
  const after = await board(page);
  expect(after.rev).toBe(before.rev); // and nothing on it
  expect(after.data.rows).toEqual(before.data.rows);
  await page.keyboard.press('1'); // everything in view again (the throw may have carried C off the screen)
  await page.waitForTimeout(800);

  // a frame being dragged into another shot: Space changes nothing, and the frame is dropped there as usual
  const rows = (after.data.rows ?? []).filter((r) => r.keys.length);
  const nameOf = (key: string | number) => Object.entries(place.ids).find(([, id]) => id === key)?.[0] ?? '';
  const other = nameOf(rows.find((r) => !r.keys.includes(place.ids.C))!.keys[0]);
  const target = (await frame(page, other).boundingBox())!;
  const fitted = (await frame(page, 'C').boundingBox())!;
  const sx = fitted.x + fitted.width / 2;
  const sy = fitted.y + fitted.height / 2;
  const dx = target.x - fitted.x + 10;
  const dy = target.y - fitted.y + 10;
  await page.mouse.move(sx, sy);
  await page.mouse.down();
  for (let i = 1; i <= 5; i++) await page.mouse.move(sx + (dx * i) / 10, sy + (dy * i) / 10);
  await page.keyboard.down(' ');
  await expectTool(page, 'move');
  for (let i = 6; i <= 10; i++) await page.mouse.move(sx + (dx * i) / 10, sy + (dy * i) / 10);
  await page.keyboard.up(' ');
  await page.mouse.up();
  await expectTool(page, 'move');
  await expect.poll(async () => (await board(page)).rev, { timeout: 10_000 }).toBeGreaterThan(after.rev);
  const dropped = (await board(page)).data.rows ?? [];
  expect(dropped.some((r) => r.keys.includes(place.ids.C) && r.keys.includes(place.ids[other]))).toBe(true);
});

test('Space on a button clicked with the mouse does not press it again: it pans', async ({ page }) => {
  await openCanvas(page);
  const downloads: string[] = [];
  page.on('download', (d) => downloads.push(d.suggestedFilename()));
  await frame(page, 'A').click();
  const download = page.getByRole('button', { name: 'Download', exact: true });
  await download.click();
  await expect.poll(() => downloads.length).toBe(1);
  await expect(download).toBeFocused(); // a button of the selection's bar keeps the focus a click gave it
  await page.keyboard.down(' ');
  await expectTool(page, 'pan');
  await expect(download).not.toBeFocused();
  await page.keyboard.up(' ');
  await expectTool(page, 'move');
  await page.keyboard.press(' '); // and again, now nothing is focused
  await page.waitForTimeout(1000);
  expect(downloads.length).toBe(1);
});

test('typing v, h and spaces in the agent message box types them and changes no tool', async ({ page }) => {
  await openCanvas(page);
  await page.keyboard.press('h');
  await expectTool(page, 'pan');
  const box = page.getByRole('textbox', { name: 'Message' });
  if (!(await box.isVisible()))
    await page.getByRole('toolbar', { name: 'Panel' }).getByRole('button', { name: 'Agent' }).click();
  await expect(box).toBeVisible({ timeout: 15_000 });
  await box.click();
  await page.keyboard.press('Control+a'); // the box's own select-all (the canvas's is not used while typing)
  await page.keyboard.press('Backspace');
  await page.keyboard.type('v h b t ');
  await page.keyboard.down(' ');
  await page.keyboard.up(' ');
  await expect(box).toHaveText(/v h b t/);
  expect((await box.textContent()) ?? '').toMatch(/^v\sh\sb\st\s\s$/); // the spaces typed too (some may be no-break ones)
  await expectTool(page, 'pan');
  await page.keyboard.press('v'); // still in the box
  await expectTool(page, 'pan');
});

test('the window losing focus or the page hidden while Space is held brings the tool before it back', async ({
  page,
}) => {
  await openCanvas(page);
  await page.keyboard.down(' ');
  await expectTool(page, 'pan');
  await page.evaluate(() => window.dispatchEvent(new Event('blur'))); // Alt+Tab: no keyup comes
  await expectTool(page, 'move');
  await page.keyboard.up(' ');
  await expectTool(page, 'move');

  await page.keyboard.press('h');
  await page.keyboard.press('v');
  await page.keyboard.down(' ');
  await expectTool(page, 'pan');
  await page.evaluate(() => {
    Object.defineProperty(document, 'visibilityState', { value: 'hidden', configurable: true });
    document.dispatchEvent(new Event('visibilitychange'));
  });
  await expectTool(page, 'move');
  await page.keyboard.up(' ');
});

test('Ctrl+V is left to the browser; Space on a button reached from the keyboard presses it', async ({ page }) => {
  await openCanvas(page);
  await page.keyboard.press('h');
  await page.evaluate(() => {
    const w = window as unknown as { pasteKept?: boolean };
    window.addEventListener('keydown', (e) => {
      if (e.ctrlKey && e.key.toLowerCase() === 'v') w.pasteKept = !e.defaultPrevented;
    });
  });
  await page.keyboard.press('Control+v');
  await expectTool(page, 'pan'); // not the arrow
  expect(await page.evaluate(() => (window as unknown as { pasteKept?: boolean }).pasteKept)).toBe(true);
  await page.keyboard.press('Alt+v');
  await expectTool(page, 'pan');

  // a keyboard user who reached the Pan button with Tab: Space presses it (Pan stays on after the key is let go,
  // which a held Space would not do), and the focus stays
  await page.keyboard.press('v');
  await expectTool(page, 'move');
  await move(page).focus();
  await page.keyboard.press('Tab');
  await expect(hand(page)).toBeFocused();
  expect(await hand(page).evaluate((el) => el.matches(':focus-visible'))).toBe(true);
  await page.keyboard.press(' ');
  await expectTool(page, 'pan');
  await expect(hand(page)).toBeFocused();
});
