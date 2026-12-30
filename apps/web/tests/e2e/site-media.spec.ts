// Site media (Task 28): the console section where an admin uploads the landing's and Home's clips and pictures. A
// fixture clip and a fixture picture are uploaded and converted by the test studio's own ffmpeg, a word is edited, the
// order changed and both deleted; the public read (signed out) follows each step. Pictures of the section, empty and
// filled, dark and light, go to SCENE_SHOTS_DIR.

import { mkdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { expect, test, type Cookie, type Page } from '@playwright/test';
import { CONSOLE, STUDIO } from '../../playwright.config';
import { ACCOUNTS } from './accounts';
import { axe } from './axe';
import { watch } from './watch';

const HERE = dirname(fileURLToPath(import.meta.url));
const SHOTS = process.env.SCENE_SHOTS_DIR || join(HERE, '..', '..', 'test-results', 'shots');
const CLIP = join(HERE, 'fixtures', 'clip.mp4');
const PICTURE = join(HERE, 'fixtures', 'shape-4x3.png');
const HERO = 'Landing · hero scenes';

let kept: Cookie[] | null = null;

async function open(page: Page) {
  if (kept) await page.context().addCookies(kept);
  else {
    const { email, password } = ACCOUNTS.admin;
    const answer = await page.request.post(CONSOLE + '/api/console/login', { data: { email, password } });
    expect(answer.ok()).toBe(true);
    kept = await page.context().cookies();
  }
  await page.goto(`${CONSOLE}/sitemedia`);
  await expect(page.getByRole('heading', { name: 'Site media', level: 1 })).toBeVisible();
}

const group = (page: Page, title: string) => page.getByRole('main').getByRole('region', { name: title });

/** What the landing reads, signed out. */
async function shown(page: Page) {
  const answer = await page.context().request.get(STUDIO + '/api/site-media'); // no studio session: signed out
  expect(answer.headers()['cache-control']).toBe('no-cache');
  return (await answer.json()) as { places: Record<string, { key: string; title: string; src: string }[]> };
}

/** Pictures of the section in both themes, and the accessibility check (axe) of each. */
async function shoot(page: Page, name: string, problems: string[]) {
  mkdirSync(SHOTS, { recursive: true });
  await page.waitForFunction(() => [...document.images].every((i) => i.complete));
  for (const theme of ['dark', 'light'] as const) {
    await page.emulateMedia({ colorScheme: theme, reducedMotion: 'reduce' });
    await page.evaluate((t) => (document.documentElement.dataset.theme = t), theme);
    // the colours move to the theme's for a moment: checked and pictured once they are there
    await page.waitForFunction(() => document.getAnimations().every((a) => a.playState !== 'running'));
    problems.push(...(await axe(page, `site media ${name}, ${theme}`)));
    // animations off: the colours' transitions after the theme changed are shown at their end
    await page.screenshot({
      path: join(SHOTS, `sitemedia-${name}-${theme}.png`),
      fullPage: true,
      animations: 'disabled',
    });
  }
  await page.evaluate(() => delete document.documentElement.dataset.theme);
  await page.emulateMedia({ colorScheme: 'light', reducedMotion: 'no-preference' });
}

async function upload(page: Page, title: string, file: string, name: string) {
  const place = group(page, title);
  const before = await place.getByRole('listitem').count();
  await place.getByLabel(`Upload to ${title}`).setInputFiles(file);
  await expect(place.getByRole('listitem')).toHaveCount(before + 1, { timeout: 60_000 });
  await expect(place.getByRole('listitem').last()).toHaveAttribute('aria-label', name);
  await expect(place.getByRole('status')).toHaveCount(0);
}

test('an admin uploads a clip and a picture, edits a word, reorders and deletes them', async ({ page }) => {
  test.setTimeout(180_000);
  await page.setViewportSize({ width: 1440, height: 900 });
  const problems = watch(page);
  await open(page);
  const hero = group(page, HERO);
  await expect(hero.getByText('0 of 4')).toBeVisible();
  await expect(hero.getByText('Empty: the landing shows its built-in hero scenes.')).toBeVisible();
  // Task 35A: two tabs, Landing (its five places and the sign-in background) and Home; each place has its Preview
  await expect(page.getByRole('main').getByRole('region')).toHaveCount(6);
  const preview = hero.getByRole('link', { name: `Preview ${HERO}` });
  await expect(preview).toHaveAttribute('href', `${STUDIO}/`);
  await expect(preview).toHaveAttribute('target', '_blank');
  expect((await shown(page)).places).toEqual({});
  await shoot(page, 'empty', problems);

  // A file the console refuses before sending it.
  await hero
    .getByLabel(`Upload to ${HERO}`)
    .setInputFiles({ name: 'notes.txt', mimeType: 'text/plain', buffer: Buffer.from('hi') });
  await expect(hero.getByRole('alert')).toHaveText(
    "notes.txt can't be used: upload an mp4, mov, webm, jpg, png or webp file.",
  );

  // The clip, then the picture: each converted by the studio, then shown at the end of the place.
  await upload(page, HERO, CLIP, 'clip.mp4');
  await expect(hero.getByRole('alert')).toHaveCount(0);
  await upload(page, HERO, PICTURE, 'shape-4x3.png');
  await expect(hero.getByText('2 of 4')).toBeVisible();
  const [clip, picture] = await hero.getByRole('listitem').all();
  await expect(clip.getByText(/^Video · [\d.]+ s$/)).toBeVisible();
  await expect(picture.getByText('Picture')).toBeVisible();
  await expect(clip.locator('img')).toHaveJSProperty('complete', true);
  expect(await clip.locator('img').evaluate((i: HTMLImageElement) => i.naturalWidth)).toBeGreaterThan(0);

  // A word: saved when Enter is pressed, kept after a reload.
  await clip.getByLabel('Scene name').fill('Night market');
  await clip.getByLabel('Scene name').press('Enter');
  await expect(hero.getByRole('listitem').first()).toHaveAttribute('aria-label', 'Night market');
  await clip.getByLabel('Take card').fill('Shot 02 · Take 3');
  await clip.getByLabel('Take card').blur();
  await expect(clip.getByLabel('Take card')).toHaveValue('Shot 02 · Take 3');
  await page.reload();
  await expect(group(page, HERO).getByRole('listitem').first().getByLabel('Scene name')).toHaveValue('Night market');

  // The order: the picture first.
  await group(page, HERO).getByRole('listitem').first().getByRole('button', { name: 'Show it later' }).click();
  await expect(group(page, HERO).getByRole('listitem').first()).toHaveAttribute('aria-label', 'shape-4x3.png');
  const after = (await shown(page)).places['landing-hero'];
  expect(after.map((i) => i.title)).toEqual(['', 'Night market']);
  const file = await page.context().request.get(STUDIO + after[1].src);
  expect(file.ok()).toBe(true);
  expect(file.headers()['cache-control']).toBe('public, max-age=31536000, immutable');
  expect(file.headers()['content-type']).toBe('video/mp4');

  // More places filled, for the pictures of the section (Home's on its tab, Task 35A).
  await upload(page, 'Sign-in and sign-up · background', PICTURE, 'shape-4x3.png');
  await expect(group(page, 'Sign-in and sign-up · background').getByRole('button', { name: /Upload/ })).toBeDisabled();
  const tab = (name: string) => page.getByTestId('section-tabs').getByRole('button', { name, exact: true }).click();
  await tab('Home');
  await upload(page, 'Home · Screening Room hero', CLIP, 'clip.mp4');
  await shoot(page, 'filled', problems);

  // Deleted after asking; the public read follows.
  for (const title of ['Home · Screening Room hero', 'Sign-in and sign-up · background']) {
    if (title.startsWith('Sign-in')) await tab('Landing');
    await group(page, title).getByRole('button', { name: 'Delete' }).click();
    await page
      .getByRole('dialog', { name: /^Delete "/ })
      .getByRole('button', { name: 'OK' })
      .click();
    await expect(group(page, title).getByText(/^Empty: /)).toBeVisible();
  }
  for (const name of ['shape-4x3.png', 'Night market']) {
    await group(page, HERO).getByRole('listitem', { name }).getByRole('button', { name: 'Delete' }).click();
    await page
      .getByRole('dialog', { name: new RegExp(`^Delete "${name}" from ${HERO}`) })
      .getByRole('button', { name: 'OK' })
      .click();
    await expect(group(page, HERO).getByRole('listitem', { name })).toHaveCount(0);
  }
  await expect(group(page, HERO).getByText('Empty: the landing shows its built-in hero scenes.')).toBeVisible();
  expect((await shown(page)).places).toEqual({});
  expect((await page.context().request.get(STUDIO + after[1].src)).status()).toBe(404);
  expect(problems).toEqual([]);
});
