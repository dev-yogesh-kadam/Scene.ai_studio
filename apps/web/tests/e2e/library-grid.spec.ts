// Task 48A: a Library that stays light. Only the rows near the view are in the page (2,000 items scrolled to the end:
// the cards in the page stay under a limit, and memory does not climb with the pages); Back from the viewer and from
// another page lands on the same card, with the same filter and words; a new item on top moves nothing one is looking
// at; Tab goes on to cards not drawn yet; the three card sizes are kept per person (pictures of each, dark and light,
// at 1920 and 1280 px wide, in test-results/library-sizes).

import { spawnSync } from 'node:child_process';
import { mkdirSync, readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { expect, test, type Browser, type Page } from '@playwright/test';
import { REPO } from '../support/studio.mjs';
import { runSql } from './db';

const ADDRESS = { 'cf-connecting-ip': `203.0.113.${1 + Math.floor(Math.random() * 250)}` };
test.use({ extraHTTPHeaders: ADDRESS });

const HERE = dirname(fileURLToPath(import.meta.url));
const SHOTS = join(HERE, '..', '..', 'test-results', 'library-sizes');
const PNG = readFileSync(join(HERE, 'fixtures', 'shape-4x3.png'));
const MOST_CARDS = 200; // the cards in the page at any time, at 1280 x 800 with Normal cards (about 4 columns)

/** A person of their own (their Library holds only what a test puts there), signed in on a page of their own. */
async function person(browser: Browser, name: string) {
  const page = await (await browser.newContext({ extraHTTPHeaders: ADDRESS })).newPage();
  const account = {
    email: `grid-${Date.now()}-${Math.random().toString(36).slice(2, 6)}@local.test`,
    name,
    password: 'Grid-person-2026-pass',
  };
  const made = await page.request.post('/api/auth/register', { data: account });
  expect(made.ok(), await made.text()).toBe(true);
  return page;
}

async function upload(page: Page, name: string, buffer: Buffer = PNG, mimeType = 'image/png') {
  const up = await page.request.post('/api/library/upload', { multipart: { file: { name, mimeType, buffer } } });
  expect(up.ok(), await up.text()).toBe(true);
  return ((await up.json()) as { id: number }).id;
}

/** `count` more items like this one ("<name> 1" … each a second older), straight in the throwaway database: the
 *  upload route allows 60 in ten minutes. */
function copies(itemId: number, count: number, name: string) {
  runSql(
    `DO $do$ DECLARE cols text; picked text; BEGIN
       SELECT string_agg(quote_ident(column_name), ','), string_agg('g.' || quote_ident(column_name), ',')
         INTO cols, picked FROM information_schema.columns
        WHERE table_schema = current_schema() AND table_name = 'generations' AND is_generated = 'NEVER'
          AND is_identity = 'NO' AND coalesce(column_default, '') NOT LIKE 'nextval%%'
          AND column_name NOT IN ('id', 'name', 'created');
       EXECUTE format('INSERT INTO generations (%%s, name, created) SELECT %%s, %%L || '' '' || n, g.created - make_interval(secs => n) '
                      'FROM generations g, generate_series(1, %%s) n WHERE g.id = %%s', cols, picked, '${name.replace(/'/g, '')}', ${count | 0}, ${itemId | 0});
     END $do$`,
  );
}

const feed = (page: Page) => page.getByRole('feed', { name: /^Library/ });
const cards = (page: Page) => feed(page).locator(':scope > [role="article"]');

/** Waits a frame or two, for the grid to draw the rows of the new place. */
const settle = (page: Page) =>
  page.evaluate(() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done))));

/** Waits until the view has stopped: the wheel scrolls smoothly, and on a busy PC that goes on well after a fixed wait
 *  (a place measured while it still moves is not the place the grid keeps). The same scroll for 12 frames running. */
const still = (page: Page) =>
  page.evaluate(
    () =>
      new Promise<void>((done) => {
        let last = window.scrollY;
        let same = 0;
        const end = performance.now() + 10_000;
        const look = () => {
          same = window.scrollY === last ? same + 1 : 0;
          last = window.scrollY;
          if (same >= 12 || performance.now() > end) done();
          else requestAnimationFrame(look);
        };
        requestAnimationFrame(look);
      }),
  );

/** The first card wholly in view, and how far below the top of the view it starts. */
const topCard = (page: Page) =>
  page.evaluate(() => {
    const all = [...document.querySelectorAll<HTMLElement>('[role="feed"] > [role="article"]')];
    const seen = all.find((n) => n.getBoundingClientRect().top >= 60); // the first card wholly in view
    return seen ? { name: seen.getAttribute('aria-label'), top: Math.round(seen.getBoundingClientRect().top) } : null;
  });

/** Where a named card is in the view. */
const cardTop = (page: Page, name: string) =>
  page.evaluate(
    (n) =>
      Math.round(
        document.querySelector(`[role="feed"] > [role="article"][aria-label="${n}"]`)?.getBoundingClientRect().top ??
          NaN,
      ),
    name,
  );

const focusedCard = (page: Page) =>
  page.evaluate(() => document.activeElement?.closest('[role="article"]')?.getAttribute('aria-label') ?? null);

test('2,000 items scrolled to the end: the cards in the page stay under a limit, memory does not climb', async ({
  browser,
}) => {
  test.setTimeout(240_000);
  const page = await person(browser, 'Many items');
  copies(await upload(page, 'Many.png'), 1999, 'Many');
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto('/library');
  await expect(cards(page).first()).toBeVisible({ timeout: 20_000 });
  const cdp = await page.context().newCDPSession(page);
  await cdp.send('Performance.enable');
  const measure = async () => {
    await cdp.send('HeapProfiler.collectGarbage');
    const heap = (await cdp.send('Runtime.getHeapUsage')) as { usedSize: number };
    const { metrics } = (await cdp.send('Performance.getMetrics')) as { metrics: { name: string; value: number }[] };
    return { heap: heap.usedSize, nodes: metrics.find((m) => m.name === 'Nodes')?.value ?? 0 };
  };

  let most = 0;
  let early: { heap: number; nodes: number } | null = null;
  for (let step = 0; step < 600; step += 1) {
    await page.mouse.wheel(0, 1600);
    await settle(page);
    most = Math.max(most, await cards(page).count());
    const loaded = await page.evaluate(() => document.querySelector('[role="feed"]')?.getAttribute('aria-label'));
    if (!early && step === 8) early = await measure();
    const atEnd = await page.evaluate(() => window.scrollY + window.innerHeight >= document.body.scrollHeight - 4);
    if (loaded?.includes('2,000 items') && atEnd) break;
    if (atEnd) await page.waitForTimeout(150); // the next page is on its way
  }
  await expect(feed(page)).toHaveAttribute('aria-label', 'Library, 2,000 items');
  await expect(cards(page).last()).toHaveAttribute('aria-label', 'Many 1999');
  await expect(cards(page).last()).toHaveAttribute('aria-posinset', '2000');
  await expect(cards(page).last()).toHaveAttribute('aria-setsize', '2000');
  const end = await measure();
  console.log(
    `cards in the page at most: ${most}; early: ${JSON.stringify(early)}; at the end: ${JSON.stringify(end)}`,
  );
  expect(most).toBeLessThan(MOST_CARDS);
  expect(await cards(page).count()).toBeLessThan(MOST_CARDS);
  // the page's nodes do not grow with the pages scrolled (2,000 cards would be some 60,000); the heap grows only by the
  // items' data kept (about 2 kB each), not by cards
  expect(end.nodes).toBeLessThan(early!.nodes * 1.5);
  expect(end.heap - early!.heap).toBeLessThan(16 * 1024 * 1024);
  // the space of the rows not drawn is kept: the page is as tall as all the rows
  const tall = await page.evaluate(() => {
    const grid = document.querySelector<HTMLElement>('[role="feed"]')!;
    const card = grid.querySelector<HTMLElement>('[role="article"]')!.getBoundingClientRect();
    const style = getComputedStyle(grid);
    const cols = style.gridTemplateColumns.split(' ').length;
    const rows = Math.ceil(2000 / cols);
    return { height: grid.getBoundingClientRect().height, want: rows * (card.height + parseFloat(style.rowGap)) };
  });
  expect(Math.abs(tall.height - tall.want)).toBeLessThan(40);

  // Back to the top: the first cards are drawn again
  await page.evaluate(() => window.scrollTo({ top: 0, behavior: 'instant' }));
  await settle(page);
  await expect(cards(page).first()).toHaveAttribute('aria-label', 'Many');
});

test('Back from the viewer and from another page lands on the same card, with the same filter and words', async ({
  browser,
}) => {
  test.setTimeout(120_000);
  const page = await person(browser, 'Coming back');
  copies(await upload(page, 'Back.png'), 399, 'Back');
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto('/library');
  await expect(cards(page).first()).toBeVisible({ timeout: 20_000 });
  await page.getByRole('button', { name: 'Images', exact: true }).click();
  await page.getByPlaceholder('Search Library…').fill('Back');
  await expect(cards(page).first()).toBeVisible();
  for (let n = 0; n < 6; n += 1) {
    await page.mouse.wheel(0, 1200);
    await settle(page);
    await page.waitForTimeout(100);
  }
  const before = await topCard(page);
  expect(before?.name).toMatch(/^Back \d+$/);
  const name = before!.name!;
  const scrolled = await page.evaluate(() => window.scrollY);
  expect(scrolled).toBeGreaterThan(2000);

  // the viewer: opened from the card, closed with Esc; the card has the focus and nothing moved
  await page.locator(`[role="article"][aria-label="${name}"] [data-picture]`).click();
  const viewer = page.getByRole('dialog', { name: 'Viewer' });
  await expect(viewer).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(viewer).toHaveCount(0);
  await expect.poll(() => focusedCard(page)).toBe(name);
  expect(Math.abs((await cardTop(page, name)) - before!.top)).toBeLessThanOrEqual(2);

  // another page, then Back: the same filter and words, the same card at the same place, with the focus
  await page.goto('/projects');
  await expect(page.getByRole('heading', { name: 'Projects' }).first()).toBeVisible();
  await page.goBack();
  await expect(page.getByPlaceholder('Search Library…')).toHaveValue('Back');
  await expect(page.getByRole('button', { name: 'Images', exact: true })).toHaveAttribute('aria-pressed', 'true');
  await expect.poll(() => cardTop(page, name), { timeout: 10_000 }).toBeGreaterThan(before!.top - 3);
  expect(Math.abs((await cardTop(page, name)) - before!.top)).toBeLessThanOrEqual(2);
  await expect.poll(() => focusedCard(page)).toBe(name);
});

test('Back after scrolling far from the card that had the focus draws only the rows near the view', async ({
  browser,
}) => {
  test.setTimeout(120_000);
  const page = await person(browser, 'Far focus');
  copies(await upload(page, 'Far.png'), 399, 'Far');
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto('/library');
  await expect(cards(page).first()).toBeVisible({ timeout: 20_000 });
  await cards(page).first().focus(); // the first card has the focus, then the wheel takes the view far below it
  for (let n = 0; n < 8; n += 1) {
    await page.mouse.wheel(0, 1200);
    await settle(page);
    await page.waitForTimeout(100);
  }
  // on a busy PC some of the wheel is lost: more of it until the view is far below the focused card
  for (let n = 0; n < 8; n += 1) {
    await still(page);
    const top = await topCard(page);
    const pos = await feed(page).locator(`[aria-label="${top!.name}"]`).getAttribute('aria-posinset');
    if (Number(pos) > 100) break;
    await page.mouse.wheel(0, 1200);
  }
  await still(page);
  await page.waitForTimeout(400); // the view has stopped and the place is kept
  const before = await topCard(page);
  const at = await feed(page).locator(`[aria-label="${before!.name}"]`).getAttribute('aria-posinset');
  expect(Number(at)).toBeGreaterThan(100);
  // from now on, the most cards the Library's page ever had at once
  await page.addInitScript(() => {
    const w = window as unknown as { mostCards: number };
    w.mostCards = 0;
    new MutationObserver(() => {
      w.mostCards = Math.max(w.mostCards, document.querySelectorAll('[role="feed"] > [role="article"]').length);
    }).observe(document, { childList: true, subtree: true });
  });
  await page.goto('/projects');
  await expect(page.getByRole('heading', { name: 'Projects' }).first()).toBeVisible();
  await page.goBack();
  await expect.poll(() => cardTop(page, before!.name!), { timeout: 10_000 }).toBeGreaterThan(before!.top - 3);
  await page.waitForTimeout(300);
  expect(await page.evaluate(() => (window as unknown as { mostCards: number }).mostCards)).toBeLessThan(100);
  expect(await focusedCard(page)).not.toBe('Far'); // far above the view: not focused (that would draw every row)
});

test('a new item on top moves nothing one is looking at', async ({ browser }) => {
  test.setTimeout(120_000);
  const page = await person(browser, 'New on top');
  copies(await upload(page, 'Top.png'), 299, 'Top');
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto('/library');
  await expect(cards(page).first()).toBeVisible({ timeout: 20_000 });
  for (let n = 0; n < 4; n += 1) {
    await page.mouse.wheel(0, 1200);
    await settle(page);
  }
  await still(page);
  await page.waitForTimeout(300);
  const before = await topCard(page);
  const told = page.waitForRequest((r) => new URL(r.url()).pathname === '/api/library/items');
  for (let n = 1; n <= 5; n += 1) await upload(page, `Fresh ${n}.png`); // more than a row: the rows below all move
  await told;
  await expect(page.locator('[role="feed"] > [role="article"][aria-label="Fresh 5"]')).toHaveCount(0); // above
  await page.waitForTimeout(800);
  await settle(page);
  // the card on top of the view is where it was (the grid scrolled by the rows put above it)
  expect(Math.abs((await cardTop(page, before!.name!)) - before!.top)).toBeLessThanOrEqual(2);
  await page.evaluate(() => window.scrollTo({ top: 0, behavior: 'instant' }));
  await settle(page);
  await expect(cards(page).first()).toHaveAttribute('aria-label', 'Fresh 5');
});

test('new items on top while the viewer is open: closed, the card is where it was', async ({ browser }) => {
  test.setTimeout(120_000);
  const page = await person(browser, 'New while open');
  copies(await upload(page, 'Open.png'), 299, 'Open');
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto('/library');
  await expect(cards(page).first()).toBeVisible({ timeout: 20_000 });
  for (let n = 0; n < 4; n += 1) {
    await page.mouse.wheel(0, 1200);
    await settle(page);
  }
  await still(page);
  await page.waitForTimeout(300);
  const before = await topCard(page);
  await page.locator(`[role="article"][aria-label="${before!.name}"] [data-picture]`).click();
  const viewer = page.getByRole('dialog', { name: 'Viewer' });
  await expect(viewer).toBeVisible();
  const told = page.waitForRequest((r) => new URL(r.url()).pathname === '/api/library/items');
  for (let n = 1; n <= 5; n += 1) await upload(page, `Fresh ${n}.png`); // more than a row
  await told;
  await page.waitForTimeout(800);
  await page.keyboard.press('Escape');
  await expect(viewer).toHaveCount(0);
  await still(page);
  expect(Math.abs((await cardTop(page, before!.name!)) - before!.top)).toBeLessThanOrEqual(2);
  await expect.poll(() => focusedCard(page)).toBe(before!.name);
});

test('Tab goes on to cards not drawn yet', async ({ browser }) => {
  test.setTimeout(120_000);
  const page = await person(browser, 'Keyboard');
  copies(await upload(page, 'Key.png'), 299, 'Key');
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto('/library');
  await expect(cards(page).first()).toBeVisible({ timeout: 20_000 });
  const last = Number(await cards(page).last().getAttribute('aria-posinset'));
  expect(last).toBeLessThan(300);
  // the last stop of the last card drawn, then Tab: the next card is drawn and has the focus
  await page.evaluate(() => {
    const all = document.querySelectorAll<HTMLElement>('[role="feed"] > [role="article"]');
    const stops = all[all.length - 1].querySelectorAll<HTMLElement>('a[href], button:not([disabled])');
    stops[stops.length - 1].focus();
  });
  await page.keyboard.press('Tab');
  await expect
    .poll(() => page.evaluate(() => document.activeElement?.closest('[role="article"]')?.getAttribute('aria-posinset')))
    .toBe(String(last + 1));
  // Shift+Tab from a card back to the one before, from the top of a list scrolled far down
  await page.keyboard.press('Shift+Tab');
  await expect
    .poll(() => page.evaluate(() => document.activeElement?.closest('[role="article"]')?.getAttribute('aria-posinset')))
    .toBe(String(last));
  // Enter on a card opens it
  await page.evaluate(() => (document.activeElement?.closest('[role="article"]') as HTMLElement | null)?.focus());
  await page.keyboard.press('Enter');
  await expect(page.getByRole('dialog', { name: 'Viewer' })).toBeVisible();
});

test('the card sizes: Compact, Normal and Large, kept for the person (pictures in dark and light)', async ({
  browser,
}) => {
  test.setTimeout(180_000);
  const page = await person(browser, 'Sizes');
  // a few different pictures and clips, made here with ffmpeg (no provider), copied to fill the screen
  const python = join(REPO, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python');
  const exe = spawnSync(python, ['-c', 'import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())'], {
    encoding: 'utf8',
  }).stdout.trim();
  const sources = [
    'testsrc2=s=1280x720',
    'mandelbrot=s=960x960',
    'smptehdbars=s=1280x720',
    'gradients=s=720x1280:c0=0x203a8a:c1=0xf2a541',
    'cellauto=s=1280x720:rule=110',
    'gradients=s=1280x720:c0=0x0b3d2e:c1=0x9be7c4',
    'rgbtestsrc=s=1024x768',
    'life=s=1280x720:mold=10:life_color=0x6fa8ff:death_color=0x102040',
  ];
  mkdirSync(SHOTS, { recursive: true });
  const ids: number[] = [];
  for (const [n, source] of sources.entries()) {
    const file = join(SHOTS, `source-${n}.png`);
    const made = spawnSync(exe, ['-y', '-loglevel', 'error', '-f', 'lavfi', '-i', source, '-frames:v', '1', file]);
    expect(made.status, String(made.stderr)).toBe(0);
    ids.push(await upload(page, `Take ${n + 1}.png`, readFileSync(file)));
  }
  for (const clip of ['shape-16x9.mp4', 'shape-9x16.mp4', 'shape-1x1.mp4'])
    ids.push(await upload(page, clip, readFileSync(join(HERE, 'fixtures', clip)), 'video/mp4'));
  for (const id of ids) copies(id, 4, `Shot ${id}`);

  const columns = () =>
    page.evaluate(
      () => getComputedStyle(document.querySelector('[role="feed"]')!).gridTemplateColumns.split(' ').length,
    );
  const size = (label: string) => page.getByRole('group', { name: 'Card size' }).getByRole('button', { name: label });
  const seen: Record<string, number> = {};
  for (const width of [1920, 1280]) {
    await page.setViewportSize({ width, height: width === 1920 ? 1080 : 800 });
    for (const scheme of ['dark', 'light'] as const) {
      await page.emulateMedia({ colorScheme: scheme, reducedMotion: 'reduce' });
      await page.goto('/library');
      await expect(cards(page).first()).toBeVisible({ timeout: 20_000 });
      for (const label of ['Compact', 'Normal', 'Large']) {
        await size(label).click();
        await expect(size(label)).toHaveAttribute('aria-pressed', 'true');
        await settle(page);
        await page.evaluate(() => Promise.all([...document.images].map((i) => i.decode().catch(() => {}))));
        seen[`${label} ${width}`] = await columns();
        await page.screenshot({ path: join(SHOTS, `library-${label.toLowerCase()}-${scheme}-${width}.png`) });
      }
    }
  }
  for (const width of [1920, 1280]) {
    expect(seen[`Compact ${width}`]).toBeGreaterThan(seen[`Normal ${width}`]);
    expect(seen[`Normal ${width}`]).toBeGreaterThan(seen[`Large ${width}`]);
  }
  // kept for the person: another visit shows Large (the last picked), and the server has it
  await page.goto('/library');
  await expect(size('Large')).toHaveAttribute('aria-pressed', 'true');
  expect(((await (await page.request.get('/api/preferences')).json()) as { library_size: string }).library_size).toBe(
    'large',
  );
  await size('Normal').click();
});
