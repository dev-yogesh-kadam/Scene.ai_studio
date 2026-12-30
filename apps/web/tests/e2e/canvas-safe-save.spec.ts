// Task 40A: canvas changes are never lost. Offline, two frames moved: back online they are saved, and a reload shows
// them where they were put. A tab closed while offline: opened again, the change is put back (the copy in this browser)
// and saved. Two people on one canvas, one offline for a while: both changes are kept.

import { expect, test, type Browser, type BrowserContext, type Page } from '@playwright/test';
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
    email: `safe-${Date.now()}-${Math.random().toString(36).slice(2, 6)}@local.test`,
    name,
    password: 'Canvas-person-2026-pass',
  };
  const made = await page.request.post('/api/auth/register', { data: account });
  expect(made.ok(), await made.text()).toBe(true);
  joinOrgOf(ACCOUNTS.admin.email, account.email);
  return { context, page, ...account };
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
const filled = async (page: Page, id: number) => ((await rows(page, id)).data.rows ?? []).filter((r) => r.keys.length);
const frame = (page: Page, letter: string) => page.locator(`[title="${letter}"], [title="${letter}.png"]`).first();
const together = (all: Rows, a: number, b: number) => all.some((r) => r.keys.includes(a) && r.keys.includes(b));

/** The canvas open with its four frames placed and saved; the layout's rows, and each frame's letter. */
async function ready(page: Page, place: Awaited<ReturnType<typeof fourFrames>>) {
  await page.goto(`/canvas/${place.ref}`);
  await expect(frame(page, 'A')).toBeVisible({ timeout: 20_000 });
  await expect.poll(async () => (await filled(page, place.id)).length, { timeout: 20_000 }).toBe(4);
  const before = await filled(page, place.id);
  const nameOf = (key: string | number) => Object.entries(place.ids).find(([, id]) => id === key)?.[0] ?? '';
  return { before, first: nameOf(before[0].keys[0]), third: nameOf(before[2].keys[0]) };
}

async function moveDown(page: Page, letter: string) {
  await frame(page, letter).click();
  await page.keyboard.press('ArrowDown');
}

/** The tab is killed, as a crashed tab or a browser ended from the task manager is: its renderer stops at once, so
 *  no last save of it is started or sent (no pagehide, no keepalive, no try as the context comes back online). Only
 *  the copy it kept in the browser is left. (Closing it, even with its pagehide stopped and its own route refusing
 *  PUTs, still let one save of it reach the studio while it was closing: the trace showed rev 2 written within
 *  the 30 ms between close and the next read, with no PUT left in the page's own log.) */
async function killTab(page: Page) {
  const cdp = await page.context().newCDPSession(page);
  const crashed = page.waitForEvent('crash');
  void cdp.send('Page.crash').catch(() => {}); // never answers: the renderer is gone
  await crashed;
  await page.close();
}

async function offline(context: BrowserContext, page: Page, on: boolean) {
  await context.setOffline(on);
  await page.evaluate((now) => window.dispatchEvent(new Event(now ? 'offline' : 'online')), on);
}

test('offline, two frames moved; back online both are saved, and a reload shows them where they were put', async ({
  browser,
}) => {
  const { context, page } = await owner(browser);
  const place = await fourFrames(page, 'Offline moves');
  const { before, first, third } = await ready(page, place);

  await offline(context, page, true);
  await moveDown(page, first);
  await moveDown(page, third);
  const state = page.getByTestId('canvas-save-state');
  await expect(state).toContainText('Not saved. Trying again', { timeout: 10_000 });
  await expect(state.getByRole('button', { name: 'Try now' })).toBeVisible();

  await offline(context, page, false);
  await expect(state).toBeHidden({ timeout: 20_000 }); // saved: nothing shown
  const kept = await filled(page, place.id);
  expect(together(kept, place.ids[first], before[1].keys[0] as number)).toBe(true);
  expect(together(kept, place.ids[third], before[3].keys[0] as number)).toBe(true);

  await page.reload();
  await expect(frame(page, 'A')).toBeVisible({ timeout: 20_000 });
  const after = await filled(page, place.id);
  expect(together(after, place.ids[first], before[1].keys[0] as number)).toBe(true);
  expect(together(after, place.ids[third], before[3].keys[0] as number)).toBe(true);
  expect(after.flatMap((r) => r.keys).sort()).toEqual(Object.values(place.ids).sort()); // none lost, none twice
});

test('a tab closed while offline: opened again, the change is put back and saved', async ({ browser }) => {
  const { context, page } = await owner(browser);
  const place = await fourFrames(page, 'Closed offline');
  const { before, first } = await ready(page, place);
  const rev = (await rows(page, place.id)).rev;

  await offline(context, page, true);
  await moveDown(page, first);
  await expect(page.getByTestId('canvas-save-state')).toContainText('Not saved', { timeout: 10_000 });
  await page.waitForTimeout(800); // the copy in this browser is written a moment after the change
  await killTab(page);
  await context.setOffline(false);

  const again = await context.newPage();
  expect((await rows(again, place.id)).rev).toBe(rev); // the studio never got it
  await again.goto(`/canvas/${place.ref}`);
  await expect(again.getByText('Your last canvas changes were put back.')).toBeVisible({ timeout: 20_000 });
  await expect
    .poll(async () => together(await filled(again, place.id), place.ids[first], before[1].keys[0] as number), {
      timeout: 15_000,
    })
    .toBe(true);
  // once saved, the copy is gone: a reload puts nothing back
  await again.reload();
  await expect(frame(again, 'A')).toBeVisible({ timeout: 20_000 });
  await again.waitForTimeout(1500);
  await expect(again.getByText('Your last canvas changes were put back.')).toHaveCount(0);
});

test('two people on one canvas, one offline for a while: both changes are kept', async ({ browser }) => {
  const own = await owner(browser);
  const place = await fourFrames(own.page, 'Two, one offline');
  const other = await person(browser, 'Online creator');
  const added = await own.page.request.post(`/api/projects/${place.id}/members`, {
    data: { people: [{ email: other.email, role: 'creator' }] },
  });
  expect(added.ok()).toBe(true);
  const { before, first, third } = await ready(own.page, place);
  await other.page.goto(`/canvas/${place.ref}`);
  await expect(frame(other.page, 'A')).toBeVisible({ timeout: 20_000 });

  await offline(own.context, own.page, true);
  await moveDown(own.page, first); // not saved: offline
  await expect(own.page.getByTestId('canvas-save-state')).toContainText('Not saved', { timeout: 10_000 });
  await moveDown(other.page, third); // saved meanwhile: a newer version than the one the owner started from
  await expect
    .poll(async () => together(await filled(other.page, place.id), place.ids[third], before[3].keys[0] as number), {
      timeout: 15_000,
    })
    .toBe(true);
  await own.page.waitForTimeout(3000); // a while offline

  await offline(own.context, own.page, false);
  await expect(own.page.getByTestId('canvas-save-state')).toBeHidden({ timeout: 30_000 });
  await expect
    .poll(
      async () => {
        const now = await filled(other.page, place.id);
        return (
          together(now, place.ids[first], before[1].keys[0] as number) &&
          together(now, place.ids[third], before[3].keys[0] as number)
        );
      },
      { timeout: 15_000 },
    )
    .toBe(true);
  for (const page of [own.page, other.page]) await page.reload();
  const kept = await filled(own.page, place.id);
  expect(kept.flatMap((r) => r.keys).sort()).toEqual(Object.values(place.ids).sort()); // none lost, none twice
  expect(together(kept, place.ids[first], before[1].keys[0] as number)).toBe(true);
  expect(together(kept, place.ids[third], before[3].keys[0] as number)).toBe(true);
});

test("two tabs offline, one closed: the other tab's save never deletes its copy; reopened, its change is back", async ({
  browser,
}) => {
  const { context, page } = await owner(browser);
  const place = await fourFrames(page, 'Two tabs');
  const { before, first, third } = await ready(page, place);
  const other = await context.newPage();
  await other.goto(`/canvas/${place.ref}`);
  await expect(frame(other, 'A')).toBeVisible({ timeout: 20_000 });

  await context.setOffline(true);
  for (const tab of [page, other]) await tab.evaluate(() => window.dispatchEvent(new Event('offline')));
  await moveDown(page, first);
  await moveDown(other, third);
  for (const tab of [page, other])
    await expect(tab.getByTestId('canvas-save-state')).toContainText('Not saved', { timeout: 10_000 });
  await page.waitForTimeout(800); // each tab's own copy is written a moment after its change
  await killTab(page); // killed offline: its change lives only in its copy
  await offline(context, other, false);
  await expect(other.getByTestId('canvas-save-state')).toBeHidden({ timeout: 20_000 }); // the other tab saved its own

  const again = await context.newPage();
  await again.goto(`/canvas/${place.ref}`);
  await expect(again.getByText('Your last canvas changes were put back.')).toBeVisible({ timeout: 20_000 });
  await expect
    .poll(
      async () => {
        const now = await filled(again, place.id);
        return (
          together(now, place.ids[first], before[1].keys[0] as number) &&
          together(now, place.ids[third], before[3].keys[0] as number)
        );
      },
      { timeout: 15_000 },
    )
    .toBe(true);
});
