// The Motion setting and the menus that grow from their button (Task 27, G2 and G4). Motion: Full, Less or Auto in the
// account menu, kept in this browser (scene.motion, applied by theme.js before the page paints), Full when nothing is
// kept, even on a computer that asks for less motion (the studio's owner's). Less, and Auto on a computer that asks for
// less: no endless animation on screen. Full: a menu grows from its button and leaves faster than it came; a dialog
// fades and scales in. This PC asks for reduced motion, so the browser is told which one to report in each test.

import { expect, test, type Browser, type BrowserContextOptions, type Page } from '@playwright/test';
import { project } from './seed';
import { signIn } from './signin';
import { watch } from './watch';

test.describe.configure({ mode: 'serial' });

let canvasRef = '';

test.beforeAll(async ({ browser }) => {
  const page = await browser.newPage();
  await signIn(page);
  canvasRef = (await project(page, `Motion ${Date.now()}`)).ref;
  await page.context().close();
});

/** A browser of its own: what the computer asks for, and the Motion setting kept in it ('' for none). */
async function open(browser: Browser, reducedMotion: 'reduce' | 'no-preference', kept: string, signedIn = true) {
  const options: BrowserContextOptions = { reducedMotion, viewport: { width: 1440, height: 900 } };
  const context = await browser.newContext(options);
  if (kept) await context.addInitScript((value) => localStorage.setItem('scene.motion', value), kept);
  const page = await context.newPage();
  if (signedIn) await signIn(page);
  return page;
}

const motionOf = (page: Page) => page.evaluate(() => document.documentElement.dataset.motion);

/** Every endless animation running on screen: what the page animates (getAnimations) and any element, ::before or
 *  ::after drawn with animation-iteration-count: infinite and not paused. Named by animation and class. */
function endless(page: Page) {
  return page.evaluate(() => {
    const found = new Set<string>();
    const name = (el: Element | null | undefined) =>
      el ? `${el.tagName.toLowerCase()}.${String(el.getAttribute('class') || '').split(' ')[0]}` : '?';
    for (const a of document.getAnimations()) {
      if (a.effect?.getComputedTiming().iterations !== Infinity || a.playState !== 'running') continue;
      const effect = a.effect as KeyframeEffect;
      found.add(
        `${(a as CSSAnimation).animationName || 'script'} on ${name(effect.target)}${effect.pseudoElement || ''}`,
      );
    }
    for (const el of document.querySelectorAll('*')) {
      if (!el.getClientRects().length) continue;
      for (const pseudo of [null, '::before', '::after']) {
        const style = getComputedStyle(el, pseudo);
        if (pseudo && (style.content === 'none' || style.display === 'none')) continue;
        if (style.animationName === 'none' || !/infinite/.test(style.animationIterationCount)) continue;
        if (!style.animationPlayState.split(',').some((s) => s.trim() === 'running')) continue;
        found.add(`${style.animationName} on ${name(el)}${pseudo || ''} (style)`);
      }
    }
    return [...found];
  });
}

/** The pages looked at: the landing and the sign-in page (signed out), Home, the Library, Settings and a canvas. */
async function tour(page: Page, signedIn: boolean) {
  const seen: Record<string, string[]> = {};
  const paths = signedIn ? ['/home', '/library', '/settings', `/canvas/${canvasRef}`] : ['/', '/signin'];
  for (const path of paths) {
    await page.goto(path);
    await page.waitForLoadState('load');
    await page.waitForTimeout(1200); // its first entrances done, its loops started
    seen[path] = await endless(page);
  }
  return seen;
}

const none = (seen: Record<string, string[]>) => Object.fromEntries(Object.keys(seen).map((p) => [p, []]));

test('Full when nothing is kept, even where the computer asks for less: endless animations play (the control)', async ({
  browser,
}) => {
  const owner = await open(browser, 'reduce', '', false); // the studio's owner's computer
  await owner.goto('/');
  expect(await motionOf(owner)).toBe('full');
  await owner.context().close();

  const page = await open(browser, 'no-preference', '', false);
  const out = await tour(page, false);
  expect(out['/'].length, 'the landing loops with full motion').toBeGreaterThan(0);
  await page.context().close();
});

test('the account menu has Motion: Full, Less, Auto beside Theme; Less is kept and stills every endless animation', async ({
  browser,
}) => {
  const page = await open(browser, 'no-preference', '');
  const problems = watch(page);
  await page.goto('/library');
  await page.getByRole('button', { name: /your account/ }).click();
  const motion = page.getByRole('menu', { name: 'Account' }).getByRole('group', { name: 'Motion' });
  await expect(motion.getByRole('menuitemradio', { name: 'Full' })).toHaveAttribute('aria-checked', 'true');
  await expect(motion.getByRole('menuitemradio')).toHaveText(['Full', 'Less', 'Auto']);
  await motion.getByRole('menuitemradio', { name: 'Less' }).click();
  await expect(motion.getByRole('menuitemradio', { name: 'Less' })).toHaveAttribute('aria-checked', 'true');
  expect(await motionOf(page)).toBe('calm');
  expect(await page.evaluate(() => localStorage.getItem('scene.motion'))).toBe('calm');

  // kept: applied before the page paints, on every page, signed in or out
  const seen = await tour(page, true);
  expect(await motionOf(page)).toBe('calm');
  expect(seen).toEqual(none(seen));
  const out = await open(browser, 'no-preference', 'calm', false);
  const outside = await tour(out, false);
  expect(outside).toEqual(none(outside));
  await out.context().close();

  // and Full again
  await page.goto('/library');
  await page.getByRole('button', { name: /your account/ }).click();
  await motion.getByRole('menuitemradio', { name: 'Full' }).click();
  expect(await motionOf(page)).toBe('full');
  expect(problems).toEqual([]);
  await page.context().close();
});

test('Auto on a computer that asks for less motion: calm, and nothing endless on screen', async ({ browser }) => {
  const page = await open(browser, 'reduce', 'system');
  const seen = await tour(page, true);
  expect(await motionOf(page)).toBe('calm');
  expect(seen).toEqual(none(seen));
  await page.context().close();

  const out = await open(browser, 'reduce', 'system', false);
  const outside = await tour(out, false);
  expect(outside).toEqual(none(outside));
  await out.context().close();

  // Auto on a computer that asks for nothing: full
  const full = await open(browser, 'no-preference', 'system');
  await full.goto('/library');
  expect(await motionOf(full)).toBe('full');
  await full.context().close();
});

/** The transitions and animations running on an element in the next frame after `act` (run in the page). */
async function movesAfter(page: Page, selector: string, act: string) {
  return page.evaluate(
    async ([sel, what]) => {
      new Function(what)();
      await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
      const el = document.querySelector(sel);
      if (!el) return { shown: false, moves: [] as { what: string; ms: number }[] };
      return {
        shown: getComputedStyle(el).display !== 'none',
        moves: el.getAnimations().map((a) => ({
          what: (a as CSSTransition).transitionProperty || (a as CSSAnimation).animationName,
          ms: Number(a.effect?.getTiming().duration),
        })),
      };
    },
    [selector, act] as const,
  );
}

test('Full: a menu grows from its button and leaves faster; a popover menu too; a dialog scales in', async ({
  browser,
}) => {
  const page = await open(browser, 'no-preference', '');
  const problems = watch(page);
  await page.goto('/library');
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
  // a token's time in ms (the build writes the shortest: .45s)
  const ms = (name: string) =>
    page.evaluate((n) => {
      const m = /(-?[\d.]+)(ms|s)/.exec(getComputedStyle(document.documentElement).getPropertyValue(n))!;
      return Math.round(Number(m[1]) * (m[2] === 's' ? 1000 : 1));
    }, name);
  const [snappy, out] = [await ms('--snappy-ms'), await ms('--quick-out-ms')];
  expect(out).toBeLessThan(snappy);

  // the account menu: opens with a fade and a scale from its button (its corner), on --snappy
  const menu = '[role="menu"][aria-label="Account"]';
  const opened = await movesAfter(
    page,
    menu,
    `[...document.querySelectorAll('button')].find((b) => /your account/.test(b.textContent)).click()`,
  );
  expect(opened.shown).toBe(true);
  expect(opened.moves.map((m) => m.what)).toEqual(expect.arrayContaining(['opacity', 'scale']));
  expect(opened.moves.find((m) => m.what === 'scale')!.ms).toBe(snappy);
  expect(await page.locator(menu).evaluate((el) => getComputedStyle(el).transformOrigin)).not.toBe('');
  await page.waitForTimeout(600);
  // Escape: it stays drawn while it fades out, faster than it came, then it is gone and the focus is on its button
  const closing = await movesAfter(page, menu, `window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))`);
  expect(closing.shown).toBe(true);
  expect(closing.moves.map((m) => m.what)).toEqual(expect.arrayContaining(['opacity']));
  expect(Math.max(...closing.moves.map((m) => m.ms))).toBe(out);
  await expect(page.locator(menu)).toBeHidden();
  await expect(page.getByRole('button', { name: /your account/ })).toBeFocused();

  // a popover() (the balance's panel, a named dialog since Task 29 Fix 9): Escape lets it go softly: out of reach and out of the
  // accessibility tree at once, drawn while it fades, then taken away; the focus goes back to its button
  const badge = page.getByTestId('credit-badge').first();
  await badge.click();
  await expect(page.getByRole('dialog', { name: /^Credits/ })).toBeVisible();
  const left = await page.evaluate(async () => {
    const shown = [...document.querySelectorAll<HTMLElement>('[role="dialog"][aria-label^="Credits"]')].filter(
      (m) => getComputedStyle(m).display !== 'none',
    );
    const m = shown[shown.length - 1];
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
    return {
      leaving: m.hasAttribute('data-leaving'),
      hidden: m.getAttribute('aria-hidden'),
      inert: m.inert,
      drawn: m.isConnected,
      moves: m.getAnimations().map((a) => (a as CSSTransition).transitionProperty),
    };
  });
  expect(left).toMatchObject({ leaving: true, hidden: 'true', inert: true, drawn: true });
  expect(left.moves).toContain('opacity');
  await expect(page.getByRole('dialog', { name: /^Credits/ })).toHaveCount(0);
  await expect(page.locator('[role="dialog"][data-leaving]')).toHaveCount(0);
  await expect(badge).toBeFocused();

  // a dialog: Report a bug fades in on --quick and scales in on --smooth
  await page.getByRole('button', { name: /your account/ }).click();
  await page.getByRole('menuitem', { name: 'Report a bug' }).click();
  const dialog = page.getByRole('dialog');
  await expect(dialog).toBeVisible();
  const anim = await dialog.evaluate((el) => {
    const style = getComputedStyle(el);
    return { names: style.animationName, times: style.animationDuration };
  });
  expect(anim.names).toBe('dialog-fade, dialog-grow');
  expect(anim.times).toBe(`0.15s, ${(await ms('--smooth-ms')) / 1000}s`);
  await page.keyboard.press('Escape');
  await expect(dialog).toBeHidden();
  expect(problems).toEqual([]);
  await page.context().close();
});

test('Less: a menu only fades (nothing grows), and a dialog only fades', async ({ browser }) => {
  const page = await open(browser, 'no-preference', 'calm');
  await page.goto('/library');
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
  const menu = '[role="menu"][aria-label="Account"]';
  const opened = await movesAfter(
    page,
    menu,
    `[...document.querySelectorAll('button')].find((b) => /your account/.test(b.textContent)).click()`,
  );
  expect(opened.shown).toBe(true);
  expect(opened.moves.map((m) => m.what)).not.toContain('scale');
  await page.keyboard.press('Escape');
  await expect(page.locator(menu)).toBeHidden();
  await page.getByRole('button', { name: /your account/ }).click();
  await page.getByRole('menuitem', { name: 'Report a bug' }).click();
  const dialog = page.getByRole('dialog');
  await expect(dialog).toBeVisible();
  expect(await dialog.evaluate((el) => getComputedStyle(el).animationName)).toBe('dialog-fade');
  await page.keyboard.press('Escape');
  await expect(dialog).toBeHidden();
  await page.context().close();
});
