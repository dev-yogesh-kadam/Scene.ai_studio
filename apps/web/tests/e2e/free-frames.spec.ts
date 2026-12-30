// Frames moved freely on the canvas (Task 12 Part 2): dropped on the empty canvas a frame stays exactly there, after a
// reload, in a second window and for another member; one from Outputs too, its board and shot number unchanged; on a
// shot it joins the shot, with Alt held it doesn't; Put back; a new take beside its free shot; arrows move it; a viewer
// sees it and can't change it. The canvas is made of uploaded pictures (no provider is asked).

import { expect, test, type Browser, type Locator, type Page } from '@playwright/test';
import { addGuest, joinOrgOf, placeOnBoard, shotOf } from './db';
import { project } from './seed';
import { watch } from './watch';

const ADDRESS = { 'cf-connecting-ip': `203.0.113.${1 + Math.floor(Math.random() * 250)}` };
test.use({ extraHTTPHeaders: ADDRESS });

const PNG = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==',
  'base64',
);
type Rows = { id: number; keys: (string | number)[] }[];
type Free = { x: number; y: number; z: number; at: number };

async function person(browser: Browser, name: string) {
  const page = await (await browser.newContext({ extraHTTPHeaders: ADDRESS })).newPage();
  const account = {
    email: `free-${Date.now()}-${Math.random().toString(36).slice(2, 6)}@local.test`,
    name,
    password: 'Canvas-person-2026-pass',
  };
  const made = await page.request.post('/api/auth/register', { data: account });
  expect(made.ok(), await made.text()).toBe(true);
  joinOrgOf(ownerEmail, account.email); // a Member of the owner's organization (else a guest: a Viewer at most)
  return { page, ...account };
}

// The owner of each test's canvas: an account of this file's own, with its own organization, so that its uploads are
// counted for it alone (the upload limit is per person: 60 in 10 minutes), not with the other files' uploads as the
// shared e2e admin.
let ownerEmail = '';

async function owner(browser: Browser) {
  const context = await browser.newContext({ extraHTTPHeaders: ADDRESS });
  const page = await context.newPage();
  const account = {
    email: `free-owner-${Date.now()}-${Math.random().toString(36).slice(2, 6)}@local.test`,
    name: 'Free owner',
    password: 'Canvas-person-2026-pass',
  };
  const made = await page.request.post('/api/auth/register', { data: account });
  expect(made.ok(), await made.text()).toBe(true);
  const team = await page.request.post('/api/orgs', { data: { name: 'Free owner team' } });
  expect(team.ok(), await team.text()).toBe(true);
  ownerEmail = account.email;
  return page;
}

async function upload(page: Page, projectId: number, letter: string) {
  const up = await page.request.post('/api/library/upload', {
    multipart: { file: { name: `${letter}.png`, mimeType: 'image/png', buffer: PNG }, project_id: String(projectId) },
  });
  expect(up.ok(), await up.text()).toBe(true);
  return ((await up.json()) as { id: number }).id;
}

async function frames(page: Page, name: string, letters: string[]) {
  const place = await project(page, `${name} ${Date.now()}`);
  const ids: Record<string, number> = {};
  for (const letter of letters) ids[letter] = await upload(page, place.id, letter);
  return { ...place, ids };
}

const board = async (page: Page, id: number) =>
  (await (await page.request.get(`/api/boards/canvas?project=${id}`)).json()) as { data: { rows?: Rows }; rev: number };
const marks = async (page: Page, id: number) =>
  (await (await page.request.get(`/api/boards/canvas-marks?project=${id}`)).json()) as {
    data: { free?: Record<string, Free> };
    rev: number;
  };
const frame = (page: Page, id: number | string) => page.locator(`[data-frame="${id}"]`);
/** Where a frame is drawn, in canvas units (its left and top). */
const at = (el: Locator) =>
  el.evaluate((node) => [parseFloat((node as HTMLElement).style.left), parseFloat((node as HTMLElement).style.top)]);
const putBack = (page: Page) => page.getByRole('button', { name: 'Put back in its place' });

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

/** The canvas zoomed out a few steps: room around the work to drop a frame on. */
async function roomAround(page: Page) {
  for (let i = 0; i < 3; i++) await page.getByRole('button', { name: 'Zoom out' }).click();
  await page.waitForTimeout(400);
}

/** A drag with the left button from the middle of a frame to a point on the screen, in small steps; Alt held if asked. */
async function dragTo(page: Page, el: Locator, to: { x: number; y: number }, alt = false) {
  const box = (await el.boundingBox())!;
  const x = box.x + box.width / 2;
  const y = box.y + Math.min(box.height / 2, 30);
  await page.mouse.move(x, y);
  await page.mouse.down();
  for (let i = 1; i <= 12; i++) await page.mouse.move(x + ((to.x - x) * i) / 12, y + ((to.y - y) * i) / 12);
  if (alt) await page.keyboard.down('Alt');
  await page.mouse.move(to.x + 1, to.y + 1);
  await page.mouse.up();
  if (alt) await page.keyboard.up('Alt');
}

/** A point on the screen right of every shot, on the empty canvas. */
async function emptyRight(page: Page, el: Locator) {
  const box = (await el.boundingBox())!;
  return { x: box.x + box.width * 3.2, y: box.y + box.height / 2 };
}

test('a frame dropped on the empty canvas stays there: after a reload, in a second window and for another member', async ({
  browser,
}) => {
  const ownerPage = await owner(browser);
  const place = await frames(ownerPage, 'Free frames', ['A', 'B', 'C']);
  const other = await person(browser, 'Second creator');
  const add = await ownerPage.request.post(`/api/projects/${place.id}/members`, {
    data: { people: [{ email: other.email, role: 'creator' }] },
  });
  expect(add.ok()).toBe(true);
  const problems = watch(ownerPage);
  await open(ownerPage, place.ref, place.ids.A);
  await expect.poll(async () => (await board(ownerPage, place.id)).rev, { timeout: 20_000 }).toBeGreaterThan(0);
  const rowsBefore = (await board(ownerPage, place.id)).data.rows;
  await roomAround(ownerPage);
  const a = frame(ownerPage, place.ids.A);
  const was = await at(a);
  await dragTo(ownerPage, a, await emptyRight(ownerPage, a));
  await expect
    .poll(async () => (await marks(ownerPage, place.id)).data.free?.[String(place.ids.A)], { timeout: 10_000 })
    .toBeTruthy();
  const kept = (await marks(ownerPage, place.id)).data.free![String(place.ids.A)];
  const here = await at(a);
  expect(here).toEqual([kept.x, kept.y]);
  expect(here[0]).toBeGreaterThan(was[0] + 300); // well away from its shot
  expect(kept.x % 8).toBe(0); // on the grid
  // its shot is as it was: it is still in it (an empty place there), and says which shot it is from
  expect((await board(ownerPage, place.id)).data.rows).toEqual(rowsBefore);
  await expect(a.locator('[data-slate] b')).toHaveText(/^Shot \d · Take 1$/);
  await expect(putBack(ownerPage)).toBeVisible(); // selected: its bar can put it back

  // the arrow keys move it by 8 units, with Shift by 1
  await ownerPage.keyboard.press('ArrowRight');
  await expect.poll(() => at(a)).toEqual([kept.x + 8, kept.y]);
  await ownerPage.keyboard.press('Shift+ArrowDown');
  await expect.poll(() => at(a)).toEqual([kept.x + 8, kept.y + 1]);
  await expect
    .poll(async () => (await marks(ownerPage, place.id)).data.free?.[String(place.ids.A)]?.y, { timeout: 10_000 })
    .toBe(kept.y + 1);
  const final = [kept.x + 8, kept.y + 1];

  await ownerPage.reload();
  await expect(frame(ownerPage, place.ids.A)).toBeVisible({ timeout: 20_000 });
  expect(await at(frame(ownerPage, place.ids.A))).toEqual(final);

  const second = await ownerPage.context().newPage(); // a second window of the same person
  await open(second, place.ref, place.ids.A);
  expect(await at(frame(second, place.ids.A))).toEqual(final);

  await open(other.page, place.ref, place.ids.A); // another member
  expect(await at(frame(other.page, place.ids.A))).toEqual(final);

  // the other member moves it on: the first window follows without a reload (the live message names the marks)
  await roomAround(other.page);
  const theirs = frame(other.page, place.ids.A);
  const box = (await theirs.boundingBox())!;
  await dragTo(other.page, theirs, { x: box.x + box.width / 2 + 60, y: box.y + 40 });
  await expect.poll(async () => (await at(frame(second, place.ids.A)))[0], { timeout: 15_000 }).not.toBe(final[0]);
  expect(problems).toEqual([]);
});

test('dropped on a shot a frame joins it; with Alt held it stays free; Put back returns it', async ({ browser }) => {
  const page = await owner(browser);
  const place = await frames(page, 'Free rows', ['A', 'B', 'C']);
  await open(page, place.ref, place.ids.A);
  await expect.poll(async () => (await board(page, place.id)).rev, { timeout: 20_000 }).toBeGreaterThan(0);
  const before = (await board(page, place.id)).data.rows!;
  const rowOf = (rows: Rows, id: number) => rows.find((r) => r.keys.includes(id))?.id;

  // with Alt held over C's shot: free, the shots as they were
  const b = frame(page, place.ids.B);
  const target = (await frame(page, place.ids.C).boundingBox())!;
  const onC = { x: target.x + target.width / 2 + 10, y: target.y + target.height / 2 }; // in the shot, clear of the lines
  await dragTo(page, b, onC, true);
  await expect
    .poll(async () => (await marks(page, place.id)).data.free?.[String(place.ids.B)], { timeout: 10_000 })
    .toBeTruthy();
  expect((await board(page, place.id)).data.rows).toEqual(before);

  // Put back (the bar of the selected free frame): in its place in its shot again
  await putBack(page).click();
  await expect
    .poll(async () => (await marks(page, place.id)).data.free?.[String(place.ids.B)] ?? null, { timeout: 10_000 })
    .toBeNull();
  await expect(putBack(page)).toBeHidden();

  // without Alt: the shot lights up under the drag, and the frame joins it
  const box = (await b.boundingBox())!;
  await page.mouse.move(box.x + box.width / 2, box.y + 20);
  await page.mouse.down();
  for (let i = 1; i <= 12; i++)
    await page.mouse.move(
      box.x + box.width / 2 + ((onC.x - box.x - box.width / 2) * i) / 12,
      box.y + 20 + ((onC.y - box.y - 20) * i) / 12,
    );
  await expect(page.locator(`[data-over-row="${rowOf(before, place.ids.C)}"]`)).toBeVisible();
  await page.mouse.up();
  await expect
    .poll(async () => {
      const rows = (await board(page, place.id)).data.rows ?? [];
      return rowOf(rows, place.ids.B) === rowOf(rows, place.ids.C);
    })
    .toBe(true);
  expect((await marks(page, place.id)).data.free?.[String(place.ids.B)]).toBeUndefined();
});

test('a take from Outputs moves out and back; its board and shot number stay; a new take lands beside it', async ({
  browser,
}) => {
  const page = await owner(browser);
  const place = await frames(page, 'Free outputs', ['A', 'E']);
  placeOnBoard(place.ids.E, 'Outputs', 1);
  await open(page, place.ref, place.ids.E);
  const e = frame(page, place.ids.E);
  await roomAround(page);
  const home = await at(e);
  const box = (await e.boundingBox())!;
  await dragTo(page, e, { x: box.x + box.width / 2, y: box.y + box.height * 4 }); // below the boards
  await expect
    .poll(async () => (await marks(page, place.id)).data.free?.[String(place.ids.E)], { timeout: 10_000 })
    .toBeTruthy();
  const moved = await at(e);
  expect(moved).not.toEqual(home);
  await expect(e.locator('[data-slate] b')).toHaveText('Shot 1');

  // only where it is drawn changed: still on Outputs, still shot 1
  const placed = (await (await page.request.get(`/api/library/placement?project=${place.id}`)).json()) as {
    boards: { name: string; stacks: { items: number[] }[] }[];
  };
  expect(placed.boards.find((x) => x.name === 'Outputs')!.stacks.flatMap((s) => s.items)).toContain(place.ids.E);
  const library = (await (await page.request.get(`/api/library?all=1&project=${place.id}`)).json()) as {
    items: { id: number; settings?: { shot_number?: number; board?: string } }[];
  };
  expect(library.items.find((i) => i.id === place.ids.E)!.settings).toMatchObject({ shot_number: 1, board: 'Outputs' });

  await page.reload();
  await expect(frame(page, place.ids.E)).toBeVisible({ timeout: 20_000 });
  expect(await at(frame(page, place.ids.E))).toEqual(moved);

  // a new take of shot 1, made after it was moved, is drawn beside it
  const later = await upload(page, place.id, 'F');
  placeOnBoard(later, 'Outputs', 1);
  await page.reload();
  await expect(frame(page, later)).toBeVisible({ timeout: 20_000 });
  expect(await at(frame(page, later))).toEqual([moved[0] + 240 + 48, moved[1]]);

  // dropped on its own board: put back
  await page.keyboard.press('1');
  await page.waitForTimeout(600);
  const outputs = page.locator('[class*="board-chip"]', { hasText: 'Outputs' });
  const chip = (await outputs.boundingBox())!;
  await dragTo(page, frame(page, place.ids.E), { x: chip.x + chip.width / 2, y: chip.y + chip.height + 8 });
  await expect
    .poll(async () => (await marks(page, place.id)).data.free?.[String(place.ids.E)] ?? null, { timeout: 10_000 })
    .toBeNull();
});

test("a viewer sees a free frame where it is, and can't move it or save", async ({ browser }) => {
  const ownerPage = await owner(browser);
  const place = await frames(ownerPage, 'Free viewer', ['A', 'B']);
  await open(ownerPage, place.ref, place.ids.A);
  await roomAround(ownerPage);
  const a = frame(ownerPage, place.ids.A);
  await dragTo(ownerPage, a, await emptyRight(ownerPage, a));
  await expect
    .poll(async () => (await marks(ownerPage, place.id)).data.free?.[String(place.ids.A)], { timeout: 10_000 })
    .toBeTruthy();
  const kept = await marks(ownerPage, place.id);
  const where = kept.data.free![String(place.ids.A)];

  const viewer = await person(browser, 'Free viewer');
  // added from outside before Task 33 (part 4): a guest keeps the place; a project's Add now takes only its organization's people
  addGuest(place.id, viewer.email, 'viewer');
  const page = viewer.page;
  const problems = watch(page);
  await open(page, place.ref, place.ids.A);
  const theirs = frame(page, place.ids.A);
  expect(await at(theirs)).toEqual([where.x, where.y]);
  await theirs.click();
  await expect(putBack(page)).toHaveCount(0); // no Put back for a viewer
  await dragTo(page, theirs, { x: 50, y: 300 });
  await page.keyboard.press('ArrowLeft');
  await page.waitForTimeout(1500);
  expect(await at(theirs)).toEqual([where.x, where.y]);
  expect((await marks(page, place.id)).rev).toBe(kept.rev);
  const refused = await page.request.put('/api/boards/canvas-marks', {
    data: { project: place.id, data: { free: {} }, rev: kept.rev },
  });
  expect(refused.status()).toBe(403);
  expect((await marks(ownerPage, place.id)).data.free?.[String(place.ids.A)]).toEqual(where);
  expect(problems).toEqual([]);
});

test('a numbered take moved freely: a newer take of its shot is drawn beside it, an older one stays in its row', async ({
  browser,
}) => {
  const page = await owner(browser);
  const place = await frames(page, 'Free takes', ['A', 'T1']);
  shotOf(place.ids.T1, 1);
  await open(page, place.ref, place.ids.T1);
  await roomAround(page);
  const t1 = frame(page, place.ids.T1);
  await dragTo(page, t1, await emptyRight(page, t1));
  await expect
    .poll(async () => (await marks(page, place.id)).data.free?.[String(place.ids.T1)], { timeout: 10_000 })
    .toBeTruthy();
  const where = await at(t1);
  const t2 = await upload(page, place.id, 'T2');
  shotOf(t2, 1);
  await page.reload();
  await expect(frame(page, t2)).toBeVisible({ timeout: 20_000 });
  expect(await at(frame(page, t2))).toEqual([where[0] + 240 + 48, where[1]]);
  await expect(frame(page, t2).locator('[data-slate] b')).toHaveText('Shot 1 · Take 2 of 2');
});

test('several selected frames keep their distances; a stack moves as one; a NeuralCore file moves freely', async ({
  browser,
}) => {
  const page = await owner(browser);
  const place = await frames(page, 'Free groups', ['A', 'B', 'S1', 'S2']);
  placeOnBoard(place.ids.S1, 'Characters', 0, 'hero');
  placeOnBoard(place.ids.S2, 'Characters', 0, 'hero'); // on top of S1
  const kit = await page.request.post('/api/kit', {
    multipart: {
      file: { name: 'hall.png', mimeType: 'image/png', buffer: PNG },
      name: 'Hall',
      type: 'location',
      project_id: String(place.id),
    },
  });
  expect(kit.ok(), await kit.text()).toBe(true);
  const hall = 'kit:' + ((await kit.json()) as { id: number }).id;
  await open(page, place.ref, place.ids.A);
  await roomAround(page);

  // A and B together: both free, as far apart as they were
  const a = frame(page, place.ids.A);
  const b = frame(page, place.ids.B);
  const [ax, ay] = await at(a);
  const [bx, by] = await at(b);
  await a.click();
  await b.click({ modifiers: ['Shift'] });
  await expect(page.getByText('2 selected', { exact: true })).toBeVisible();
  await dragTo(page, a, await emptyRight(page, a));
  await expect
    .poll(async () => Object.keys((await marks(page, place.id)).data.free ?? {}).length, { timeout: 10_000 })
    .toBe(2);
  const [nax, nay] = await at(a);
  const [nbx, nby] = await at(b);
  expect([nbx - nax, nby - nay]).toEqual([bx - ax, by - ay]);
  expect(nax % 8).toBe(0); // the one held is on the grid
  await expect(putBack(page)).toBeVisible(); // both have a place of their own: they can be put back together
  await putBack(page).click();
  await expect
    .poll(async () => Object.keys((await marks(page, place.id)).data.free ?? {}).length, { timeout: 10_000 })
    .toBe(0);

  // the stack on Characters: dragged by its top take, both takes move as one
  const top = frame(page, place.ids.S2);
  const under = frame(page, place.ids.S1);
  const [tx, ty] = await at(top);
  const [ux, uy] = await at(under);
  const box = (await top.boundingBox())!;
  await dragTo(page, top, { x: box.x + box.width / 2, y: box.y + box.height * 5 });
  await expect
    .poll(async () => Object.keys((await marks(page, place.id)).data.free ?? {}), { timeout: 10_000 })
    .toEqual(['stack:board:Characters:hero']);
  const [ntx, nty] = await at(top);
  const [nux, nuy] = await at(under);
  expect([ntx - tx, nty - ty]).not.toEqual([0, 0]);
  expect([nux - ux, nuy - uy]).toEqual([ntx - tx, nty - ty]);

  // the NeuralCore file: selected and moved like any frame, kept after a reload
  const file = frame(page, hall);
  await expect(file).toBeVisible();
  const fileBox = (await file.boundingBox())!;
  await dragTo(page, file, { x: fileBox.x + fileBox.width / 2, y: fileBox.y + fileBox.height * 6 });
  await expect.poll(async () => (await marks(page, place.id)).data.free?.[hall], { timeout: 10_000 }).toBeTruthy();
  const moved = await at(file);
  await expect(putBack(page)).toBeVisible();
  await page.reload();
  await expect(frame(page, hall)).toBeVisible({ timeout: 20_000 });
  expect(await at(frame(page, hall))).toEqual(moved);
});
