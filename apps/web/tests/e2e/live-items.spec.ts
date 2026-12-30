// Task 47: small live updates. Someone else's new picture reaches an open canvas as one small request for that item
// (GET /api/library/items), never the canvas's whole list again; a viewer sees it too, and a person taken out of the
// project is told nothing. (Ten Library pages not fetched again: liveItems.test.ts.)

import { expect, test, type Browser, type Page } from '@playwright/test';
import { ACCOUNTS } from './accounts';
import { joinOrgOf } from './db';
import { project } from './seed';
import { signIn } from './signin';

const ADDRESS = { 'cf-connecting-ip': `203.0.113.${1 + Math.floor(Math.random() * 250)}` };
test.use({ extraHTTPHeaders: ADDRESS });

const PNG = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==',
  'base64',
);

async function person(browser: Browser, name: string) {
  const page = await (await browser.newContext({ extraHTTPHeaders: ADDRESS })).newPage();
  const account = {
    email: `live-${Date.now()}-${Math.random().toString(36).slice(2, 6)}@local.test`,
    name,
    password: 'Live-person-2026-pass',
  };
  const made = await page.request.post('/api/auth/register', { data: account });
  expect(made.ok(), await made.text()).toBe(true);
  joinOrgOf(ACCOUNTS.admin.email, account.email);
  return { page, ...account };
}

async function upload(page: Page, projectId: number, name: string) {
  const up = await page.request.post('/api/library/upload', {
    multipart: { file: { name, mimeType: 'image/png', buffer: PNG }, project_id: String(projectId) },
  });
  expect(up.ok(), await up.text()).toBe(true);
  return ((await up.json()) as { id: number }).id;
}

/** The requests a page makes for the canvas's whole list and for single items, counted from now. */
function counting(page: Page) {
  const seen = { lists: 0, items: [] as string[] };
  page.on('request', (request) => {
    const url = new URL(request.url());
    if (url.pathname === '/api/library' && url.searchParams.get('view') === 'canvas') seen.lists += 1;
    if (url.pathname === '/api/library/items') seen.items.push(url.searchParams.get('ids') ?? '');
  });
  return seen;
}

test("another creator's new picture reaches an open canvas as one small request", async ({ browser }) => {
  const ownerPage = await (await browser.newContext({ extraHTTPHeaders: ADDRESS })).newPage();
  await signIn(ownerPage, 'admin');
  const place = await project(ownerPage, `Live items ${Date.now()}`);
  await upload(ownerPage, place.id, 'A.png');
  const creator = await person(browser, 'Live creator');
  const viewer = await person(browser, 'Live viewer');
  const removed = await person(browser, 'Live removed');
  for (const [who, role] of [
    [creator, 'creator'],
    [viewer, 'viewer'],
    [removed, 'creator'],
  ] as const) {
    const added = await ownerPage.request.post(`/api/projects/${place.id}/members`, {
      data: { people: [{ email: who.email, role }] },
    });
    expect(added.ok()).toBe(true);
  }
  await ownerPage.goto(`/canvas/${place.ref}`);
  await viewer.page.goto(`/canvas/${place.ref}`);
  await removed.page.goto(`/canvas/${place.ref}`);
  for (const page of [ownerPage, viewer.page])
    await expect(page.locator('[title="A"], [title="A.png"]').first()).toBeVisible({ timeout: 20_000 });
  // the removed person is taken out (their page stays open)
  const members = (await (await ownerPage.request.get(`/api/projects/${place.id}/members`)).json()) as {
    members: { user_id: number; email?: string }[];
  };
  const out = members.members.find((m) => m.email === removed.email);
  expect(out).toBeTruthy();
  expect((await ownerPage.request.delete(`/api/projects/${place.id}/members/${out!.user_id}`)).ok()).toBe(true);

  const owner = counting(ownerPage);
  const watching = counting(viewer.page);
  const shutOut = counting(removed.page);
  const made = await upload(creator.page, place.id, 'E.png');
  for (const page of [ownerPage, viewer.page])
    await expect(page.locator('[title="E"], [title="E.png"]').first()).toBeVisible({ timeout: 15_000 });
  await ownerPage.waitForTimeout(1_000);
  expect(owner.lists).toBe(0); // the whole list was not asked for again
  expect(owner.items).toEqual([String(made)]); // one small request, for that item
  expect(watching.lists).toBe(0);
  expect(watching.items).toEqual([String(made)]);
  expect(shutOut.items).toEqual([]); // told nothing
});
