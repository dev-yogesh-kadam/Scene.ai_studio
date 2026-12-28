// A project's page (Task 29, Fix 2): it fills the window exactly under the top bar, and only the column under the
// pointer scrolls (details, modules, Scene Director), stopping at its end. The window itself never scrolls over 820px,
// so nothing lifts under the bar; on a phone the page has one scroll and the Scene Director panel does not move it.
// A real wheel, at 1920x950, 1280x720, 1000px and 390px; a long Director chat is answered here (no model is asked).

import { expect, test, type Page } from '@playwright/test';
import { project } from './seed';
import { signIn } from './signin';

type Place = { id: number; ref: string };

const CHAT = Array.from({ length: 28 }, (_, i) => ({
  question: `Question ${i + 1}: how is the opening going?`,
  reply: `Answer ${i + 1}. The modules are planned, the shots are lit for dusk, and the music waits for the cut.`,
  cost: 0,
}));

/** The page itself: the left column, the modules and the Scene Director side by side. */
const studio = (page: Page) => page.locator('main aside').first().locator('xpath=..');

const where = async (page: Page, selector: string) =>
  page
    .locator(selector)
    .first()
    .evaluate((el) => Math.round(el.getBoundingClientRect().top));

async function open(page: Page, top: Place, width: number, height: number) {
  await page.setViewportSize({ width, height });
  await page.goto(`/project/${top.ref}`);
  // the left column is hidden while the Director's panel is open under 1220px: found by its place, not its role
  await expect(page.locator('main aside button', { hasText: 'Delete project' })).toBeAttached({ timeout: 20_000 });
  await page.waitForTimeout(500); // the page's entrance
}

/** Wheel well past the end of whatever is under (x, y). */
async function wheelAt(page: Page, x: number, y: number, times = 14) {
  await page.mouse.move(x, y);
  for (let i = 0; i < times; i++) await page.mouse.wheel(0, 700);
  await page.waitForTimeout(250);
}

const fits = (page: Page) =>
  page.evaluate(() => ({
    scrollY: window.scrollY,
    tall: document.documentElement.scrollHeight - window.innerHeight,
    wide: document.documentElement.scrollWidth - document.documentElement.clientWidth,
  }));

/** Over 820px: each column scrolls by itself to its end, and nothing else moves. */
async function columns(page: Page, width: number, height: number, top: Place, modules: number) {
  await open(page, top, width, height);
  const bar = await where(page, 'header');
  const panel = page.getByRole('complementary', { name: 'Scene Director' });
  const panelOpen = await panel.isVisible();
  const composer = panelOpen ? await panel.getByRole('textbox').boundingBox() : null;
  const side = page.locator('main aside').first();
  const sideShown = await side.isVisible();
  const sideTop = sideShown ? await side.evaluate((el) => Math.round(el.getBoundingClientRect().top)) : 0;
  const barBottom = await page
    .locator('header')
    .first()
    .evaluate((el) => Math.round(el.getBoundingClientRect().bottom));
  if (sideShown) {
    const box = (await side.boundingBox())!;
    await wheelAt(page, box.x + box.width / 2, box.y + box.height / 2);
    await expect(page.getByRole('button', { name: 'Delete project' })).toBeInViewport({ ratio: 1 });
  }
  const main = studio(page).locator(':scope > div').first();
  const mb = (await main.boundingBox())!;
  await wheelAt(page, mb.x + mb.width / 2, mb.y + Math.min(mb.height, height) / 2);
  if (modules) await expect(page.getByText(`Scene part ${modules}`, { exact: true })).toBeInViewport();
  if (panelOpen) {
    const pb = (await panel.boundingBox())!;
    await wheelAt(page, pb.x + pb.width / 2, pb.y + pb.height / 3);
  }
  expect((await fits(page)).scrollY, 'the window did not scroll').toBe(0);
  expect(await where(page, 'header')).toBe(bar);
  if (sideShown) expect(await side.evaluate((el) => Math.round(el.getBoundingClientRect().top))).toBe(sideTop);
  if (composer) {
    const after = (await panel.getByRole('textbox').boundingBox())!;
    expect(Math.round(after.y)).toBe(Math.round(composer.y));
    expect(after.y + after.height).toBeLessThanOrEqual(height);
  }
  // the page starts right under the bar and ends at the window's foot: no empty strip, nothing to scroll
  const pageBox = (await studio(page).boundingBox())!;
  expect(Math.abs(pageBox.y - barBottom), 'the page starts under the bar').toBeLessThanOrEqual(1);
  expect(Math.round(pageBox.y + pageBox.height), 'the page ends at the window').toBe(height);
  expect(await fits(page)).toEqual({ scrollY: 0, tall: 0, wide: 0 });
}

test.describe('the project page does not lift when a column is scrolled to its end', () => {
  let full: Place;
  let one: Place;
  let empty: Place;
  test.beforeAll(async ({ browser }) => {
    const page = await browser.newPage();
    await signIn(page);
    full = await project(page, `Scroll full ${Date.now()}`);
    for (let i = 1; i <= 16; i++) {
      const made = await page.request.post('/api/projects', { data: { name: `Scene part ${i}`, parent_id: full.id } });
      expect(made.ok(), await made.text()).toBe(true);
    }
    one = await project(page, `Scroll one ${Date.now()}`);
    await page.request.post('/api/projects', { data: { name: 'Scene part 1', parent_id: one.id } });
    empty = await project(page, `Scroll empty ${Date.now()}`);
    await page.close();
  });

  for (const [width, height] of [
    [1920, 950],
    [1280, 720],
    [1000, 720],
  ] as const) {
    test(`${width}x${height}: many modules and a long Director chat`, async ({ page }) => {
      await signIn(page);
      await page.route(`**/api/director/${full.id}`, (route) =>
        route.fulfill({
          json: { run: { id: 'r1', status: 'done', modules: [], chat: CHAT }, assets: [], history: [] },
        }),
      );
      await columns(page, width, height, full, 16);
      // the panel closed: the modules take its place, and still nothing lifts
      await page.getByRole('button', { name: 'Close Director' }).click();
      await columns(page, width, height, full, 16);
    });
  }

  test('one module, and an empty project, at 1280x720', async ({ page }) => {
    await signIn(page);
    await page.route(/\/api\/director\/\d+$/, (route) =>
      route.fulfill({ json: { run: null, assets: [], history: [] } }),
    );
    await columns(page, 1280, 720, one, 1);
    await columns(page, 1280, 720, empty, 0);
  });

  for (const width of [390, 820])
    test(`${width}px: one scroll for the page, and the Director panel does not move it`, async ({ page }) => {
      await signIn(page);
      await page.route(`**/api/director/${full.id}`, (route) =>
        route.fulfill({
          json: { run: { id: 'r1', status: 'done', modules: [], chat: CHAT }, assets: [], history: [] },
        }),
      );
      await open(page, full, width, 844);
      expect((await fits(page)).wide).toBe(0);
      const panel = page.getByRole('complementary', { name: 'Scene Director' });
      await expect(panel).toBeVisible();
      // the panel starts under the bar and ends at the window's foot, its message box in view
      const barBottom = await page
        .locator('header')
        .first()
        .evaluate((el) => Math.round(el.getBoundingClientRect().bottom));
      const pb = (await panel.boundingBox())!;
      expect(Math.round(pb.y)).toBeGreaterThanOrEqual(barBottom - 1);
      expect(Math.round(pb.y + pb.height)).toBeLessThanOrEqual(844);
      await expect(panel.getByRole('textbox')).toBeInViewport({ ratio: 1 });
      // the wheel over its messages, its title row and its message box: the page behind stays
      await wheelAt(page, pb.x + pb.width / 2, pb.y + pb.height / 3);
      expect((await fits(page)).scrollY, 'over the messages: the page behind the panel stays').toBe(0);
      const head = (await panel.getByText('Scene Director').first().boundingBox())!;
      await wheelAt(page, head.x + head.width / 2, head.y + head.height / 2);
      expect((await fits(page)).scrollY, 'over the title row: the page behind the panel stays').toBe(0);
      const box = (await panel.getByRole('textbox').boundingBox())!;
      await wheelAt(page, box.x + box.width / 2, box.y + box.height + 12);
      expect((await fits(page)).scrollY, 'over the message box: the page behind the panel stays').toBe(0);
      // closed: the page has one scroll, and it reaches the last module
      await panel.getByRole('button', { name: 'Close Director' }).click();
      const last = page.getByText('Scene part 16', { exact: true });
      await last.scrollIntoViewIfNeeded();
      await expect(last).toBeInViewport();
      expect((await fits(page)).scrollY).toBeGreaterThan(0);
      // inside the page nothing else scrolls by itself: the modules' column is as tall as its content
      const inner = await studio(page)
        .locator(':scope > div')
        .first()
        .evaluate((el) => el.scrollHeight - el.clientHeight);
      expect(inner).toBeLessThanOrEqual(1);
      expect((await fits(page)).wide).toBe(0);
    });
});
