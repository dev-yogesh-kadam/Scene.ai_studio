// Empty pages (Task 29, Fix 12): in every empty state with a button, the words take the height they need and end
// above the button, at 1920, 1280 and 390px and with the text at 200%. The empty state's text and the skeleton's grey
// line had one class name (.line, 44px high) and the text ran out under the button. The skeletons look as before.

import { expect, test, type Browser, type Locator, type Page } from '@playwright/test';
import { project } from './seed';
import { signIn } from './signin';

const ADDRESS = { 'cf-connecting-ip': `198.51.100.${1 + Math.floor(Math.random() * 250)}` };
test.use({ extraHTTPHeaders: ADDRESS });

/** A new made-up person, signed in, in a browser of their own, with an organization that has no projects. */
async function newcomer(browser: Browser): Promise<Page> {
  const page = await (await browser.newContext({ extraHTTPHeaders: ADDRESS })).newPage();
  const email = `empty-${Date.now()}-${Math.random().toString(36).slice(2, 6)}@local.test`;
  const made = await page.request.post('/api/auth/register', {
    data: { email, name: 'Nadia Empty', password: 'Empty-person-2026-pass' },
  });
  expect(made.ok(), await made.text()).toBe(true);
  const org = await page.request.post('/api/orgs', { data: { name: 'Quiet Pictures' } });
  expect(org.ok(), await org.text()).toBe(true);
  return page;
}

/** What overlaps in one empty state: every block of words must hold its words, and end above each button after it. */
const overlaps = (empty: Locator) =>
  empty.evaluate((root) => {
    const found: string[] = [];
    const words = [...root.querySelectorAll('p, h1, h2, h3, div')].filter(
      (el) => !el.querySelector('button, a.btn') && (el.textContent || '').trim(),
    );
    const buttons = [...root.querySelectorAll('button, a.btn')];
    for (const block of words) {
      const box = block.getBoundingClientRect();
      if (block.scrollHeight > block.clientHeight + 1 && getComputedStyle(block).display !== 'inline')
        found.push(`"${block.textContent!.slice(0, 30)}" is cut: ${block.scrollHeight} > ${block.clientHeight}`);
      for (const button of buttons) {
        if (!(block.compareDocumentPosition(button) & Node.DOCUMENT_POSITION_FOLLOWING)) continue;
        const b = button.getBoundingClientRect();
        if (box.bottom > b.top + 0.5)
          found.push(
            `"${block.textContent!.slice(0, 30)}" ends at ${box.bottom}, under "${button.textContent}" at ${b.top}`,
          );
      }
    }
    // the box that holds the words is as tall as they are
    for (const child of root.children) {
      if (child.matches('button, a.btn') || child.querySelector('button, a.btn')) continue; // a button's own size
      if (child.scrollHeight > child.clientHeight + 1)
        found.push(`a part of the empty state is too short: ${child.scrollHeight} > ${child.clientHeight}`);
    }
    return found;
  });

/** The text at 200%: every element's own font size and line height doubled (as the browser's text zoom does). */
const bigText = (empty: Locator) =>
  empty.evaluate((root) => {
    const all = [root, ...root.querySelectorAll('*')] as HTMLElement[];
    const sizes = all.map((el) => {
      const style = getComputedStyle(el);
      return [parseFloat(style.fontSize), style.lineHeight.endsWith('px') ? parseFloat(style.lineHeight) : 0];
    });
    all.forEach((el, i) => {
      el.style.fontSize = `${sizes[i][0] * 2}px`;
      if (sizes[i][1]) el.style.lineHeight = `${sizes[i][1] * 2}px`;
    });
  });

async function check(page: Page, find: () => Locator, path: string, label: string) {
  for (const [width, height] of [
    [1920, 1080],
    [1280, 720],
    [390, 844],
  ] as const) {
    await page.setViewportSize({ width, height });
    await page.goto(path);
    const empty = find();
    await expect(empty).toBeVisible({ timeout: 20_000 });
    expect(await overlaps(empty), `${label} at ${width}px`).toEqual([]);
    await bigText(empty);
    expect(await overlaps(empty), `${label} at ${width}px, text at 200%`).toEqual([]);
  }
}

/** The empty state around a button: the nearest box with the soft-circle icon before its words. */
const around = (button: Locator) => button.locator('xpath=ancestor::div[./span[@aria-hidden="true"]][1]');

test('All projects with none: the words end above the button, which says New project', async ({ browser }) => {
  const page = await newcomer(browser);
  await page.goto('/projects');
  await expect(page.getByRole('heading', { name: 'Create your first project' })).toBeVisible({ timeout: 20_000 });
  // the words above the button first (the empty state is found by its heading, whatever the button says)
  const action = () => around(page.getByRole('heading', { name: 'Create your first project' }));
  await check(page, action, '/projects', 'All projects');
  // the heading and the button no longer say the same words
  await expect(page.getByRole('button', { name: 'New project' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Create your first project' })).toHaveCount(0);
  // it still makes the project
  await page.setViewportSize({ width: 1280, height: 720 });
  await page.goto('/projects');
  await page.getByRole('button', { name: 'New project' }).click();
  await expect(page.getByRole('dialog')).toBeVisible();
});

test('My skills with none: the words end above Download example', async ({ browser }) => {
  const page = await newcomer(browser);
  await check(page, () => around(page.getByRole('link', { name: 'Download example' })), '/skills', 'My skills');
});

test('Access required: the words end above its buttons', async ({ browser, page: owner }) => {
  await signIn(owner);
  const place = await project(owner, `Not yours ${Date.now()}`);
  const page = await newcomer(browser);
  await check(
    page,
    () => around(page.getByRole('heading', { name: 'Access required' })),
    `/canvas/${place.ref}`,
    'Access required',
  );
});

test('the skeletons look as before: a grey line 44px high across the row', async ({ browser }) => {
  const page = await newcomer(browser);
  let release: () => void = () => {};
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route('**/api/skills', async (route) => {
    await held;
    await route.fallback();
  });
  await page.setViewportSize({ width: 1280, height: 720 });
  await page.goto('/skills');
  const said = page.getByRole('region', { name: 'My skills' }).getByText('Loading…');
  await expect(said).toBeAttached({ timeout: 20_000 });
  const bone = said.locator('xpath=following-sibling::span[1]');
  const look = await bone.evaluate((el) => {
    const style = getComputedStyle(el);
    return {
      height: Math.round(el.getBoundingClientRect().height),
      column: style.gridColumnStart + ' / ' + style.gridColumnEnd,
    };
  });
  expect(look).toEqual({ height: 44, column: '1 / -1' });
  release();
});
