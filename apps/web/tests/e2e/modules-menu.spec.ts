// The Modules list in the menu under the logo (a project's canvas; Task 29: the logo is that menu's button): it stays open while the pointer goes to it, straight
// across the gap or diagonally over the rows below Modules, and closes when it should. Real pointer steps
// (mouse.move with steps), not hover() alone: a jump would miss the gap between the row and the list.
// Set TASK22_SHOTS to a folder to also keep screenshots and a recording of the diagonal move.

import { expect, test, type Locator, type Page } from '@playwright/test';
import fs from 'node:fs';
import path from 'node:path';
import { project } from './seed';
import { signIn } from './signin';
import { watch } from './watch';

const SHOTS = process.env.TASK22_SHOTS || '';
const shot = async (page: Page, name: string) => {
  if (SHOTS) await page.screenshot({ path: path.join(SHOTS, name) });
};

/** For the screenshots only: a dot where the pointer is (a headless browser draws none). It takes no pointer events. */
const drawPointer = () => {
  window.addEventListener(
    'pointermove',
    (e) => {
      let dot = document.getElementById('t22-pointer');
      if (!dot) {
        dot = document.createElement('div');
        dot.id = 't22-pointer';
        dot.style.cssText =
          'position:fixed;z-index:2147483647;width:14px;height:14px;margin:-7px 0 0 -7px;border-radius:50%;' +
          'background:rgba(255,40,40,.85);box-shadow:0 0 0 2px #fff;pointer-events:none';
        document.body.appendChild(dot);
      }
      dot.style.left = e.clientX + 'px';
      dot.style.top = e.clientY + 'px';
    },
    true,
  );
};

type Place = { top: { id: number; ref: string }; modules: { id: number; ref: string; name: string }[] };
let small: Place;
let big: Place;

async function makePlace(page: Page, name: string, count: number): Promise<Place> {
  const top = await project(page, `${name} ${Date.now()}`);
  const modules = [];
  for (let i = 1; i <= count; i++) {
    const made = await page.request.post('/api/projects', { data: { name: `${name} part ${i}`, parent_id: top.id } });
    expect(made.ok(), await made.text()).toBe(true);
    modules.push({ ...((await made.json()) as { id: number; ref: string }), name: `${name} part ${i}` });
  }
  return { top, modules };
}

test.beforeAll(async ({ browser }) => {
  const page = await browser.newPage();
  await signIn(page);
  small = await makePlace(page, 'Menu small', 3);
  big = await makePlace(page, 'Menu big', 29); // with the project's own canvas: 30 modules
  await page.context().close();
});

const canvasOf = (p: Place, i = 0) => `/canvas/${p.top.ref}/module/${p.modules[i].ref}`;
const modulesRow = (page: Page) => page.getByRole('menuitem', { name: 'Modules', exact: true });
const modulesList = (page: Page) => page.getByRole('menu', { name: 'Modules', exact: true });

async function box(l: Locator) {
  const b = await l.boundingBox();
  expect(b).not.toBeNull();
  return b!;
}

/** Opens the canvas of a module and the menu under the logo. */
async function openMenu(page: Page, p: Place = small) {
  if (SHOTS) await page.addInitScript(drawPointer);
  await signIn(page);
  await page.goto(canvasOf(p));
  await page.getByRole('button', { name: 'Open the menu' }).click();
  await expect(modulesRow(page)).toBeVisible({ timeout: 20_000 });
}

/** Moves the pointer in steps of about 2px, so no strip on the way is skipped. */
async function glide(page: Page, from: { x: number; y: number }, to: { x: number; y: number }) {
  const steps = Math.max(2, Math.ceil(Math.hypot(to.x - from.x, to.y - from.y) / 2));
  await page.mouse.move(to.x, to.y, { steps });
  return to;
}

/** Puts the pointer on the Modules row (from the left of the menu) and waits for its list. */
async function onRow(page: Page) {
  const row = await box(modulesRow(page));
  const at = { x: row.x + 20, y: row.y + row.height / 2 };
  await page.mouse.move(at.x, at.y - 60);
  await glide(page, { x: at.x, y: at.y - 60 }, at);
  await expect(modulesList(page)).toBeVisible();
  return { row, at };
}

test.describe('at 1280x720', () => {
  test.use({ viewport: { width: 1280, height: 720 } });

  test('row to the list straight across, slowly: the list stays and the module clicked opens', async ({ page }) => {
    const problems = watch(page);
    await openMenu(page);
    const { at } = await onRow(page);
    const first = modulesList(page).getByRole('menuitemradio').first(); // the project's own canvas
    const target = await box(first);
    const end = { x: target.x + 40, y: at.y };
    // across the 8px between the row and the list, a few px at a time, checking on the way
    let now = at;
    while (now.x < end.x) {
      now = await glide(page, now, { x: Math.min(end.x, now.x + 12), y: at.y });
      try {
        await expect(modulesList(page), `list gone with the pointer at x=${now.x}`).toBeVisible({ timeout: 200 });
      } catch (fault) {
        await shot(page, 'before-straight.png'); // the proof of the fault, on the old code
        throw fault;
      }
    }
    await shot(page, 'after-straight.png');
    await page.mouse.down();
    await page.mouse.up();
    await expect(page).toHaveURL(new RegExp(`/canvas/${small.top.ref}$`));
    expect(problems).toEqual([]);
  });

  test('row to the last module and to New module diagonally, across Module analytics: the list stays', async ({
    page,
  }) => {
    const problems = watch(page);
    await openMenu(page);
    const analytics = await box(page.getByRole('menuitem', { name: 'Module analytics' }));
    for (const name of [small.modules[2].name, 'New module']) {
      const { row } = await onRow(page);
      const start = { x: row.x + row.width - 24, y: row.y + row.height / 2 };
      await glide(page, { x: row.x + 20, y: start.y }, start);
      const role = name === 'New module' ? ('menuitem' as const) : ('menuitemradio' as const);
      const target = await box(modulesList(page).getByRole(role, { name }));
      const end = { x: target.x + 30, y: target.y + target.height / 2 };
      // halfway the line is over Module analytics: check the pointer passes over it
      const midY = analytics.y + analytics.height / 2;
      const t = (midY - start.y) / (end.y - start.y);
      const mid = { x: start.x + (end.x - start.x) * t, y: midY };
      expect(mid.x).toBeLessThan(analytics.x + analytics.width);
      await glide(page, start, mid);
      await expect(modulesList(page)).toBeVisible({ timeout: 200 });
      if (name === 'New module') await shot(page, 'after-diagonal.png');
      await glide(page, mid, end);
      await expect(modulesList(page)).toBeVisible();
      await expect(modulesList(page).getByRole(role, { name })).toBeVisible();
      // back to the menu's left side for the next round
      await glide(page, end, { x: row.x + 20, y: row.y - 40 });
    }
    expect(problems).toEqual([]);
  });

  test('it closes when the pointer rests on another row or leaves the menu', async ({ page }) => {
    await openMenu(page);
    let { at } = await onRow(page);
    const collaborators = await box(page.getByRole('menuitem', { name: 'Manage collaborators' }));
    await glide(page, at, { x: at.x, y: collaborators.y + collaborators.height / 2 });
    await expect(modulesList(page)).toBeHidden({ timeout: 2_000 });

    ({ at } = await onRow(page));
    await glide(page, at, { x: 1000, y: 650 }); // out over the canvas
    await expect(modulesList(page)).toBeHidden({ timeout: 2_000 });
    await expect(page.getByRole('menu', { name: 'Project' })).toBeVisible(); // the logo menu itself stays
  });

  test('a mouse click on Modules leaves the list open', async ({ page }) => {
    await openMenu(page);
    const { at } = await onRow(page);
    await page.mouse.down();
    await page.mouse.up();
    await expect(modulesList(page)).toBeVisible();
    await page.waitForTimeout(400);
    await expect(modulesList(page)).toBeVisible();
    expect(at.y).toBeGreaterThan(0);
  });

  test('Enter, ArrowRight, ArrowLeft and Escape, and where the focus is', async ({ page }) => {
    await openMenu(page);
    await page.mouse.move(1000, 650);
    await modulesRow(page).focus();
    await page.keyboard.press('Enter');
    await expect(modulesList(page)).toBeVisible();
    await expect(modulesRow(page)).toHaveAttribute('aria-expanded', 'true');
    await page.keyboard.press('Enter');
    await expect(modulesList(page)).toBeHidden();
    await expect(modulesRow(page)).toBeFocused();

    await page.keyboard.press('ArrowRight');
    await expect(modulesList(page)).toBeVisible();
    await expect(modulesList(page).getByRole('menuitemradio').first()).toBeFocused();
    await page.keyboard.press('ArrowLeft');
    await expect(modulesList(page)).toBeHidden();
    await expect(modulesRow(page)).toBeFocused();

    await page.keyboard.press('ArrowRight');
    await expect(modulesList(page)).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(page.getByRole('menu', { name: 'Project' })).toBeHidden();
    await expect(page.getByRole('button', { name: 'Open the menu' })).toBeFocused();
    // opened again, the menu starts with the list closed
    await page.getByRole('button', { name: 'Open the menu' }).click();
    await expect(modulesRow(page)).toBeVisible();
    await expect(modulesList(page)).toBeHidden();
  });

  test('a key that opens the list calls off a close still waiting from the pointer leaving', async ({ page }) => {
    await openMenu(page);
    const { at } = await onRow(page);
    const collaborators = await box(page.getByRole('menuitem', { name: 'Manage collaborators' }));
    await page.mouse.move(at.x, collaborators.y + collaborators.height / 2, { steps: 2 }); // left: closes in 300 ms
    await modulesRow(page).focus();
    await page.keyboard.press('ArrowRight'); // within the 300 ms
    await page.waitForTimeout(600);
    await expect(modulesList(page)).toBeVisible();
    await expect(modulesList(page).getByRole('menuitemradio').first()).toBeFocused();
  });

  test('Enter toggles the list after a mouse press that was let go off the row', async ({ page }) => {
    await openMenu(page);
    const { at } = await onRow(page);
    await page.mouse.down(); // pressed on the row ...
    const first = await box(modulesList(page).getByRole('menuitemradio').first());
    await glide(page, at, { x: first.x + 40, y: at.y });
    const last = await box(modulesList(page).getByRole('menuitemradio').last());
    await page.mouse.move(last.x + 40, last.y + last.height / 2, { steps: 5 });
    await page.mouse.up(); // ... and let go over the list: no click on the row
    await expect(modulesList(page)).toBeVisible();
    await modulesRow(page).focus();
    await page.keyboard.press('Enter');
    await expect(modulesList(page)).toBeHidden();
    await page.keyboard.press('Enter');
    await expect(modulesList(page)).toBeVisible();
  });

  test('the list stays on screen when the window gets shorter while it is open', async ({ page }) => {
    await openMenu(page, big);
    const { at } = await onRow(page);
    const first = await box(modulesList(page).getByRole('menuitemradio').first());
    await glide(page, at, { x: first.x + 40, y: at.y });
    for (const height of [400, 260]) {
      await page.setViewportSize({ width: 1280, height });
      await expect(modulesList(page)).toBeVisible();
      await expect
        .poll(async () => {
          const b = await box(modulesList(page));
          return b.y >= 0 && b.y + b.height <= height && b.height >= 100;
        })
        .toBe(true);
    }
    await page.mouse.wheel(0, 3000);
    const last = modulesList(page).getByRole('menuitemradio', { name: big.modules[28].name });
    await expect(last).toBeInViewport();
  });

  test('the logo menu opened again starts with the list closed (after a click outside)', async ({ page }) => {
    await openMenu(page);
    await onRow(page);
    await page.mouse.move(1000, 650, { steps: 5 });
    await page.mouse.click(1000, 650);
    await expect(page.getByRole('menu', { name: 'Project' })).toBeHidden();
    await page.mouse.move(400, 400);
    await page.getByRole('button', { name: 'Open the menu' }).click();
    await expect(modulesRow(page)).toBeVisible();
    await expect(modulesList(page)).toBeHidden();
  });

  test('30 modules: the list stays in the window, scrolls, and the last one can be reached', async ({ page }) => {
    await openMenu(page, big);
    const { at } = await onRow(page);
    const list = modulesList(page);
    const first = await box(list.getByRole('menuitemradio').first());
    const inside = await glide(page, at, { x: first.x + 40, y: at.y });
    const shown = await box(list);
    expect(shown.y + shown.height).toBeLessThanOrEqual(720);
    await page.mouse.wheel(0, 2000);
    await page.waitForTimeout(400);
    await expect(list).toBeVisible();
    const last = list.getByRole('menuitemradio', { name: big.modules[28].name });
    await expect(last).toBeInViewport();
    const b = await box(last);
    expect(b.y + b.height).toBeLessThanOrEqual(720);
    await glide(page, inside, { x: b.x + 40, y: b.y + b.height / 2 });
    await shot(page, 'after-30-modules.png');
    await page.mouse.down();
    await page.mouse.up();
    await expect(page).toHaveURL(new RegExp(`/canvas/${big.top.ref}/module/${big.modules[28].ref}$`));
  });
});

test('touch: a tap opens the list and a second tap closes it', async ({ browser }) => {
  const context = await browser.newContext({ hasTouch: true, viewport: { width: 1280, height: 720 } });
  const page = await context.newPage();
  await openMenu(page);
  await modulesRow(page).tap();
  await expect(modulesList(page)).toBeVisible();
  await page.waitForTimeout(400);
  await expect(modulesList(page)).toBeVisible();
  await modulesRow(page).tap();
  await expect(modulesList(page)).toBeHidden();
  await context.close();
});

test('860px and narrower: the list opens inside the menu, as before', async ({ page }) => {
  await page.setViewportSize({ width: 800, height: 720 });
  await openMenu(page);
  await modulesRow(page).click();
  const list = modulesList(page);
  await expect(list).toBeVisible();
  expect(await list.evaluate((el) => getComputedStyle(el).position)).toBe('static');
  const menu = await box(page.getByRole('menu', { name: 'Project' }));
  const b = await box(list);
  expect(b.x).toBeGreaterThanOrEqual(menu.x);
  expect(b.x + b.width).toBeLessThanOrEqual(menu.x + menu.width);
  await list.getByRole('menuitemradio', { name: small.modules[1].name }).click();
  await expect(page).toHaveURL(new RegExp(`/module/${small.modules[1].ref}$`));
});

test('a recording of the diagonal move', async ({ browser }) => {
  test.skip(!SHOTS, 'only when TASK22_SHOTS names a folder');
  const dir = path.join(SHOTS, 'video');
  const context = await browser.newContext({
    viewport: { width: 1280, height: 720 },
    recordVideo: { dir, size: { width: 1280, height: 720 } },
  });
  const page = await context.newPage();
  await openMenu(page);
  const { row } = await onRow(page);
  const start = await glide(
    page,
    { x: row.x + 20, y: row.y + row.height / 2 },
    {
      x: row.x + row.width - 24,
      y: row.y + row.height / 2,
    },
  );
  const target = await box(modulesList(page).getByRole('menuitem', { name: 'New module' }));
  for (let i = 1; i <= 40; i++) {
    const t = i / 40;
    await page.mouse.move(start.x + (target.x + 30 - start.x) * t, start.y + (target.y + 19 - start.y) * t);
    await page.waitForTimeout(15);
  }
  await expect(modulesList(page)).toBeVisible();
  await page.waitForTimeout(800);
  const video = page.video();
  await context.close();
  if (video) fs.copyFileSync(await video.path(), path.join(SHOTS, 'diagonal.webm'));
});

// Task 29, Fix 1: the logo opens the project's menu (Home first, Modules in it); the module's name in the bar opens a
// list of its own, named apart ("Switch module"), with only the modules. The two never show at once.
test("the logo's menu holds Modules; the module's name opens only Switch module", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 720 });
  await openMenu(page);
  const logo = page.getByRole('banner').getByRole('button', { name: 'Open the menu' });
  await expect(logo.locator('img')).toHaveCount(1);
  await expect(page.getByRole('menu', { name: 'Project' }).getByRole('menuitem').first()).toHaveText('Home');
  await onRow(page);
  await expect(page.getByRole('menu', { name: 'Switch module' })).toBeHidden();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('menu', { name: 'Project' })).toBeHidden();
  await page
    .getByRole('banner')
    .getByRole('button', { name: /^Switch module/ })
    .click();
  const quick = page.getByRole('menu', { name: 'Switch module', exact: true });
  await expect(quick).toBeVisible();
  await expect(modulesList(page)).toHaveCount(0);
  await expect(quick.getByRole('menuitemradio')).toHaveCount(small.modules.length + 1);
  await expect(quick.getByRole('menuitem', { name: 'Modules', exact: true })).toHaveCount(0);
  await quick.getByRole('menuitemradio', { name: small.modules[2].name }).click();
  await expect(page).toHaveURL(new RegExp(`/module/${small.modules[2].ref}$`));
});
