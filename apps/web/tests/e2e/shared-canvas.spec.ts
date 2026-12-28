// A canvas shared by several people (Part 3 of the sharing work): two creators move different frames and both moves
// stay; a viewer's canvas is view only; Share adds a person.

import { expect, test, type Browser, type Page } from '@playwright/test';
import { ACCOUNTS } from './accounts';
import { joinOrgOf } from './db';
import { project } from './seed';
import { signIn } from './signin';
import { watch } from './watch';

// Made-up people are made here: their requests come from an address of their own (see links.spec.ts).
const ADDRESS = { 'cf-connecting-ip': `203.0.113.${1 + Math.floor(Math.random() * 250)}` };
test.use({ extraHTTPHeaders: ADDRESS });

const PNG = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==',
  'base64',
);
type Rows = { keys: (string | number)[] }[];

async function person(browser: Browser, name: string) {
  const page = await (await browser.newContext({ extraHTTPHeaders: ADDRESS })).newPage();
  const account = {
    email: `canvas-${Date.now()}-${Math.random().toString(36).slice(2, 6)}@local.test`,
    name,
    password: 'Canvas-person-2026-pass',
  };
  const made = await page.request.post('/api/auth/register', { data: account });
  expect(made.ok(), await made.text()).toBe(true);
  joinOrgOf(ACCOUNTS.admin.email, account.email); // in the owner's organization (else a guest: a viewer at most)
  return { page, ...account };
}

async function owner(browser: Browser) {
  const page = await (await browser.newContext({ extraHTTPHeaders: ADDRESS })).newPage();
  await signIn(page, 'admin');
  return page;
}

/** A project with four uploaded pictures (A to D), each in a shot of its own. */
async function fourFrames(page: Page, name: string) {
  const place = await project(page, `${name} ${Date.now()}`);
  const ids: Record<string, number> = {};
  for (const letter of ['A', 'B', 'C', 'D']) {
    const up = await page.request.post('/api/library/upload', {
      multipart: { file: { name: `${letter}.png`, mimeType: 'image/png', buffer: PNG }, project_id: String(place.id) },
    });
    expect(up.ok(), await up.text()).toBe(true);
    ids[letter] = ((await up.json()) as { id: number }).id;
  }
  return { ...place, ids };
}

const rows = async (page: Page, id: number) =>
  (await (await page.request.get(`/api/boards/canvas?project=${id}`)).json()) as { data: { rows?: Rows }; rev: number };

async function add(ownerPage: Page, projectId: number, email: string, role: string) {
  const done = await ownerPage.request.post(`/api/projects/${projectId}/members`, {
    data: { people: [{ email, role }] },
  });
  expect(done.ok()).toBe(true);
}

test('two creators move different frames, and both moves survive a reload', async ({ browser }) => {
  const ownerPage = await owner(browser);
  const place = await fourFrames(ownerPage, 'Shared moves');
  const other = await person(browser, 'Second creator');
  await add(ownerPage, place.id, other.email, 'creator');

  await ownerPage.goto(`/canvas/${place.ref}`);
  await other.page.goto(`/canvas/${place.ref}`);
  for (const page of [ownerPage, other.page])
    await expect(page.locator('[title="A"], [title="A.png"]').first()).toBeVisible({ timeout: 20_000 });
  await expect
    .poll(async () => ((await rows(ownerPage, place.id)).data.rows ?? []).filter((r) => r.keys.length).length)
    .toBe(4);
  const before = (await rows(ownerPage, place.id)).data.rows!.filter((r) => r.keys.length);
  const nameOf = (key: string | number) => Object.entries(place.ids).find(([, id]) => id === key)?.[0] ?? '';
  const first = nameOf(before[0].keys[0]);
  const third = nameOf(before[2].keys[0]);
  const frame = (page: Page, letter: string) => page.locator(`[title="${letter}"], [title="${letter}.png"]`).first();

  // each moves a different frame into the shot below it, close together
  await frame(ownerPage, first).click();
  await frame(other.page, third).click();
  await ownerPage.keyboard.press('ArrowDown');
  await other.page.keyboard.press('ArrowDown');

  const together = (all: Rows, a: number, b: number) => all.some((r) => r.keys.includes(a) && r.keys.includes(b));
  await expect
    .poll(
      async () => {
        const now = (await rows(ownerPage, place.id)).data.rows ?? [];
        return (
          together(now, place.ids[first], before[1].keys[0] as number) &&
          together(now, place.ids[third], before[3].keys[0] as number)
        );
      },
      { timeout: 15_000 },
    )
    .toBe(true);
  for (const page of [ownerPage, other.page]) await page.reload();
  const kept = (await rows(ownerPage, place.id)).data.rows ?? [];
  const keys = kept.flatMap((r) => r.keys);
  expect(keys.sort()).toEqual(Object.values(place.ids).sort()); // none lost, none twice
  expect(together(kept, place.ids[first], before[1].keys[0] as number)).toBe(true);
  expect(together(kept, place.ids[third], before[3].keys[0] as number)).toBe(true);
});

test("a viewer's canvas is view only: Move and Pan but no upload, no drag, nothing saved, and no refused calls", async ({
  browser,
}) => {
  const ownerPage = await owner(browser);
  const place = await fourFrames(ownerPage, 'Viewer canvas');
  await ownerPage.goto(`/canvas/${place.ref}`); // the owner's page places the frames and saves the layout
  await expect.poll(async () => (await rows(ownerPage, place.id)).rev, { timeout: 20_000 }).toBeGreaterThan(0);
  const viewer = await person(browser, 'Viewer person');
  await add(ownerPage, place.id, viewer.email, 'viewer');
  const page = viewer.page;
  const problems = watch(page);
  await page.goto(`/canvas/${place.ref}`);
  await expect(page.getByText('View only')).toBeVisible({ timeout: 20_000 });
  await expect(page.getByRole('button', { name: 'Panel' })).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Upload an image, video or sound' })).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Move', exact: true })).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByRole('button', { name: 'Pan', exact: true })).toHaveAttribute('aria-pressed', 'false');
  await page.keyboard.press('h'); // a viewer pans too
  await expect(page.getByRole('button', { name: 'Pan', exact: true })).toHaveAttribute('aria-pressed', 'true');
  await page.keyboard.press('v');
  await expect(page.getByRole('button', { name: 'Move', exact: true })).toHaveAttribute('aria-pressed', 'true');
  const rev = (await rows(page, place.id)).rev;

  const frames = page.locator('[title="A"], [title="A.png"], [title="B"], [title="B.png"]');
  await expect(frames.first()).toBeVisible();
  const box = (await frames.first().boundingBox())!;
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.down();
  for (let i = 1; i <= 10; i++) await page.mouse.move(box.x + box.width / 2 + 30 * i, box.y + box.height / 2 + 40 * i);
  await page.mouse.up();
  await frames.first().click();
  await page.keyboard.press('ArrowDown');
  await page.keyboard.press('Delete');
  await page.waitForTimeout(1500);
  expect((await rows(page, place.id)).rev).toBe(rev); // nothing saved
  await expect(page.getByRole('button', { name: 'Download' })).toBeVisible(); // still downloads
  expect(problems).toEqual([]);
});

test('Share on the canvas adds a person', async ({ browser }) => {
  const ownerPage = await owner(browser);
  const place = await project(ownerPage, `Share adds ${Date.now()}`);
  const other = await person(browser, 'Added person');
  await ownerPage.goto(`/canvas/${place.ref}`);
  await ownerPage.getByRole('button', { name: /^Share/ }).click();
  const dialog = ownerPage.getByRole('dialog');
  await expect(dialog.getByRole('button', { name: 'Copy link' })).toBeVisible();
  await dialog.getByLabel('Email addresses').fill(other.email);
  await dialog.getByLabel('Email addresses').press('Enter');
  await dialog.getByRole('button', { name: 'Add', exact: true }).click();
  await expect(dialog.getByText(other.email)).toBeVisible();
  const members = (await (await ownerPage.request.get(`/api/projects/${place.id}/members`)).json()) as {
    members: { email: string; role: string }[];
  };
  expect(members.members.map((m) => [m.email, m.role])).toContainEqual([other.email, 'creator']);
});
