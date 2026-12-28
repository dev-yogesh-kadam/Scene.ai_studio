// The export for Adobe Premiere (Task 10): the window says what will come out before it is made, offers Separate
// layers or Quick, one clip, shows the export's progress while it is prepared in the background, and then the three
// steps to open it, the File > Import > Sequence.xml one the most visible, with a one-time download.

import { expect, test, type Locator, type Page, type Route } from '@playwright/test';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { REPO } from '../support/studio.mjs';
import { project } from './seed';
import { signIn } from './signin';
import { watch } from './watch';

const CLIP = readFileSync(join(REPO, 'apps', 'web', 'tests', 'e2e', 'fixtures', 'hover-silent.webm'));

async function openExport(page: Page, file = 'Flat.webm', ready = true) {
  await signIn(page);
  const place = await project(page, `Premiere ${Date.now()}`);
  const up = await page.request.post('/api/library/upload', {
    multipart: { file: { name: file, mimeType: 'video/webm', buffer: CLIP }, project_id: String(place.id) },
  });
  expect(up.ok(), await up.text()).toBe(true);
  const id = ((await up.json()) as { id: number }).id;
  await page.goto(`/canvas/${place.ref}`);
  const frame = page.locator(`[data-frame="${id}"]`);
  await expect(frame).toBeVisible({ timeout: 20_000 });
  await frame.dblclick({ position: { x: 120, y: 20 } });
  // the viewer's one main action leads; the export is in its More menu (Task 26 Part 2, F7)
  await page.getByRole('dialog', { name: 'Viewer' }).getByRole('button', { name: 'More' }).click();
  await page.getByRole('menuitem', { name: 'Export for Adobe Premiere' }).click();
  const dialog = page.getByRole('dialog', { name: 'Export for Adobe Premiere' });
  if (ready) await expect(dialog.getByText('What comes out:')).toBeVisible({ timeout: 20_000 });
  return dialog;
}

test('a flat video: one clip, prepared in the background, then the three steps and the download', async ({ page }) => {
  const problems = watch(page);
  const dialog = await openExport(page);
  await expect(dialog).toContainText('one clip');
  await expect(dialog.getByRole('radio', { name: /Separate layers/ })).toBeDisabled();
  await expect(dialog.getByRole('radio', { name: /Quick, one clip/ })).toBeChecked();
  await expect(dialog).toContainText('This is one flat video. Studio has no separate parts for it.');
  await dialog.getByRole('button', { name: 'Prepare ZIP' }).click();
  const download = dialog.getByRole('link', { name: /Download ZIP/ });
  await expect(download).toBeVisible({ timeout: 60_000 });
  const second = dialog.getByRole('listitem').filter({ hasText: 'File > Import' });
  await expect(second).toContainText('pick Sequence.xml, not the files in Media');
  expect(await second.evaluate((el) => getComputedStyle(el).fontWeight)).toBe('700');
  const saved = page.waitForEvent('download');
  await download.click();
  expect((await saved).suggestedFilename()).toMatch(/-Premiere\.zip$/);
  expect(problems).toEqual([]);
});

test('an export that takes longer than two minutes is still followed and still downloads', async ({ page }) => {
  const dialog = await openExport(page);
  // the window's clock is ours: each poll of the job is answered "running" until well past 125 s of its time
  await page.clock.install();
  let slow = true;
  let polls = 0;
  await page.route('**/api/premiere/job/**', async (route) => {
    if (!slow) return route.continue();
    polls += 1;
    const real = await route.fetch();
    const body = (await real.json()) as Record<string, unknown>;
    await route.fulfill({ json: { ...body, status: 'running', step: 2, steps: 6, url: undefined } });
  });
  await dialog.getByRole('button', { name: 'Prepare ZIP' }).click();
  await expect.poll(() => polls).toBeGreaterThan(0);
  for (let second = 0; second < 135; second += 5) {
    const next = page.waitForRequest('**/api/premiere/job/**');
    await page.clock.fastForward(5_000);
    await next;
  }
  expect(polls).toBeGreaterThan(25);
  await expect(dialog.getByRole('link', { name: /Download ZIP/ })).toBeHidden();
  slow = false;
  await page.clock.fastForward(5_000);
  const download = dialog.getByRole('link', { name: /Download ZIP/ });
  await expect(download).toBeVisible({ timeout: 60_000 });
  const saved = page.waitForEvent('download');
  await download.click();
  expect((await saved).suggestedFilename()).toMatch(/-Premiere\.zip$/);
});

// Task 29, Fix 3: the title row and the buttons stay; only what is between them scrolls, and only up and down. No
// sideways scroll bar in any state, the close button a whole circle inside what is visible, long names wrapped. Opened
// by the mouse, the focus is on a control in it, with no ring (the ring is for the keyboard).

/** What does not fit: every box in the window that clips (and the window) is no wider inside than it shows, and the
 *  close button lies inside the window, the page and every box around it that clips. */
const faults = (dialog: Locator) =>
  dialog.evaluate((d) => {
    const found: string[] = [];
    const name = (el: Element) =>
      el.tagName.toLowerCase() + (el.className ? '.' + String(el.className).slice(0, 40) : '');
    for (const el of [d, ...d.querySelectorAll('*')]) {
      if (el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement) continue;
      if (el.clientWidth <= 1) continue; // words for screen readers only (.sr-only): 1px, clipped on purpose
      const style = getComputedStyle(el);
      if (style.overflowX === 'visible' && el !== d) continue;
      if (el.scrollWidth > el.clientWidth)
        found.push(`${name(el)} scrolls sideways: ${el.scrollWidth} > ${el.clientWidth}`);
    }
    const close = d.querySelector('[aria-label="Close"]')!.getBoundingClientRect();
    const inside = (r: { left: number; right: number; top: number; bottom: number }, what: string) => {
      if (
        close.left < r.left - 0.5 ||
        close.right > r.right + 0.5 ||
        close.top < r.top - 0.5 ||
        close.bottom > r.bottom + 0.5
      )
        found.push(`the close button is cut by ${what}`);
    };
    inside({ left: 0, top: 0, right: innerWidth, bottom: innerHeight }, 'the page');
    for (
      let p = d.querySelector('[aria-label="Close"]')!.parentElement;
      p && p !== document.body;
      p = p.parentElement
    ) {
      const style = getComputedStyle(p);
      if (style.overflowX === 'visible' && style.overflowY === 'visible') continue;
      const r = p.getBoundingClientRect();
      const left = r.left + p.clientLeft;
      const top = r.top + p.clientTop;
      inside({ left, top, right: left + p.clientWidth, bottom: top + p.clientHeight }, name(p));
    }
    return found;
  });

const SIZES = [
  [1280, 720],
  [390, 844],
  [1280, 500],
] as const;

/** `main`: the bottom row's main control in this state (Prepare ZIP, Cancel export, Start again, Download ZIP). */
async function fitsEverywhere(page: Page, dialog: Locator, state: string, main: Locator) {
  for (const [width, height] of SIZES) {
    await page.setViewportSize({ width, height });
    await page.waitForTimeout(150);
    expect(await faults(dialog), `${state} at ${width}x${height}`).toEqual([]);
    // the title row with its close icon, and the bottom row's buttons, stay whole and in view
    const at = `${state} at ${width}x${height}`;
    await expect(dialog.getByRole('button', { name: 'Close', exact: true }).first(), at).toBeInViewport({ ratio: 1 });
    await expect(dialog.getByRole('heading', { name: 'Export for Adobe Premiere' }), at).toBeInViewport({ ratio: 1 });
    await expect(dialog.getByRole('button', { name: 'Close', exact: true }).last(), at).toBeInViewport({ ratio: 1 });
    await expect(main, at).toBeInViewport({ ratio: 1 });
  }
  await page.setViewportSize({ width: 1280, height: 720 });
}

/** Where the focus is: in the window, on a control, not its close icon, and whether a ring shows. */
const focused = (dialog: Locator) =>
  dialog.evaluate((d) => {
    const at = document.activeElement as HTMLElement | null;
    return {
      inside: !!at && d.contains(at) && at !== d,
      control: !!at && ['BUTTON', 'INPUT', 'A', 'SELECT', 'TEXTAREA'].includes(at.tagName),
      // a ring by :focus-visible, or one the focused control draws for any focus
      ring:
        d.matches(':focus-visible') ||
        !!d.querySelector(':focus-visible') ||
        (!!at && at !== d && getComputedStyle(at).outlineStyle !== 'none'),
      close: !!at && at.getAttribute('aria-label') === 'Close',
    };
  });

const LONG = 'A-very-long-file-name-for-a-film-that-goes-on-and-on-without-a-single-space-in-it-at-all-to-wrap.webm';
const NOTE = 'A note that is long enough to need two lines: '.repeat(4);

test('the window fits in every state: no sideways scroll, the close button whole, focus on a control', async ({
  page,
}) => {
  test.setTimeout(120_000);
  // loading: the plan is held back until it is let through
  let letPlanGo: () => void = () => {};
  const held = new Promise<void>((resolve) => (letPlanGo = resolve));
  await page.route('**/api/library/*/premiere', async (route: Route) => {
    if (route.request().method() !== 'GET') return route.fallback();
    await held;
    const real = await route.fetch();
    const body = (await real.json()) as Record<string, unknown>;
    await route.fulfill({ json: { ...body, notes: [NOTE, NOTE, NOTE, NOTE, NOTE, NOTE] } });
  });
  const dialog = await openExport(page, LONG, false);
  await expect(dialog.getByText('Looking at what is in it…')).toBeVisible({ timeout: 20_000 });
  // opened by the mouse: a control in it has the focus, not the window, and no ring shows
  // while it loads there is only Close to be on; then the first useful control: the export's checked choice
  expect(await focused(dialog), 'the focus while it loads').toEqual({
    inside: true,
    control: true,
    ring: false,
    close: false,
  });
  const prepare = dialog.getByRole('button', { name: 'Prepare ZIP' });
  await fitsEverywhere(page, dialog, 'loading', prepare);
  letPlanGo();
  await expect(dialog.getByText('What comes out:')).toBeVisible({ timeout: 20_000 });
  await expect(dialog.getByRole('radio', { name: /Quick, one clip/ })).toBeFocused();
  expect((await focused(dialog)).ring, 'no ring for the mouse').toBe(false);
  await expect(dialog.getByText(LONG.slice(0, 30), { exact: false })).toBeVisible();
  await fitsEverywhere(page, dialog, 'choosing', prepare);
  // preparing, then failed, then ready: the job's answers are made here
  let answer: Record<string, unknown> = { status: 'running', step: 2, steps: 6, words: 'Copying the shots' };
  await page.route('**/api/premiere/job/**', (route) => route.fulfill({ json: answer }));
  await page.route('**/api/library/*/premiere', async (route) => {
    if (route.request().method() !== 'POST') return route.fallback();
    await route.fulfill({ json: { job: 'job-fake-1' } });
  });
  await dialog.getByRole('button', { name: 'Prepare ZIP' }).click();
  await expect(dialog.getByText('Step 2 of 6: Copying the shots')).toBeVisible();
  await fitsEverywhere(page, dialog, 'preparing', dialog.getByRole('button', { name: 'Cancel export' }));
  answer = { status: 'failed', step: 3, steps: 6, words: '', error: 'The export failed: ' + NOTE + LONG };
  await expect(dialog.getByRole('alert')).toBeVisible({ timeout: 10_000 });
  await fitsEverywhere(page, dialog, 'failed', dialog.getByRole('button', { name: 'Start again' }));
  await dialog.getByRole('button', { name: 'Start again' }).click();
  answer = {
    status: 'done',
    step: 6,
    steps: 6,
    words: '',
    url: '/api/premiere/nothing',
    size: 4_000_000,
    notes: [NOTE, NOTE, NOTE, NOTE],
  };
  await dialog.getByRole('button', { name: 'Prepare ZIP' }).click();
  await expect(dialog.getByRole('link', { name: /Download ZIP/ })).toBeVisible({ timeout: 10_000 });
  await fitsEverywhere(page, dialog, 'ready', dialog.getByRole('link', { name: /Download ZIP/ }));
  // the keyboard still shows the ring
  await page.keyboard.press('Tab');
  expect(await dialog.evaluate((d) => !!d.querySelector(':focus-visible'))).toBe(true);
});

test('opened again, with its code already loaded: the focus is on the export choice at once', async ({ page }) => {
  const dialog = await openExport(page);
  await expect(dialog.getByRole('radio', { name: /Quick, one clip/ })).toBeFocused();
  await dialog.getByRole('button', { name: 'Close', exact: true }).last().click();
  await expect(dialog).toHaveCount(0);
  await page.getByRole('dialog', { name: 'Viewer' }).getByRole('button', { name: 'More' }).click();
  await page.getByRole('menuitem', { name: 'Export for Adobe Premiere' }).click();
  await expect(dialog.getByText('What comes out:')).toBeVisible({ timeout: 20_000 });
  await expect(dialog.getByRole('radio', { name: /Quick, one clip/ })).toBeFocused();
  expect((await focused(dialog)).ring).toBe(false);
});
