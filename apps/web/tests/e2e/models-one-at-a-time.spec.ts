// Task 33 part 2 (30-home-models-bugs-invites.md): one model at a time in each tab of the agent's model menu. Choosing
// another replaces it, choosing it again or "Agent selects" goes back to the agent choosing; one image and one video
// together are fine. Rows are radios; a tab with a model chosen has a dot (never a count over its icon), and nothing
// overlaps at the panel's narrowest width (320 px). An older chat with four pins shows the last of each kind and is
// not changed until the person changes something (the server's side, two pins of one kind sent straight to it, is
// test_one_model_a_time.py). Nothing is sent to a model. Pictures go to SCENE_SHOTS_DIR.

import { mkdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { expect, test, type Locator, type Page } from '@playwright/test';
import { signIn } from './signin';
import { watch } from './watch';

const HERE = dirname(fileURLToPath(import.meta.url));
const SHOTS = process.env.SCENE_SHOTS_DIR || join(HERE, '..', '..', 'test-results', 'shots');

const CATALOG = {
  kinds: ['image', 'video', 'audio'],
  default: '',
  workflows: [
    { id: 'image/@test_flux', kind: 'image', title: 'Flux 2 Pro', description: 'Sharp pictures.', featured: true },
    { id: 'image/@test_ideogram', kind: 'image', title: 'Ideogram 3', description: 'Pictures with lettering.' },
    { id: 'video/@test_wan', kind: 'video', title: 'Wan 3', description: 'Short clips.', featured: true },
    { id: 'video/@test_kling', kind: 'video', title: 'Kling 3', description: 'Longer clips.' },
    { id: 'audio/@test_voice', kind: 'audio', title: 'Voice 2', description: 'A voice over.' },
  ],
};

async function openAgent(page: Page, name: string, pins: string[] = []) {
  const place = (await (await page.request.post('/api/projects', { data: { name } })).json()) as {
    id: number;
    ref: string;
  };
  const id = 'tab1';
  const put = (board: string, data: unknown) =>
    page.request.put(`/api/boards/${board}?project=${place.id}`, { data: { project: place.id, data } });
  await put('agent', { tabs: [{ id, name: 'Agent 1', created: 1, updated: 1, spent: null }], open: [id], active: id });
  await put('agent-' + id, { runs: [], workflows: pins });
  await page.goto(`/canvas/${place.ref}`);
  await expect(page.getByRole('textbox', { name: 'Message' })).toBeVisible({ timeout: 15_000 });
  return {
    place,
    saved: async () =>
      (
        (await (await page.request.get(`/api/boards/agent-${id}?project=${place.id}`)).json()) as {
          data?: { workflows?: string[] };
        }
      ).data?.workflows,
  };
}

const modeButton = (page: Page) => page.getByRole('button', { name: /^(Lite|Pro|Ultra|Custom) mode: / });

async function openCustom(page: Page) {
  await modeButton(page).click();
  const menu = page.getByRole('menu');
  const custom = menu.getByRole('menuitemradio', { name: /^Custom/ });
  await expect(custom).toBeVisible();
  if ((await custom.getAttribute('aria-expanded')) !== 'true') await custom.click();
  await expect(menu.getByRole('searchbox')).toBeFocused();
  return menu;
}

const chosen = (menu: Locator) => menu.locator('[class*="pin-list"] [role="menuitemradio"][aria-checked="true"]');

/** No two of the tabs' parts (icon, name, dot) cover each other, and each stays inside its tab. */
async function noOverlap(menu: Locator) {
  const bad = await menu.getByRole('tablist').evaluate((list) => {
    const out: string[] = [];
    for (const tab of list.querySelectorAll('[role=tab]')) {
      const t = tab.getBoundingClientRect();
      const parts = [...tab.querySelectorAll('svg, span')].map((el) => [el, el.getBoundingClientRect()] as const);
      const text = [...tab.childNodes].filter((n) => n.nodeType === 3);
      for (const node of text) {
        const r = document.createRange();
        r.selectNodeContents(node);
        parts.push([tab, r.getBoundingClientRect()] as never);
      }
      for (const [, r] of parts) {
        if (r.left < t.left - 0.5 || r.right > t.right + 0.5) out.push(`${tab.textContent} spills out of its tab`);
      }
      for (let i = 0; i < parts.length; i++)
        for (let j = i + 1; j < parts.length; j++) {
          const a = parts[i][1];
          const b = parts[j][1];
          const w = Math.min(a.right, b.right) - Math.max(a.left, b.left);
          const h = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
          if (w > 0.5 && h > 0.5) out.push(`${tab.textContent}: two parts overlap`);
        }
    }
    return out;
  });
  expect(bad).toEqual([]);
}

test.beforeEach(async ({ page }) => {
  await signIn(page);
  await page.route(
    (url) => url.pathname === '/api/workflows',
    (route) => (route.request().method() === 'GET' ? route.fulfill({ json: CATALOG }) : route.fallback()),
  );
});

test('one model at a time in each tab: choose, replace, choose again, Agent selects; image and video together', async ({
  page,
}) => {
  const problems = watch(page);
  const { saved } = await openAgent(page, 'One model a tab');
  let menu = await openCustom(page);
  await menu.getByRole('tab', { name: 'Image' }).click();
  await menu.getByRole('menuitemradio', { name: /Flux/ }).click();
  await expect(chosen(menu)).toHaveCount(1);
  await expect(chosen(menu)).toContainText('Flux');
  await menu.getByRole('menuitemradio', { name: /Ideogram/ }).click(); // replaces Flux
  await expect(chosen(menu)).toHaveCount(1);
  await expect(chosen(menu)).toContainText('Ideogram');
  await menu.getByRole('menuitemradio', { name: /Ideogram/ }).click(); // again: back to the agent
  await expect(chosen(menu)).toHaveCount(1);
  await expect(chosen(menu)).toContainText('Agent selects');
  await menu.getByRole('menuitemradio', { name: /Flux/ }).click();
  await menu.getByRole('tab', { name: 'Video' }).click();
  await menu.getByRole('menuitemradio', { name: /Kling/ }).click();
  await menu.getByRole('menuitemradio', { name: /^Agent selects/ }).click(); // Agent selects clears the video choice
  await expect(chosen(menu)).toContainText('Agent selects');
  await menu.getByRole('menuitemradio', { name: /Wan/ }).click();
  // the tabs: a dot and a name for each kind chosen, the image one kept beside the video one
  await expect(menu.getByRole('tab', { name: 'Image, Flux 2 Pro chosen' })).toBeVisible();
  await expect(menu.getByRole('tab', { name: 'Video, Wan 3 chosen' })).toBeVisible();
  await expect(menu.getByTestId('pin-dot')).toHaveCount(2);
  await expect(menu.getByRole('tablist').getByText(/^\d+$/)).toHaveCount(0); // no count left on any tab
  // arrow keys still move between the rows
  await chosen(menu).focus();
  await page.keyboard.press('ArrowUp');
  await expect(menu.getByRole('menuitemradio', { name: /^Agent selects/ })).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(modeButton(page)).toHaveAccessibleName(/image and video model chosen for this chat$/);
  await expect.poll(saved).toEqual(['image/@test_flux', 'video/@test_wan']);
  menu = await openCustom(page);
  await menu.getByRole('tab', { name: /^Image/ }).click();
  await menu.getByRole('button', { name: 'Let the agent choose every model' }).click();
  await expect.poll(saved).toEqual([]);
  expect(problems.filter((p) => !p.includes('/api/agent/status'))).toEqual([]);
});

test('an older chat with four pins shows the last of each kind and is kept as it is until something changes', async ({
  page,
}) => {
  const four = ['video/@test_wan', 'image/@test_flux', 'video/@test_kling', 'image/@test_ideogram'];
  const { saved } = await openAgent(page, 'Four pins', four);
  const menu = await openCustom(page);
  await expect(menu.getByRole('tab', { name: 'Image, Ideogram 3 chosen' })).toBeVisible();
  await expect(menu.getByRole('tab', { name: 'Video, Kling 3 chosen' })).toBeVisible();
  await menu.getByRole('tab', { name: /^Video/ }).click();
  await expect(chosen(menu)).toHaveCount(1);
  await expect(chosen(menu)).toContainText('Kling');
  await page.keyboard.press('Escape');
  expect(await saved()).toEqual(four); // not changed by looking
  const again = await openCustom(page);
  await again.getByRole('tab', { name: /^Audio/ }).click();
  await again.getByRole('menuitemradio', { name: /Voice/ }).click();
  await expect.poll(saved).toEqual(['video/@test_kling', 'image/@test_ideogram', 'audio/@test_voice']);
});

for (const theme of ['dark', 'light'] as const) {
  test(`one chosen in each tab at the panel's narrowest width (${theme}): a dot each, nothing overlaps`, async ({
    page,
  }) => {
    mkdirSync(SHOTS, { recursive: true });
    await page.addInitScript(() => localStorage.setItem('scene.panel.width', '320'));
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.emulateMedia({ colorScheme: theme, reducedMotion: 'reduce' });
    await openAgent(page, `Narrow ${theme}`, ['image/@test_flux', 'video/@test_wan', 'audio/@test_voice']);
    const menu = await openCustom(page);
    for (const tab of ['Image', 'Video', 'Audio']) {
      await menu.getByRole('tab', { name: new RegExp('^' + tab) }).click();
      await expect(chosen(menu)).toHaveCount(1);
      await noOverlap(menu);
      await page.mouse.move(5, 5);
      await page.screenshot({ path: join(SHOTS, `models-one-each-${tab.toLowerCase()}-narrow-${theme}.png`) });
    }
    await expect(menu.getByTestId('pin-dot')).toHaveCount(3);
    await page.keyboard.press('Escape');
    // the picker's button: a dot, no number
    const button = modeButton(page);
    await expect(button.getByTestId('pin-dot')).toBeVisible();
    await expect(button).not.toContainText(/\d/);
  });
}
