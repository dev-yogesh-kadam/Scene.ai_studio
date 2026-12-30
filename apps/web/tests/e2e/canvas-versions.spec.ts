// Task 40B: earlier versions of a canvas. Two people with one canvas open: one moves a frame, the owner puts the
// earlier version back from "Earlier versions" (it asks first); both pages show the old layout without a reload, and
// nothing in the library is lost. A viewer has no entry, and the studio refuses their restore.

import { expect, test, type Browser, type Page } from '@playwright/test';
import { ACCOUNTS } from './accounts';
import { joinOrgOf } from './db';
import { project } from './seed';
import { signIn } from './signin';

// Made-up people are made here: their requests come from an address of their own (see links.spec.ts).
const ADDRESS = { 'cf-connecting-ip': `203.0.113.${1 + Math.floor(Math.random() * 250)}` };
test.use({ extraHTTPHeaders: ADDRESS });

const PNG = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==',
  'base64',
);
type Rows = { keys: (string | number)[] }[];

async function owner(browser: Browser) {
  const context = await browser.newContext({ extraHTTPHeaders: ADDRESS });
  const page = await context.newPage();
  await signIn(page, 'admin');
  return { context, page };
}

async function person(browser: Browser, name: string) {
  const context = await browser.newContext({ extraHTTPHeaders: ADDRESS });
  const page = await context.newPage();
  const account = {
    email: `versions-${Date.now()}-${Math.random().toString(36).slice(2, 6)}@local.test`,
    name,
    password: 'Canvas-person-2026-pass',
  };
  const made = await page.request.post('/api/auth/register', { data: account });
  expect(made.ok(), await made.text()).toBe(true);
  joinOrgOf(ACCOUNTS.admin.email, account.email);
  return { context, page, ...account };
}

/** A project with four uploaded pictures (A to D), each in a shot of its own, that layout saved first: the version a
 *  restore goes back to. */
async function fourFrames(page: Page, name: string) {
  const place = await project(page, `${name} ${Date.now()}`);
  const ids: Record<string, number> = {};
  for (const letter of ['A', 'B', 'C', 'D']) {
    const up = await page.request.post('/api/library/upload', {
      multipart: {
        file: { name: `${letter}.png`, mimeType: 'image/png', buffer: Buffer.concat([PNG, Buffer.from(letter)]) },
        project_id: String(place.id),
      },
    });
    expect(up.ok(), await up.text()).toBe(true);
    ids[letter] = ((await up.json()) as { id: number }).id;
  }
  const layout = {
    rows: ['A', 'B', 'C', 'D'].map((letter, i) => ({ id: i + 1, name: '', keys: [ids[letter]] })),
    count: 4,
    picks: {},
  };
  const saved = await page.request.put('/api/boards/canvas', { data: { project: place.id, data: layout, rev: 0 } });
  expect(saved.ok(), await saved.text()).toBe(true);
  return { ...place, ids };
}

const filled = async (page: Page, id: number) =>
  (
    ((await (await page.request.get(`/api/boards/canvas?project=${id}`)).json()) as { data: { rows?: Rows } }).data
      .rows ?? []
  ).filter((r) => r.keys.length);
const frame = (page: Page, letter: string) => page.locator(`[title="${letter}"], [title="${letter}.png"]`).first();
const together = (all: Rows, a: number, b: number) => all.some((r) => r.keys.includes(a) && r.keys.includes(b));

/** On this page's screen: are the two frames in one row (the same height on the canvas)? */
async function sideBySide(page: Page, a: string, b: string) {
  const [one, two] = [await frame(page, a).boundingBox(), await frame(page, b).boundingBox()];
  return !!one && !!two && Math.abs(one.y - two.y) < 4;
}

async function open(page: Page, ref: string) {
  await page.goto(`/canvas/${ref}`);
  await expect(frame(page, 'A')).toBeVisible({ timeout: 20_000 });
}

test('two people with the canvas open: a restore reaches both pages, and nothing is lost', async ({ browser }) => {
  const own = await owner(browser);
  const place = await fourFrames(own.page, 'Versions, two people');
  const other = await person(browser, 'Versions creator');
  const added = await own.page.request.post(`/api/projects/${place.id}/members`, {
    data: { people: [{ email: other.email, role: 'creator' }] },
  });
  expect(added.ok()).toBe(true);
  await open(own.page, place.ref);
  await open(other.page, place.ref);
  await expect.poll(async () => (await filled(own.page, place.id)).length, { timeout: 20_000 }).toBe(4);

  // the creator moves C down into D's shot: saved, and the owner's page follows
  await frame(other.page, 'C').click();
  await other.page.keyboard.press('ArrowDown');
  await expect
    .poll(async () => together(await filled(other.page, place.id), place.ids.C, place.ids.D), { timeout: 15_000 })
    .toBe(true);
  await expect.poll(() => sideBySide(own.page, 'C', 'D'), { timeout: 15_000 }).toBe(true);

  // the owner opens Earlier versions: the oldest layout is the four shots saved first
  await own.page.getByRole('button', { name: 'Earlier versions' }).click();
  const list = own.page.getByRole('dialog', { name: 'Earlier versions' });
  const rows = list.getByRole('listitem').filter({ hasText: 'Frames and shots' });
  await expect(rows.first()).toBeVisible({ timeout: 10_000 });
  const listed = await rows.count();

  // Restore asks first: Cancel changes nothing
  await rows.last().getByRole('button', { name: 'Restore' }).click();
  const question = own.page.getByRole('dialog', { name: 'Restore this version?' });
  await question.getByRole('button', { name: 'Cancel' }).click();
  await own.page.waitForTimeout(500);
  expect(together(await filled(own.page, place.id), place.ids.C, place.ids.D)).toBe(true);

  await rows.last().getByRole('button', { name: 'Restore' }).click();
  await question.getByRole('button', { name: 'Restore' }).click();
  await expect(list).toBeHidden({ timeout: 10_000 });
  await expect
    .poll(async () => together(await filled(own.page, place.id), place.ids.C, place.ids.D), { timeout: 15_000 })
    .toBe(false);
  // both pages show it without a reload (the usual live message), and neither saves the old layout over it
  await expect.poll(() => sideBySide(own.page, 'C', 'D'), { timeout: 15_000 }).toBe(false);
  await expect.poll(() => sideBySide(other.page, 'C', 'D'), { timeout: 15_000 }).toBe(false);
  await other.page.waitForTimeout(3000);
  const kept = await filled(own.page, place.id);
  expect(together(kept, place.ids.C, place.ids.D)).toBe(false);
  expect(kept.flatMap((r) => r.keys).sort()).toEqual(Object.values(place.ids).sort()); // none lost, none twice

  // today's canvas was kept as a version: it can be put back in turn
  await own.page.getByRole('button', { name: 'Earlier versions' }).click();
  await expect(rows).toHaveCount(listed + 1, { timeout: 10_000 });
});

test('a viewer has no Earlier versions, and the studio refuses their restore', async ({ browser }) => {
  const own = await owner(browser);
  const place = await fourFrames(own.page, 'Versions, viewer');
  const viewer = await person(browser, 'Versions viewer');
  const added = await own.page.request.post(`/api/projects/${place.id}/members`, {
    data: { people: [{ email: viewer.email, role: 'viewer' }] },
  });
  expect(added.ok()).toBe(true);
  await open(own.page, place.ref);
  await frame(own.page, 'C').click();
  await own.page.keyboard.press('ArrowDown'); // a save that keeps the first layout as a version
  await expect
    .poll(async () => together(await filled(own.page, place.id), place.ids.C, place.ids.D), { timeout: 15_000 })
    .toBe(true);
  const versions = (await (await own.page.request.get(`/api/canvas/versions?project=${place.id}`)).json()) as {
    versions: { id: number }[];
  };
  expect(versions.versions.length).toBeGreaterThan(0);

  await open(viewer.page, place.ref);
  await expect(viewer.page.getByRole('button', { name: 'Earlier versions' })).toHaveCount(0);
  expect((await viewer.page.request.get(`/api/canvas/versions?project=${place.id}`)).status()).toBe(403);
  const refused = await viewer.page.request.post(`/api/canvas/versions/${versions.versions[0].id}/restore`, {
    data: { project: place.id },
  });
  expect(refused.status()).toBe(403);
});
