// How the canvas's board behaves (written against the build before the canvas became React components, and kept for
// the rewrite): the shots as rows, a stack of takes, selecting, the viewer, the camera keys, naming a shot, the
// NeuralCore boards, the tools on the left, and a frame for work in progress.

import { expect, test, type Page } from '@playwright/test';
import { canvasBoard, clickEmptyCanvas, seedCanvas, type Seeded } from './seed';
import { signIn } from './signin';
import { watch } from './watch';

let seeded: Seeded;

async function openCanvas(page: Page) {
  await page.goto(`/canvas/${seeded.ref}`);
  await expect(page.locator('[data-picture]')).toHaveCount(4, { timeout: 15_000 });
}

const frame = (page: Page, name: string) => page.getByTitle(name, { exact: true });

test.beforeAll(async ({ browser }) => {
  const page = await browser.newPage();
  await signIn(page);
  seeded = await seedCanvas(page, 'Board test');
  await page.close();
});

test.beforeEach(async ({ page }) => {
  await signIn(page);
});

test('the shots are rows named down the left, a numbered shot first, its takes side by side', async ({ page }) => {
  const problems = watch(page);
  await openCanvas(page);
  await expect(page.getByRole('button', { name: 'Shot 1', exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Shot 2', exact: true })).toBeVisible();
  await expect(frame(page, 'Second')).toBeVisible();
  // Task 57: a shot's takes are side by side in its row (no longer one stack), the approved one first, then the
  // others newest first, each named "Take N of M" (the oldest is take 1)
  await expect(frame(page, 'Take B')).toBeVisible();
  await expect(frame(page, 'Take A')).toBeVisible();
  await expect(page.getByText('Take 2 of 2', { exact: true })).toBeVisible();
  await expect(page.getByText('Take 1 of 2', { exact: true })).toBeVisible();
  const newest = (await frame(page, 'Take B').boundingBox())!;
  const older = (await frame(page, 'Take A').boundingBox())!;
  expect(newest.x).toBeLessThan(older.x);
  expect(Math.abs(newest.y - older.y)).toBeLessThan(2); // one row
  await expect(page.getByRole('group', { name: 'Takes of this shot' })).toHaveCount(0); // no stack to step through

  // The approved take comes first: Take A approved goes left of the newer Take B; back to draft, B is first again
  // (put back whatever happens, for the tests after this one)
  const setState = (state: string) =>
    page.request.put(`/api/library/${seeded.items['Take A']}/state`, { data: { state } });
  const aFirst = async () =>
    (await frame(page, 'Take A').boundingBox())!.x < (await frame(page, 'Take B').boundingBox())!.x;
  try {
    const approved = await setState('approved');
    expect(approved.ok(), await approved.text()).toBe(true);
    await expect.poll(aFirst, { timeout: 15_000 }).toBe(true);
  } finally {
    const back = await setState('draft');
    expect(back.ok(), await back.text()).toBe(true);
  }
  await expect.poll(aFirst, { timeout: 15_000 }).toBe(false);

  // The saved layout keeps its shape: rows of keys and a count (no picks: a shot's takes are no longer one stack).
  const board = await canvasBoard(page, seeded.id);
  expect(board.rows!.map((r) => [r.shot ?? null, r.keys.length])).toEqual([
    [1, 2],
    [null, 1],
  ]);
  expect(typeof board.count).toBe('number');
  expect(problems).toEqual([]);
});

test('a NeuralCore entry made from a picture sits on its board, not in a shot', async ({ page }) => {
  await openCanvas(page);
  await expect(page.getByText(/^Characters\s*1$/)).toBeVisible(); // the board's name and how many it holds
  await expect(page.getByTitle('Meera', { exact: true })).toBeVisible(); // the entry's name over its frame
  await expect(frame(page, 'First')).toBeVisible();
  const board = await canvasBoard(page, seeded.id);
  expect(board.rows!.flatMap((r) => r.keys)).not.toContain(seeded.items.First);
});

test('a click selects, the bar over the selection acts on it, Escape lets go', async ({ page }) => {
  await openCanvas(page);
  await frame(page, 'Second').click();
  await expect(page.getByRole('button', { name: 'Info', exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Download', exact: true })).toBeVisible();
  // Task 57: Add to NeuralCore is in the selection bar's More menu
  await page.getByRole('button', { name: 'More', exact: true }).click();
  await expect(page.getByRole('menuitem', { name: 'Add to NeuralCore' })).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('menuitem', { name: 'Add to NeuralCore' })).toBeHidden();
  await frame(page, 'Take B').click({ modifiers: ['Shift'] });
  await expect(page.getByText('2 selected', { exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Download 2' })).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.getByText('2 selected', { exact: true })).toBeHidden();
  await expect(page.getByRole('button', { name: 'Download 2' })).toBeHidden();
});

test('Enter or a double click opens the viewer, with the takes of a stack under it', async ({ page }) => {
  await openCanvas(page);
  await frame(page, 'Second').click();
  await page.keyboard.press('Enter');
  const viewer = page.getByRole('dialog');
  await expect(viewer).toBeVisible();
  await expect(viewer).toContainText('Second');
  await page.keyboard.press('Escape');
  await expect(viewer).toBeHidden();
  await frame(page, 'Take B').dblclick();
  await expect(page.getByRole('dialog')).toBeVisible();
  await expect(page.getByRole('dialog')).toContainText('Take 2 · In use');
  await page.keyboard.press('Escape');
});

test('0 zooms to 100%, 1 fits everything (Shift+0 and Shift+1 too), and the zoom shows on the bar', async ({
  page,
}) => {
  await openCanvas(page);
  const zoom = page.getByTitle('Zoom to 100% (Shift + 0)');
  const fitted = await zoom.textContent();
  // the agent's message box has the cursor as the canvas opens: a click on the canvas first, as a person does
  await clickEmptyCanvas(page);
  await page.keyboard.press('0');
  await expect(zoom).toHaveText('100%');
  await page.keyboard.press('1');
  await expect(zoom).toHaveText(fitted!);
  // the same with Shift (the shortcut sheet's keys)
  await page.keyboard.press('Shift+0');
  await expect(zoom).toHaveText('100%');
  await page.keyboard.press('Shift+1');
  await expect(zoom).toHaveText(fitted!);
  await page.getByRole('button', { name: 'Fit', exact: true }).click();
  await expect(zoom).toHaveText(fitted!);
});

test('a shot is named by clicking its name; the name is kept with the layout', async ({ page }) => {
  await openCanvas(page);
  await page.getByRole('button', { name: 'Shot 2', exact: true }).click();
  const box = page.getByRole('textbox', { name: 'Name of the shot' });
  await expect(box).toHaveValue('Shot 2');
  await box.fill('Opening');
  await box.press('Enter');
  await expect(page.getByRole('button', { name: 'Opening', exact: true })).toBeVisible();
  await expect.poll(async () => (await canvasBoard(page, seeded.id)).rows!.map((r) => r.name)).toContain('Opening');
  // Escape leaves it as it was
  await page.getByRole('button', { name: 'Opening', exact: true }).click();
  await page.getByRole('textbox', { name: 'Name of the shot' }).fill('Something else');
  await page.getByRole('textbox', { name: 'Name of the shot' }).press('Escape');
  await expect(page.getByRole('button', { name: 'Opening', exact: true })).toBeVisible();
  // and an empty name, or the usual one, gives the usual name back
  await page.getByRole('button', { name: 'Opening', exact: true }).click();
  await page.getByRole('textbox', { name: 'Name of the shot' }).fill('Shot 2');
  await page.getByRole('textbox', { name: 'Name of the shot' }).press('Enter');
  await expect.poll(async () => (await canvasBoard(page, seeded.id)).rows!.map((r) => r.name)).not.toContain('Opening');
});

test('the library drawer lists the work, by kind and by name, and closes', async ({ page }) => {
  await openCanvas(page);
  await page.getByRole('button', { name: 'Library' }).click();
  const drawer = page.getByRole('dialog', { name: 'Library' });
  await expect(drawer).toBeVisible();
  await expect(drawer.getByText('Second', { exact: true }).first()).toBeVisible();
  await expect(drawer.getByText('On this canvas').first()).toBeVisible();
  await drawer.getByRole('textbox', { name: 'Search the library' }).fill('take'); // a text box since Task 26
  await expect(drawer.getByText('Second', { exact: true })).toBeHidden();
  await expect(drawer.getByText('Take A', { exact: true }).first()).toBeVisible();
  await drawer.getByRole('button', { name: 'Videos' }).click();
  await expect(drawer.getByText('Nothing matches.')).toBeVisible();
  await drawer.getByRole('button', { name: 'Close the library' }).click();
  await expect(drawer).toBeHidden();
});

test('a file uploaded from the tools lands on the canvas, selected', async ({ page }) => {
  await openCanvas(page);
  const chooser = page.waitForEvent('filechooser');
  await page.getByRole('button', { name: 'Upload an image, video or sound' }).click();
  const png = Buffer.from(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==',
    'base64',
  );
  await (await chooser).setFiles({ name: 'Upload test.png', mimeType: 'image/png', buffer: png });
  await expect(page.getByRole('status')).toContainText('Uploaded. It is on the canvas.');
  await expect(page.locator('[data-picture]')).toHaveCount(5);
  await expect(page.getByRole('button', { name: 'Info', exact: true })).toBeVisible(); // it is selected
  const library = (await (await page.request.get(`/api/library?project=${seeded.id}`)).json()) as {
    items: { id: number; name: string }[];
  };
  await page.request.delete(`/api/library/${library.items.find((i) => i.name.startsWith('Upload test'))!.id}`);
});

test('a frame dragged into the gap between two shots starts a new shot there', async ({ page }) => {
  await openCanvas(page);
  await page.keyboard.press('0');
  const second = (await frame(page, 'Second').boundingBox())!;
  const top = (await frame(page, 'Take B').boundingBox())!;
  await page.mouse.move(second.x + second.width / 2, second.y + 10);
  await page.mouse.down();
  const gapY = (top.y + top.height + second.y) / 2 + 6;
  for (let i = 1; i <= 10; i++)
    await page.mouse.move(second.x + second.width / 2, second.y + 10 + ((gapY - second.y - 10) * i) / 10);
  await expect(page.getByText('New shot here')).toBeVisible();
  for (let i = 1; i <= 4; i++) await page.mouse.move(second.x + second.width / 2, gapY - i * 6);
  await page.mouse.up();
  await expect(page.getByText('New shot here')).toBeHidden();
  // a numbered shot stays first, so the new shot keeps its place after it
  await expect
    .poll(async () => ((await canvasBoard(page, seeded.id)).rows ?? []).filter((r) => r.keys.length).length)
    .toBe(2);
});
