// The chosen model highlighted in the Custom menu (Task 20, Part 2): on the Chat tab the row of the model in use has a
// soft fill, its tick and its effort, whichever way it was chosen (also through "Agent selects", which says what it
// means); a row low in the list is scrolled into the menu's view on opening; on the Image tab the chosen model is
// highlighted, one at a time (Task 33: choosing another replaces it, choosing it again goes back to "Agent selects";
// each tab with a model chosen has a dot, never a count over its icon). Nothing is sent to a model. Pictures go to
// SCENE_SHOTS_DIR.

import { mkdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { expect, test, type Locator, type Page } from '@playwright/test';
import { signIn } from './signin';
import { watch } from './watch';

const HERE = dirname(fileURLToPath(import.meta.url));
const SHOTS = process.env.SCENE_SHOTS_DIR || join(HERE, '..', '..', 'test-results', 'shots');

/** The test studio has no model catalog for pictures: the menu is given one of its own (web only, nothing is run). */
const CATALOG = {
  kinds: ['image', 'video'],
  default: '',
  workflows: [
    {
      id: 'image/@test_flux',
      kind: 'image',
      title: 'Flux 2 Pro',
      description: 'Sharp pictures from words.',
      featured: true,
    },
    { id: 'image/@test_seedream', kind: 'image', title: 'Seedream 4.5', description: 'Posters and product shots.' },
    { id: 'image/@test_ideogram', kind: 'image', title: 'Ideogram 3', description: 'Pictures with lettering.' },
    { id: 'video/@test_wan', kind: 'video', title: 'Wan 3', description: 'Short clips.' },
  ],
};

/** A fresh project with one empty agent tab, its panel open. */
async function openAgent(page: Page, name: string) {
  const place = (await (await page.request.post('/api/projects', { data: { name } })).json()) as {
    id: number;
    ref: string;
  };
  const id = 'tab1';
  const put = (board: string, data: unknown) =>
    page.request.put(`/api/boards/${board}?project=${place.id}`, { data: { project: place.id, data } });
  await put('agent', { tabs: [{ id, name: 'Agent 1', created: 1, updated: 1, spent: null }], open: [id], active: id });
  await put('agent-' + id, { runs: [], workflows: [] });
  await page.goto(`/canvas/${place.ref}`);
  await expect(page.getByRole('textbox', { name: 'Message' })).toBeVisible({ timeout: 15_000 });
  return place;
}

const modeButton = (page: Page) => page.getByRole('button', { name: /^(Lite|Pro|Ultra|Custom) mode: / });

/** The mode menu opened on Custom (choosing Custom when it isn't yet), on the Chat tab. */
async function openCustom(page: Page) {
  await modeButton(page).click();
  const menu = page.getByRole('menu');
  const custom = menu.getByRole('menuitemradio', { name: /^Custom/ });
  await expect(custom).toBeVisible();
  if ((await custom.getAttribute('aria-expanded')) !== 'true') await custom.click();
  await expect(menu.getByRole('searchbox')).toBeFocused();
  return menu;
}

/** The menu's model rows (Agent selects and the models), and those of them checked. */
const rows = (menu: Locator) => menu.locator('[data-row]');
const checked = (menu: Locator) => menu.locator('[data-row][aria-checked="true"]');

/** The row is whole inside the menu's scrolling box and inside the window. */
async function inView(page: Page, row: Locator) {
  const box = (await row.boundingBox())!;
  const frame = await row.evaluate((el) => {
    let box = el.parentElement;
    while (box && !['auto', 'scroll'].includes(getComputedStyle(box).overflowY)) box = box.parentElement;
    const r = (box || document.documentElement).getBoundingClientRect();
    return { top: r.top, bottom: r.bottom };
  });
  expect(box.y).toBeGreaterThanOrEqual(frame.top - 1);
  expect(box.y + box.height).toBeLessThanOrEqual(frame.bottom + 1);
  expect(box.y + box.height).toBeLessThanOrEqual(page.viewportSize()!.height);
}

/** The highlight: a fill that is not the menu's own (nor hover grey), and a tick. */
async function highlighted(row: Locator) {
  const fill = await row.evaluate((el) => {
    const own = getComputedStyle(el).backgroundColor;
    const wrap = el.parentElement ? getComputedStyle(el.parentElement).backgroundColor : '';
    return own !== 'rgba(0, 0, 0, 0)' ? own : wrap;
  });
  expect(fill).not.toBe('rgba(0, 0, 0, 0)');
  await expect(row.locator('svg.icon').last()).toBeVisible();
}

test.beforeAll(() => mkdirSync(SHOTS, { recursive: true }));

type Prefs = { effort: Record<string, string> };
/** The efforts kept for the shared test user before each test: a level changed here is put back after it. */
let before: Record<string, string> = {};

// the same person signs in for other specs: leave no mode, model or changed effort behind. The server merges efforts
// (it never forgets one), so each level this test changed goes back to what it was, or to the model's own default.
test.afterEach(async ({ page }) => {
  const now = ((await (await page.request.get('/api/agent/preferences')).json()) as Prefs).effort || {};
  const status = (await (await page.request.get('/api/agent/status')).json()) as {
    efforts?: Record<string, { default: string | null }>;
  };
  const back = Object.fromEntries(
    Object.keys(now)
      .filter((name) => now[name] !== before[name])
      .map((name) => [name, before[name] ?? status.efforts?.[name]?.default ?? 'medium']),
  );
  const reset = await page.request.put('/api/agent/preferences', { data: { model: null, effort: back, mode: null } });
  expect(reset.ok()).toBe(true);
});

test.beforeEach(async ({ page }) => {
  await signIn(page);
  before = ((await (await page.request.get('/api/agent/preferences')).json()) as Prefs).effort || {};
  const reset = await page.request.put('/api/agent/preferences', { data: { model: null, effort: {}, mode: null } });
  expect(reset.ok()).toBe(true);
  await page.addInitScript(() => localStorage.setItem('scene.panel.last-tab', 'agent'));
  await page.route(/\/api\/workflows(\?.*)?$/, (route) => route.fulfill({ json: CATALOG }));
});

test('Chat tab: the model in use is highlighted with its effort, also low in the list and after "Agent selects"', async ({
  page,
}) => {
  const problems = watch(page);
  await page.setViewportSize({ width: 1366, height: 768 });
  await page.emulateMedia({ colorScheme: 'light', reducedMotion: 'reduce' });
  await openAgent(page, 'Models highlight');

  // Pro: Opus 5.5 at Medium. Its row is the one checked; "Agent selects" says what it means and has no tick
  let menu = await openCustom(page);
  const auto = menu.getByRole('menuitemradio', { name: /^Agent selects/ });
  await expect(auto).toContainText('Opus 5.5 · Medium');
  await expect(auto).toHaveAttribute('aria-checked', 'false');
  await expect(checked(menu)).toHaveCount(1);
  await expect(checked(menu)).toHaveText(/^Opus\s*5\.5\s*· Medium/);
  await highlighted(checked(menu));
  await page.waitForTimeout(300); // the Custom chevron's turn, for the picture
  await page.screenshot({ path: join(SHOTS, 'models-chat-opus55.png') });

  await page.emulateMedia({ colorScheme: 'dark', reducedMotion: 'reduce' });
  await expect(checked(menu)).toHaveCount(1);
  await highlighted(checked(menu));
  await page.screenshot({ path: join(SHOTS, 'models-chat-dark.png') });
  await page.emulateMedia({ colorScheme: 'light', reducedMotion: 'reduce' });

  // the last "All models" row, low in the list: chosen, the menu closes
  const last = rows(menu).last();
  const name = ((await last.textContent()) || '').trim();
  expect(name).not.toMatch(/Opus\s*5\.5/);
  await last.click();
  await expect(page.getByRole('menu')).toHaveCount(0);

  // reopened: that row is the one checked, highlighted and scrolled into view; the search field keeps the focus
  menu = await openCustom(page);
  const scroll = await page.evaluate(() => window.scrollY);
  const row = checked(menu);
  await expect(row).toHaveCount(1);
  await expect(row).toContainText(name);
  await highlighted(row);
  await inView(page, row);
  expect(await menu.locator('[class*="mode-scroll"]').evaluate((el) => el.scrollTop)).toBeGreaterThan(0);
  expect(await page.evaluate(() => window.scrollY)).toBe(scroll);
  await expect(menu.getByRole('searchbox')).toBeFocused();
  await expect(auto).toHaveAttribute('aria-checked', 'false');

  // its effort changed in its card: the row's text follows at once
  await row.hover();
  const efforts = page.getByRole('radiogroup', { name: /^Effort for / });
  await expect(efforts).toBeVisible();
  const other = efforts.getByRole('radio', { checked: false }).first();
  const level = ((await other.textContent()) || '').trim();
  await other.click();
  await expect(row).toContainText(`· ${level}`);
  await expect(checked(menu)).toHaveCount(1);
  await page.mouse.move(5, 5);
  await page.screenshot({ path: join(SHOTS, 'models-chat-allmodels.png') });

  // "Agent selects": Opus 5.5 at Medium, and then the Opus 5.5 row has the tick, not "Agent selects"
  await auto.click();
  await expect(page.getByRole('menu')).toHaveCount(0);
  menu = await openCustom(page);
  await expect(checked(menu)).toHaveCount(1);
  await expect(checked(menu)).toHaveText(/^Opus\s*5\.5\s*· Medium/);
  await expect(menu.getByRole('menuitemradio', { name: /^Agent selects/ })).toHaveAttribute('aria-checked', 'false');
  await page.keyboard.press('Escape');
  expect(problems.filter((p) => !p.includes('/api/agent/status'))).toEqual([]);
});

/** "Let the agent choose every model" is whole inside the menu's visible part (its scrolling box), the menu is whole on
 * screen, and the button is what a click at its place reaches. */
async function clearInSight(page: Page, menu: Locator) {
  const clear = menu.getByRole('button', { name: 'Let the agent choose every model' });
  await expect(clear).toBeVisible();
  const view = page.viewportSize()!;
  const pop = (await menu.boundingBox())!;
  expect(pop.y, 'menu top').toBeGreaterThanOrEqual(0);
  expect(pop.y + pop.height, 'menu bottom').toBeLessThanOrEqual(view.height);
  const at = await clear.evaluate((el) => {
    const r = el.getBoundingClientRect();
    const box = el.closest('[class*="mode-scroll"]')!.getBoundingClientRect();
    const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    return { top: r.top, bottom: r.bottom, boxTop: box.top, boxBottom: box.bottom, hit: !!hit && el.contains(hit) };
  });
  expect(at.top, 'button top in the menu').toBeGreaterThanOrEqual(at.boxTop - 0.5);
  expect(at.bottom, 'button bottom in the menu').toBeLessThanOrEqual(at.boxBottom + 0.5);
  expect(at.hit, 'nothing covers the button').toBe(true);
  await clear.click({ trial: true });
  return clear;
}

for (const [size, viewport] of Object.entries({
  wide: { width: 1366, height: 768 },
  phone: { width: 390, height: 844 },
})) {
  test(`Image tab at ${size} width: "Agent selects" highlighted with nothing chosen, then one model at a time; "Let the agent choose" in sight`, async ({
    page,
  }) => {
    const problems = watch(page);
    await page.setViewportSize(viewport);
    await page.emulateMedia({ colorScheme: 'light', reducedMotion: 'reduce' });
    await openAgent(page, `Models image ticks ${size}`);
    const menu = await openCustom(page);
    await menu.getByRole('tab', { name: 'Image' }).click();
    const auto = menu.getByRole('menuitemradio', { name: /^Agent selects/ });
    await expect(auto).toHaveAttribute('aria-checked', 'true');
    await highlighted(auto);

    // Changed on purpose in Task 33: one model at a time. Ideogram replaces Flux.
    await menu.getByRole('menuitemradio', { name: /Flux/ }).click();
    await menu.getByRole('menuitemradio', { name: /Ideogram/ }).click();
    await expect(auto).toHaveAttribute('aria-checked', 'false');
    const ticked = menu.locator('[class*="pin-list"] [role="menuitemradio"][aria-checked="true"]');
    await expect(ticked).toHaveCount(1);
    await expect(ticked).toContainText('Ideogram');
    await highlighted(ticked);
    await expect(menu.getByRole('tab', { name: 'Image, Ideogram 3 chosen' })).toBeVisible();
    // an unchosen row has no fill of its own
    const plain = menu.getByRole('menuitemradio', { name: /Seedream/ });
    await expect(plain).toHaveAttribute('aria-checked', 'false');
    expect(await plain.evaluate((el) => getComputedStyle(el).backgroundColor)).toBe('rgba(0, 0, 0, 0)');
    await page.mouse.move(5, 5);
    await clearInSight(page, menu);
    if (size === 'wide') await page.screenshot({ path: join(SHOTS, 'models-image-one.png') });
    else await page.screenshot({ path: join(SHOTS, 'models-image-one-phone.png') });

    // reopened: the chosen row is scrolled to, and the button is still in sight; it clears the choices
    await page.keyboard.press('Escape');
    const again = await openCustom(page);
    await again.getByRole('tab', { name: /^Image/ }).click();
    await expect(again.locator('[class*="pin-list"] [role="menuitemradio"][aria-checked="true"]')).toContainText(
      'Ideogram',
    );
    await clearInSight(page, again);
    await again.getByRole('button', { name: 'Let the agent choose every model' }).click();
    await expect(page.getByRole('menu')).toHaveCount(0);
    await expect(page.getByRole('button', { name: /mode: .*the agent chooses the rest$/ })).toBeVisible();
    expect(problems.filter((p) => !p.includes('/api/agent/status'))).toEqual([]);
  });
}
