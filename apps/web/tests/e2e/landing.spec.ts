// The landing page (Task 24), its hero Director's Cut: a real take plays full-screen behind the words, poster first,
// one scene at a time with dots to change it; "Make this" carries the scene's sentence, or the visitor's own words, to
// the sign-up form; nothing plays or moves on where less motion is asked for; a phone keeps the take behind the words.
// Below it, the wall of takes made here plays only near the screen and carries its sentences, and no 3D set or sound
// engine is ever fetched. What an admin uploads in Site media (Task 28) replaces the bundled takes. The signed-out
// pages also pass axe and the Content-Security-Policy here: a11y.spec.ts and csp.spec.ts check them too, after seeding a
// canvas, which needs a model provider the tests do not have yet.

import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { expect, test, type Page, type Request } from '@playwright/test';
import { axe } from './axe';
import { watch } from './watch';

// The bundled scenes (content.ts imports the takes themselves, which only the build can read)
const SCENES = ['Night run', 'Sky lanterns', 'A period birthday', 'Winter'];
const FIRST = 'A courier runs a rain-soaked alley at night, a steel case chained to his wrist.';
const THIRD = 'By candlelight, a woman in a gold half-mask leans in to blow out her birthday candles.';

const prompt = (page: Page) => page.getByRole('textbox', { name: 'Describe your first shot' });
const dots = (page: Page) => page.getByRole('group', { name: 'Scenes' }).getByRole('button');
const sceneName = (page: Page) => page.getByTestId('scene-name');
/** The poster of scene n (its layer is on while it is shown). */
const posterOf = (page: Page, n: number) => page.locator(`[data-scene="${n}"] img[data-poster]`);

/** Everything the page asks for, from now on. */
function requests(page: Page) {
  const asked: string[] = [];
  page.on('request', (r: Request) => asked.push(new URL(r.url()).pathname));
  return asked;
}
const videos = (asked: string[]) => asked.filter((p) => p.endsWith('.mp4'));

test('the hero shows a real take full-screen, poster first, then its loop; no 3D set or sound is asked for', async ({
  page,
}) => {
  const problems = watch(page);
  const asked = requests(page);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Direct your scene.' })).toBeVisible();
  await expect(page.getByText('Every frame below was made on Scene.ai')).toBeVisible();
  // the first scene's poster fills the screen and has come
  const poster = posterOf(page, 0);
  await expect.poll(() => poster.evaluate((img: HTMLImageElement) => img.naturalWidth)).toBeGreaterThan(0);
  const box = (await poster.boundingBox())!;
  expect(box.width).toBeGreaterThanOrEqual(1440 - 1);
  expect(box.height).toBeGreaterThanOrEqual(900 - 1);
  // one screen tall, no bigger
  const hero = (await page.locator('section').first().boundingBox())!;
  expect(Math.round(hero.height)).toBe(900);
  // the take card, the dots and the camera's readout for the scene
  await expect(page.getByTestId('take-card')).toContainText('Kept');
  await expect(page.getByTestId('take-card')).toContainText('Night run · the same runner');
  await expect(dots(page)).toHaveCount(4);
  await expect(dots(page).first()).toHaveAttribute('aria-pressed', 'true');
  await expect(sceneName(page)).toHaveText('Scene 1 · Night run');
  await expect(page.getByTestId('readout')).toHaveText('24mm · T2.8 · 3200K');
  await expect(page.getByTestId('timecode')).not.toHaveText('01:00:00:00'); // it runs
  // the first scene's take comes after its poster; the scenes after the next one are not fetched yet
  await expect.poll(() => videos(asked).length).toBeGreaterThan(0);
  expect(videos(asked)[0]).toMatch(/\/hero-night-(?!sm-)/); // the full-size loop on a wide screen
  await page.waitForTimeout(2500);
  expect(videos(asked).filter((p) => /hero-(birthday|winter)/.test(p))).toEqual([]);
  // nothing of the drawn sets: no Three.js chunk (the old page fetched it once idle), no wall takes far below
  expect(asked.filter((p) => /landing3d|three/i.test(p))).toEqual([]);
  expect(videos(asked).filter((p) => /\/_app\/(wall-|lantern-|night-wide|night-close)/.test(p))).toEqual([]);
  expect(problems).toEqual([]);
});

test('"Make this" carries the scene\'s sentence, or what the visitor typed, to the sign-up form', async ({ page }) => {
  await page.goto('/');
  await expect(prompt(page)).toHaveAttribute('placeholder', FIRST);
  await page.getByRole('button', { name: 'Make this' }).click();
  await expect(page).toHaveURL(/\/signup\?prompt=/);
  expect(new URL(page.url()).searchParams.get('prompt')).toBe(FIRST);

  await page.goto('/');
  await prompt(page).fill('A lighthouse keeper climbs the stairs at dawn');
  await prompt(page).press('Enter');
  await expect(page).toHaveURL(/\/signup\?prompt=A\+lighthouse\+keeper\+climbs\+the\+stairs\+at\+dawn$/);
  await expect(page.getByRole('heading', { name: 'Create your account' })).toBeVisible();
});

test('while new accounts are closed, "Make this" goes to Sign in and the header offers only Sign in', async ({
  page,
}) => {
  await page.route('**/api/auth/state', (route) => route.fulfill({ json: { first_run: false, signup_open: false } }));
  await page.goto('/');
  await expect(prompt(page)).toBeVisible();
  await expect(page.getByRole('link', { name: 'Create an account' })).toHaveCount(0);
  await prompt(page).fill('A red kite over the dunes');
  await page.getByRole('button', { name: 'Make this' }).click();
  await expect(page).toHaveURL(/\/signin\?prompt=A\+red\+kite\+over\+the\+dunes$/);
  await expect(page.getByRole('heading', { name: 'Welcome back' })).toBeVisible();
});

test('the dots change the scene, and the hero moves on by itself once a take has played', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/');
  await expect(sceneName(page)).toHaveText('Scene 1 · Night run');
  // a click on a dot: that scene, its poster, its take card, readout and sentence
  await dots(page).nth(2).click();
  await expect(sceneName(page)).toHaveText(`Scene 3 · ${SCENES[2]}`);
  await expect(dots(page).nth(2)).toHaveAttribute('aria-pressed', 'true');
  await expect(dots(page).first()).toHaveAttribute('aria-pressed', 'false');
  await expect.poll(() => posterOf(page, 2).evaluate((img: HTMLImageElement) => img.naturalWidth)).toBeGreaterThan(0);
  await expect(page.locator('[data-scene="2"]')).toHaveClass(/on/);
  await expect(page.getByTestId('take-card')).toContainText('Shot 04 · Take 1');
  await expect(page.getByTestId('readout')).toHaveText('85mm · T1.8 · 2700K');
  await expect(prompt(page)).toHaveAttribute('placeholder', THIRD);
  // left alone, it goes on to the next scene (after its take has played, about 8 s)
  await expect(sceneName(page)).toHaveText(`Scene 4 · ${SCENES[3]}`, { timeout: 15_000 });
});

test('where less motion is asked for, only posters show: nothing plays or moves on; the dots still work', async ({
  browser,
}) => {
  const context = await browser.newContext({ reducedMotion: 'reduce', viewport: { width: 1440, height: 900 } });
  const page = await context.newPage();
  const asked = requests(page);
  await page.goto('/');
  await expect.poll(() => posterOf(page, 0).evaluate((img: HTMLImageElement) => img.naturalWidth)).toBeGreaterThan(0);
  await page.waitForTimeout(9000); // longer than a scene stays
  expect(videos(asked)).toEqual([]); // no take asked for
  await expect(page.locator('[data-scene] video')).toHaveCount(0);
  await expect(sceneName(page)).toHaveText('Scene 1 · Night run'); // and no next scene
  await expect(page.getByTestId('timecode')).toHaveText('01:00:00:00');
  // the dots change the still
  await dots(page).nth(1).click();
  await expect(sceneName(page)).toHaveText(`Scene 2 · ${SCENES[1]}`);
  await expect.poll(() => posterOf(page, 1).evaluate((img: HTMLImageElement) => img.naturalWidth)).toBeGreaterThan(0);
  // the wall: pointing at a take does not play it either
  const tile = page.getByRole('button', { name: /Make one like this$/ }).first();
  await tile.scrollIntoViewIfNeeded();
  await tile.hover();
  await page.waitForTimeout(1500);
  expect(videos(asked)).toEqual([]);
  await context.close();
});

test('the wall plays the take pointed at, only once near the screen, and carries its sentence', async ({ page }) => {
  const asked = requests(page);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/');
  await expect(prompt(page)).toBeVisible();
  const tiles = page.getByRole('button', { name: /Make one like this$/ });
  await expect(tiles).toHaveCount(12);
  await expect(tiles.locator('video')).toHaveCount(0); // far below: no loop on the page yet
  await page.getByRole('heading', { name: 'Every frame here started as a sentence.' }).scrollIntoViewIfNeeded();
  await expect.poll(() => tiles.locator('video').count()).toBeGreaterThan(0);
  // near is not playing: only the take under the pointer plays
  const ride = page.getByRole('button', { name: /Tracking beside a cyclist through a snowy suburb/ });
  await ride.scrollIntoViewIfNeeded();
  await page.waitForTimeout(800);
  expect(videos(asked).filter((p) => p.includes('winter-track'))).toEqual([]);
  await ride.hover();
  await expect.poll(() => videos(asked).filter((p) => p.includes('winter-track')).length).toBeGreaterThan(0);
  await ride.click();
  await expect(page).toHaveURL(/\/signup\?prompt=Tracking\+beside\+a\+cyclist/);
});

test('on a phone the take fills the screen behind the words, the take card hides and the prompt row is full width', async ({
  browser,
}) => {
  const context = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  const page = await context.newPage();
  await page.goto('/');
  await expect(prompt(page)).toBeVisible();
  const poster = (await posterOf(page, 0).boundingBox())!;
  expect(poster.width).toBeGreaterThanOrEqual(390 - 1);
  expect(poster.height).toBeGreaterThanOrEqual(844 - 1);
  await expect(page.getByTestId('take-card')).toBeHidden();
  const row = (await page
    .locator('form')
    .filter({ has: prompt(page) })
    .boundingBox())!;
  expect(row.width).toBeGreaterThan(390 - 48);
  await expect(dots(page)).toHaveCount(4);
  expect(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)).toBe(false);
  await context.close();
});

test('a phone gets the small hero loop, and nothing of the next scene before the first has played through', async ({
  browser,
}) => {
  const context = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  const page = await context.newPage();
  const asked = requests(page);
  await page.goto('/');
  await expect.poll(() => videos(asked).length).toBeGreaterThan(0);
  expect(videos(asked)[0]).toMatch(/\/hero-night-sm-/); // 960 px, not the 1600 px one
  await page.waitForTimeout(2500); // less than the first loop
  expect(videos(asked).filter((p) => /\/hero-night-(?!sm-)/.test(p))).toEqual([]);
  expect(videos(asked).filter((p) => /\/hero-(lantern|birthday|winter)/.test(p))).toEqual([]);
  await context.close();
});

test('what an admin uploads for the hero replaces the bundled scenes', async ({ page }) => {
  const fixtures = join(dirname(fileURLToPath(import.meta.url)), 'fixtures');
  await page.route('**/fixture-media/*', (route) =>
    route.fulfill({ path: join(fixtures, new URL(route.request().url()).pathname.split('/').pop()!) }),
  );
  await page.route('**/api/site-media', (route) =>
    route.fulfill({
      json: {
        version: 'test',
        places: {
          'landing-hero': [
            {
              key: 'fxclip0001',
              kind: 'video',
              src: '/fixture-media/shape-16x9.mp4',
              poster: '/fixture-media/shape-4x3.png',
              width: 640,
              height: 360,
              duration: 2,
              title: 'Fixture clip · a test pattern',
              sentence: 'A test pattern in sixteen by nine.',
              label: 'Shot 09 · Take 9',
              note: '50mm · T2.0 · 5600K',
            },
            {
              key: 'fxstill002',
              kind: 'image',
              src: '/fixture-media/shape-4x3.png',
              poster: '/fixture-media/shape-4x3.png',
              width: 480,
              height: 360,
              title: 'Fixture still',
              sentence: 'A four by three test still.',
              label: 'Shot 10 · Take 1',
              note: '35mm · T4.0 · 6500K',
            },
          ],
        },
      },
    }),
  );
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/');
  await expect(sceneName(page)).toHaveText('Scene 1 · Fixture clip');
  await expect(dots(page)).toHaveCount(2);
  await expect(posterOf(page, 0)).toHaveAttribute('src', '/fixture-media/shape-4x3.png');
  await expect(page.getByTestId('take-card')).toContainText('Shot 09 · Take 9');
  await expect(page.getByTestId('take-card')).toContainText('Fixture clip · a test pattern');
  await expect(page.getByTestId('readout')).toHaveText('50mm · T2.0 · 5600K');
  await expect(prompt(page)).toHaveAttribute('placeholder', 'A test pattern in sixteen by nine.');
  await expect(page.locator('[data-scene="0"] video')).toHaveAttribute('src', '/fixture-media/shape-16x9.mp4');
  // the uploaded picture: a still scene, no loop
  await dots(page).nth(1).click();
  await expect(sceneName(page)).toHaveText('Scene 2 · Fixture still');
  await expect(page.getByTestId('take-card')).toContainText('Still');
  await expect(page.locator('[data-scene="1"] video')).toHaveCount(0);
  await page.getByRole('button', { name: 'Make this' }).click();
  await expect(page).toHaveURL(/\/signup\?prompt=A\+four\+by\+three\+test\+still\.$/);
});

test('the signed-out pages pass axe and the Content-Security-Policy, on a wide screen and a phone', async ({
  page,
}) => {
  const problems = watch(page);
  const found: string[] = [];
  for (const [width, height] of [
    [1440, 900],
    [390, 844],
  ]) {
    await page.setViewportSize({ width, height });
    for (const path of ['/', '/signin', '/signup']) {
      const answer = await page.goto(path);
      const policy = answer?.headers()['content-security-policy'] ?? '';
      expect(policy).toContain("style-src 'self';");
      expect(policy).not.toContain('unsafe-inline');
      await expect(page.getByRole('heading').first()).toBeVisible();
      // scrolled through once, so every part has risen in, then back to the top
      await page.evaluate(async () => {
        for (let y = 0; y < document.documentElement.scrollHeight; y += 400) {
          window.scrollTo(0, y);
          await new Promise((done) => setTimeout(done, 30));
        }
        window.scrollTo(0, 0);
      });
      await page.waitForTimeout(1200);
      found.push(...(await axe(page, `${path} at ${width}`)));
    }
  }
  expect(found).toEqual([]);
  expect(problems).toEqual([]);
});
