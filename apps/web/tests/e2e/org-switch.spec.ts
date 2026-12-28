// Task 29, Fix 6: the organization as a card in the account menu, a switch button that lists them all, and choosing one
// (the one ticked too) goes to All projects, which lists that organization's projects. The sidebar's first row opens
// the same list. 1, 2 and 30 organizations, a long name, Older projects only, no organization; from Home, Library,
// settings and a canvas; Back; keyboard, touch, 390px, both themes. Made-up people, seeded by the API and SQL only.

import { expect, test, type Browser, type Locator, type Page } from '@playwright/test';
import { runSql } from './db';
import { watch } from './watch';

const ADDRESS = { 'cf-connecting-ip': `198.51.100.${1 + Math.floor(Math.random() * 250)}` };
test.use({ extraHTTPHeaders: ADDRESS });

const LONG = 'The Very Long Named Monsoon Films and Pictures Company Ltd';

async function person(browser: Browser, name: string, options: Parameters<Browser['newContext']>[0] = {}) {
  const page = await (await browser.newContext({ extraHTTPHeaders: ADDRESS, ...options })).newPage();
  const account = {
    email: `${name.toLowerCase().replace(/\W+/g, '-')}-${Date.now()}-${Math.random().toString(36).slice(2, 6)}@local.test`,
    name,
    password: 'Switch-person-2026-pass',
  };
  const made = await page.request.post('/api/auth/register', { data: account });
  expect(made.ok(), await made.text()).toBe(true);
  return { page, id: ((await made.json()) as { id: number }).id };
}

async function org(page: Page, name: string) {
  const made = await page.request.post('/api/orgs', { data: { name } });
  expect(made.ok(), await made.text()).toBe(true);
  return (await made.json()) as { ref: string };
}

async function film(page: Page, name: string, ref: string) {
  const made = await page.request.post('/api/projects', { data: { name, org: ref } });
  expect(made.ok(), await made.text()).toBe(true);
  return (await made.json()) as { id: number; ref: string };
}

const randomRef = (head: string) =>
  head +
  Array.from(
    { length: 13 },
    () => 'abcdefghijkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789'[Math.floor(Math.random() * 56)],
  ).join('');

async function box(l: Locator) {
  const b = await l.boundingBox();
  expect(b).not.toBeNull();
  return b!;
}

async function openAccount(page: Page) {
  await page.getByRole('button', { name: 'Your account' }).click();
  const menu = page.getByRole('menu', { name: 'Account' });
  await expect(menu).toBeVisible();
  return menu;
}

/** The list over the account menu (or in the sidebar's menu). */
const listOf = (page: Page) => page.getByRole('group', { name: 'Organizations' });

test('the card says the organization, its role and members; the switch lists all; choosing one goes to All projects', async ({
  browser,
}) => {
  const asha = await person(browser, 'Asha Rao');
  const page = asha.page;
  const problems = watch(page);
  const first = await org(page, 'Harbour Films');
  const second = await org(page, LONG);
  await film(page, 'Lighthouse', first.ref);
  const night = await film(page, 'Night market', second.ref);
  // a second person in Harbour Films: "2 members"
  const kiran = await person(browser, 'Kiran Das');
  runSql(
    "INSERT INTO organization_members (org_id, user_id, role, joined) SELECT id, %s, 'member', now() FROM organizations WHERE ref = %s",
    [kiran.id, first.ref],
  );
  await page.setViewportSize({ width: 1280, height: 800 });

  // Harbour Films shown first: the card
  await page.goto('/library');
  await page.evaluate(([key, ref]) => localStorage.setItem(key, ref), [`scene.org.${asha.id}`, first.ref]);
  await page.reload();
  let menu = await openAccount(page);
  const card = menu.getByRole('group', { name: 'Organization' });
  await expect(card).toContainText('Organization');
  await expect(card).toContainText('Harbour Films');
  await expect(card).toContainText('Owner');
  await expect(card).toContainText('2 members');
  await expect(card.getByText('H', { exact: true })).toBeVisible(); // the tile
  const switcher = menu.getByRole('menuitem', { name: 'Switch organization' });
  // the list replaces the menu's content: the button opens no popup of its own (Task 29 review)
  await expect(switcher).not.toHaveAttribute('aria-haspopup');
  await expect(switcher).not.toHaveAttribute('aria-expanded');
  // the long list of organizations is not in the menu itself any more
  await expect(menu.getByRole('menuitemradio', { name: /Films|Monsoon/ })).toHaveCount(0); // (Theme and Motion are radios too)
  // the rows for the organization shown stay under the card
  for (const row of ['Organization settings', 'Manage team', 'Plan and credits'])
    await expect(menu.getByRole('menuitem', { name: row, exact: true })).toBeVisible();

  await switcher.click();
  const list = listOf(page);
  await expect(list).toBeVisible();
  await expect(list.getByRole('menuitemradio')).toHaveCount(2);
  await expect(list.getByRole('menuitemradio', { name: /Harbour Films/ })).toHaveAttribute('aria-checked', 'true');
  await expect(list.getByRole('menuitemradio', { name: /Harbour Films/ })).toBeFocused();
  await expect(list.getByRole('menuitem', { name: 'New organization' })).toBeVisible();
  // the long name is cut with "…", and whole in its title
  const long = list.getByRole('menuitemradio', { name: new RegExp(LONG) });
  await expect(long).toHaveAttribute('title', LONG);
  expect(
    await long
      .locator('span')
      .nth(1)
      .evaluate((el) => el.scrollWidth > el.clientWidth),
  ).toBe(true);
  const l = await box(list);
  expect(l.x).toBeGreaterThanOrEqual(0);
  expect(l.x + l.width).toBeLessThanOrEqual(1280);

  // choosing the other: All projects of that organization
  await long.click();
  await expect(page).toHaveURL(/\/projects$/);
  await expect(page.getByRole('heading', { level: 1, name: LONG })).toBeVisible();
  await expect(page.getByText('Night market')).toBeVisible();
  await expect(page.getByText('Lighthouse')).toBeHidden();
  await expect(page.getByRole('menu', { name: 'Account' })).toBeHidden();
  // Back goes to where it was
  await page.goBack();
  await expect(page).toHaveURL(/\/library$/);

  // the one already ticked goes there too, from settings and from a canvas (whose bar has the account menu)
  for (const where of ['/settings', `/canvas/${night.ref}`, '/home']) {
    await page.goto(where);
    menu = await openAccount(page);
    await menu.getByRole('menuitem', { name: 'Switch organization' }).click();
    await listOf(page)
      .getByRole('menuitemradio', { name: new RegExp(LONG) })
      .click();
    await expect(page, `from ${where}`).toHaveURL(/\/projects$/);
    await expect(page.getByRole('heading', { level: 1, name: LONG })).toBeVisible();
  }
  // and the other one from a canvas of this one
  await page.goto(`/canvas/${night.ref}`);
  menu = await openAccount(page);
  await expect(menu.getByTestId('org-chip')).toContainText(LONG);
  await menu.getByRole('menuitem', { name: 'Switch organization' }).click();
  await listOf(page)
    .getByRole('menuitemradio', { name: /Harbour Films/ })
    .click();
  await expect(page).toHaveURL(/\/projects$/);
  await expect(page.getByRole('heading', { level: 1, name: 'Harbour Films' })).toBeVisible();
  await expect(page.getByText('Lighthouse')).toBeVisible();

  // the sidebar's first row opens the same list, and goes the same way
  await page.goto('/library');
  await page.getByRole('complementary', { name: 'Scene.ai' }).getByTestId('org-chip').click();
  await expect(listOf(page).getByRole('menuitemradio')).toHaveCount(2);
  await listOf(page)
    .getByRole('menuitemradio', { name: new RegExp(LONG) })
    .click();
  await expect(page).toHaveURL(/\/projects$/);
  await expect(page.getByRole('heading', { level: 1, name: LONG })).toBeVisible();
  expect(problems).toEqual([]);
  await page.context().close();
  await kiran.page.context().close();
});

test('by keyboard: the switch, the list, Escape one step back, then the menu closes', async ({ browser }) => {
  const { page } = await person(browser, 'Ravi Shah');
  await org(page, 'Ravi Pictures');
  await org(page, 'Second Unit');
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto('/projects');
  const menu = await openAccount(page);
  const switcher = menu.getByRole('menuitem', { name: 'Switch organization' });
  await switcher.focus();
  await page.keyboard.press('Enter');
  const list = listOf(page);
  await expect(list).toBeVisible();
  await expect(list.getByRole('menuitemradio', { checked: true })).toBeFocused();
  await page.keyboard.press('Escape'); // one step back: the card again
  await expect(list).toBeHidden();
  await expect(menu).toBeVisible();
  await expect(switcher).toBeFocused();
  await page.keyboard.press('Escape'); // then the menu
  await expect(menu).toBeHidden();
  await expect(page.getByRole('button', { name: 'Your account' })).toBeFocused();
  // the list's first row goes back too
  await openAccount(page);
  await switcher.click();
  await list.getByRole('menuitem', { name: 'Organizations' }).click();
  await expect(switcher).toBeVisible();
  await page.context().close();
});

test('one organization: the card says 1 member; 30: the list scrolls inside and the last one can be chosen', async ({
  browser,
}) => {
  const one = await person(browser, 'Leela Nair');
  const page = one.page;
  await org(page, 'Leela Films');
  await page.setViewportSize({ width: 1280, height: 720 });
  await page.goto('/projects');
  const menu = await openAccount(page);
  await expect(menu.getByRole('group', { name: 'Organization' })).toContainText('1 member');
  await expect(menu.getByRole('group', { name: 'Organization' })).not.toContainText('1 members');
  // 29 more, straight in the database (the API allows 20 new ones an hour)
  for (let i = 2; i <= 30; i++) {
    const ref = randomRef('ORG');
    runSql(
      "WITH o AS (INSERT INTO organizations (ref, name, created_by, created) VALUES (%s, %s, %s, now()) RETURNING id) INSERT INTO organization_members (org_id, user_id, role, joined) SELECT id, %s, 'admin', now() FROM o",
      [ref, `Studio number ${String(i).padStart(2, '0')}`, one.id, one.id],
    );
  }
  await page.reload();
  await (await openAccount(page)).getByRole('menuitem', { name: 'Switch organization' }).click();
  const list = listOf(page);
  await expect(list.getByRole('menuitemradio')).toHaveCount(30);
  const shown = await box(list);
  expect(shown.y).toBeGreaterThanOrEqual(0);
  expect(shown.y + shown.height).toBeLessThanOrEqual(720);
  const last = list.getByRole('menuitemradio', { name: /Studio number 30/ });
  await last.scrollIntoViewIfNeeded();
  await expect(last).toBeInViewport();
  await expect(list.getByRole('menuitem', { name: 'New organization' })).toBeInViewport();
  await last.click();
  await expect(page).toHaveURL(/\/projects$/);
  await expect(page.getByRole('heading', { level: 1, name: 'Studio number 30' })).toBeVisible();
  await page.context().close();
});

test('Older projects only, and in no organization', async ({ browser }) => {
  const old = await person(browser, 'Sara Old');
  const page = old.page;
  await page.setViewportSize({ width: 1280, height: 800 });
  // in none: the card says so, and the list offers New organization
  await page.goto('/settings');
  let menu = await openAccount(page);
  await expect(menu.getByRole('group', { name: 'Organization' })).toContainText('No organization yet');
  await menu.getByRole('menuitem', { name: 'Switch organization' }).click();
  await expect(listOf(page).getByRole('menuitemradio')).toHaveCount(0);
  await expect(listOf(page).getByRole('menuitem', { name: 'New organization' })).toBeVisible();
  await page.keyboard.press('Escape');
  await page.keyboard.press('Escape');
  // an older project only
  runSql(
    "INSERT INTO projects (user_id, name, created, canvas_name, ref) VALUES (%s, 'Old harbour reel', now(), 'Module 1', %s)",
    [old.id, randomRef('PRJ')],
  );
  await page.reload();
  menu = await openAccount(page);
  await expect(menu.getByRole('group', { name: 'Organization' })).toContainText('Older projects');
  await menu.getByRole('menuitem', { name: 'Switch organization' }).click();
  const older = listOf(page).getByRole('menuitemradio', { name: /Older projects/ });
  await expect(older).toHaveAttribute('aria-checked', 'true');
  await older.click();
  await expect(page).toHaveURL(/\/projects$/);
  await expect(page.getByText('Old harbour reel')).toBeVisible();
  await page.context().close();
});

test('touch at 390px, both themes: a tap on the card opens the list inside the menu, on screen', async ({
  browser,
}) => {
  const { page } = await person(browser, 'Tara Phone', {
    hasTouch: true,
    isMobile: true,
    viewport: { width: 390, height: 844 },
  });
  const problems = watch(page);
  await org(page, 'Phone Films');
  const other = await org(page, 'Pocket Pictures');
  await film(page, 'Rain song', other.ref);
  for (const theme of ['dark', 'light'] as const) {
    await page.emulateMedia({ colorScheme: theme });
    await page.goto('/home');
    await page.getByRole('button', { name: 'Your account' }).tap();
    const menu = page.getByRole('menu', { name: 'Account' });
    await menu.getByTestId('org-chip').tap();
    const list = listOf(page);
    await expect(list).toBeVisible();
    const l = await box(list);
    expect(l.x).toBeGreaterThanOrEqual(0);
    expect(l.x + l.width).toBeLessThanOrEqual(390);
    const m = await box(menu);
    expect(l.x).toBeGreaterThanOrEqual(m.x); // inside the menu
    expect(l.x + l.width).toBeLessThanOrEqual(m.x + m.width);
    await list.getByRole('menuitemradio', { name: /Pocket Pictures/ }).tap();
    await expect(page).toHaveURL(/\/projects$/);
    await expect(page.getByText('Rain song')).toBeVisible();
  }
  expect(problems).toEqual([]);
  await page.context().close();
});

// Task 29 review: the old organization's projects never show after the switch (6.3), and a canvas left through the
// switch keeps its last change, as leaving by a link does (6.6).
test("choosing another organization never shows the old one's projects, and a canvas left this way keeps its last move", async ({
  browser,
}) => {
  const { page } = await person(browser, 'Nisha Rao');
  const problems = watch(page);
  const first = await org(page, 'Harbour Films');
  const second = await org(page, 'Second Unit');
  await film(page, 'Lighthouse', first.ref);
  await film(page, 'Night market', second.ref);
  const place = await film(page, 'Moves kept', first.ref);
  const PNG = Buffer.from(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==',
    'base64',
  );
  for (const name of ['One', 'Two']) {
    const up = await page.request.post('/api/library/upload', {
      multipart: { file: { name: `${name}.png`, mimeType: 'image/png', buffer: PNG }, project_id: String(place.id) },
    });
    expect(up.ok(), await up.text()).toBe(true);
  }
  const items = (
    (await (await page.request.get(`/api/library?project=${place.id}`)).json()) as { items: { id: number }[] }
  ).items;
  await page.setViewportSize({ width: 1280, height: 800 });

  // 6.3: Harbour's All projects open, then the switch: "Lighthouse" never shows once the list is Second Unit's
  for (const from of ['/projects', '/library']) {
    await page.goto('/projects');
    await page.evaluate(([key, ref]) => localStorage.setItem(key, ref), [
      `scene.org.${(await (await page.request.get('/api/auth/me')).json()).id}`,
      first.ref,
    ] as const);
    await page.goto(from);
    if (from === '/projects') await expect(page.getByText('Lighthouse')).toBeVisible();
    await page.evaluate(() => {
      const w = window as unknown as { sawOld: boolean; watching: boolean };
      w.sawOld = false;
      w.watching = false;
      const look = () => {
        if (w.watching && location.pathname === '/projects' && document.body.innerText.includes('Lighthouse'))
          w.sawOld = true;
      };
      new MutationObserver(look).observe(document.body, { childList: true, subtree: true, characterData: true });
      setInterval(look, 5);
    });
    await (await openAccount(page)).getByRole('menuitem', { name: 'Switch organization' }).click();
    const pick = listOf(page).getByRole('menuitemradio', { name: /Second Unit/ });
    await pick.evaluate((el) => {
      el.addEventListener('click', () => ((window as unknown as { watching: boolean }).watching = true), {
        capture: true,
      });
    });
    await pick.click();
    await expect(page).toHaveURL(/\/projects$/);
    await expect(page.getByText('Night market')).toBeVisible();
    await page.waitForTimeout(300);
    expect(await page.evaluate(() => (window as unknown as { sawOld: boolean }).sawOld), `from ${from}`).toBe(false);
  }

  // 6.6: a frame moved on the canvas, then straight away the switch: the move is saved
  await page.goto(`/canvas/${place.ref}`);
  const a = page.locator(`[data-frame="${items[0].id}"]`);
  await expect(a).toBeVisible({ timeout: 20_000 });
  const panel = page.getByRole('complementary', { name: 'Make something' });
  if (await panel.isVisible()) await page.keyboard.press('Control+j');
  for (let i = 0; i < 3; i++) await page.getByRole('button', { name: 'Zoom out' }).click();
  await page.waitForTimeout(400);
  const b = (await a.boundingBox())!;
  const x = b.x + b.width / 2;
  const y = b.y + Math.min(b.height / 2, 30);
  const to = { x: b.x + b.width * 3.2, y: b.y + b.height / 2 };
  await page.mouse.move(x, y);
  await page.mouse.down();
  for (let i = 1; i <= 12; i++) await page.mouse.move(x + ((to.x - x) * i) / 12, y + ((to.y - y) * i) / 12);
  await page.mouse.up();
  // no wait for the save: leave at once through the switch
  await (await openAccount(page)).getByRole('menuitem', { name: 'Switch organization' }).click();
  await listOf(page)
    .getByRole('menuitemradio', { name: /Second Unit/ })
    .click();
  await expect(page).toHaveURL(/\/projects$/);
  await expect
    .poll(
      async () =>
        (
          (await (await page.request.get(`/api/boards/canvas-marks?project=${place.id}`)).json()) as {
            data: { free?: Record<string, unknown> };
          }
        ).data.free?.[String(items[0].id)],
      { timeout: 10_000 },
    )
    .toBeTruthy();
  expect(problems).toEqual([]);
  await page.context().close();
});
