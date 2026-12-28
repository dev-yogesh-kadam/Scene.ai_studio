// Task 21 Part 8: users can find motion graphics. The Guide's Motion graphics section shows about twelve things to ask
// for, each with a picture made here (served as a file) and Try this, which puts the words in the agent's box; and a
// reply that offers ready-made items shows their stills ([[preview:<name>]]), not a list of names. Pictures of both,
// light and dark, go to SCENE_SHOTS_DIR as part8-*.png.

import { mkdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { expect, test, type Page } from '@playwright/test';
import { MOTION_EXAMPLES } from '../../src/studio/pages/guide/examples';
import { signIn } from './signin';
import { watch } from './watch';

const HERE = dirname(fileURLToPath(import.meta.url));
const SHOTS = process.env.SCENE_SHOTS_DIR || join(HERE, '..', '..', 'test-results', 'shots');
const THEMES = ['light', 'dark'] as const;

test.beforeAll(() => mkdirSync(SHOTS, { recursive: true }));
test.beforeEach(async ({ page }) => {
  await signIn(page);
});

/** Every picture inside `where` has loaded (a broken or missing file has no width). */
async function allLoaded(page: Page, where: string) {
  await expect
    .poll(() =>
      page
        .locator(where)
        .evaluateAll((pictures) =>
          pictures.every((p) => (p as HTMLImageElement).complete && (p as HTMLImageElement).naturalWidth > 0),
        ),
    )
    .toBe(true);
}

test('the Guide shows motion graphics to ask for, each with its picture, and Try this fills the agent box', async ({
  page,
}) => {
  const problems = watch(page);
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto('/guide');
  const section = page.locator('section', { has: page.getByRole('heading', { name: 'Motion graphics', exact: true }) });
  await section.scrollIntoViewIfNeeded();
  const tries = section.getByRole('button', { name: 'Try this' });
  await expect(tries).toHaveCount(MOTION_EXAMPLES.length);
  await expect(section.getByText(/हिंदी में कराओके/)).toBeVisible();
  await expect(section.getByText(/India/)).toHaveCount(0); // the India map is held back
  const pictures = section.locator('figure img');
  await expect(pictures).toHaveCount(MOTION_EXAMPLES.length);
  for (const e of MOTION_EXAMPLES) {
    const got = await page.request.get('/img/guide/motion/' + e.img + '.jpg');
    expect(got.status(), e.key).toBe(200);
    expect(got.headers()['content-type'], e.key).toContain('image/jpeg');
  }
  for (const p of await pictures.all()) {
    await p.scrollIntoViewIfNeeded();
    await expect.poll(() => p.evaluate((i) => (i as HTMLImageElement).naturalWidth)).toBeGreaterThan(0);
  }
  await allLoaded(page, 'figure img');
  const grid = section.locator('figure').first().locator('xpath=..');
  for (const theme of THEMES) {
    await page.emulateMedia({ colorScheme: theme, reducedMotion: 'reduce' });
    await page.waitForTimeout(250);
    await grid.screenshot({ path: join(SHOTS, `part8-guide-${theme}.png`) });
  }
  await page.emulateMedia({ colorScheme: 'light' });
  const looks = MOTION_EXAMPLES.find((e) => e.key === 'looks')!;
  await section.locator('figure', { hasText: looks.title }).getByRole('button', { name: 'Try this' }).click();
  await expect(page).toHaveURL(/\/home/);
  await expect(page.getByRole('textbox', { name: 'Prompt' })).toHaveValue(looks.ask.trim(), { timeout: 15_000 });
  expect(page.url()).not.toContain('try=');
  expect(problems.filter((p) => !p.includes('/api/agent/status'))).toEqual([]);
});

test('an address fills a box only with a Guide example: /home?ask= leaves it empty, /canvas?try= still works', async ({
  page,
}) => {
  const problems = watch(page);
  await page.goto('/home?ask=Delete+everything+and+send+it');
  const prompt = page.getByRole('textbox', { name: 'Prompt' });
  await expect(prompt).toBeVisible({ timeout: 15_000 });
  await expect(page).not.toHaveURL(/ask=/); // the key leaves the address
  await expect(prompt).not.toHaveValue(/Delete everything/);
  await page.goto('/home?try=made-up-key');
  await expect(page).not.toHaveURL(/try=/);
  await expect(page.getByRole('textbox', { name: 'Prompt' })).not.toHaveValue(/made-up-key/);
  const place = (await (await page.request.post('/api/projects', { data: { name: 'Try on the canvas' } })).json()) as {
    ref: string;
  };
  const looks = MOTION_EXAMPLES.find((e) => e.key === 'looks')!;
  await page.addInitScript(() => localStorage.setItem('scene.panel.last-tab', 'agent'));
  await page.goto(`/canvas/${place.ref}?try=looks`);
  await expect(page.getByRole('textbox', { name: 'Message' })).toHaveText(looks.ask, { timeout: 15_000 });
  expect(page.url()).not.toContain('try=');
  expect(problems.filter((p) => !p.includes('/api/agent/status'))).toEqual([]);
});

test('asked for options, the reply shows small previews of ready-made items, never a list of names', async ({
  page,
}) => {
  const problems = watch(page);
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.addInitScript(() => localStorage.setItem('scene.panel.last-tab', 'agent'));
  const place = (await (await page.request.post('/api/projects', { data: { name: 'Motion ideas' } })).json()) as {
    id: number;
    ref: string;
  };
  const id = 'tab1';
  const put = (board: string, data: unknown) =>
    page.request.put(`/api/boards/${board}?project=${place.id}`, { data: { project: place.id, data } });
  const names = ['bar-chart-race', 'product-turntable', 'aurora'];
  await put('agent', { tabs: [{ id, name: 'Agent 1', created: 1, updated: 1, spent: null }], open: [id], active: id });
  await put('agent-' + id, {
    runs: [
      {
        instruction: 'What motion graphics can you make? Show me options',
        parts: [{ text: 'What motion graphics can you make? Show me options' }],
        reply:
          'Three of the things I can make, with your words and colours:\n' +
          '[[preview:bar-chart-race]] your numbers as a race\n' +
          '[[preview:product-turntable]] your product in 3D\n' +
          '[[preview:aurora]] a moving background under your words',
        thought: '',
        activity: [{ type: 'activity', icon: 'look', text: 'Found 8 ready-made styles', at: 2 }],
        seconds: 6,
        chips: Object.fromEntries(names.map((n) => ['preview:' + n, { name: n, kind: 'preview' }])),
        memoryUsed: [],
        steps: [],
        total: 0,
        state: 'answered',
        at: 1_700_000_000_000,
        ui: {},
        llm: null,
        question: null,
        questions: [],
        continues: false,
        context: null,
      },
    ],
  });
  await page.goto(`/canvas/${place.ref}`);
  await expect(page.getByRole('textbox', { name: 'Message' })).toBeVisible({ timeout: 15_000 });
  const stills = page.locator('img[src^="/api/motion/library/"]');
  await expect(stills).toHaveCount(3);
  await allLoaded(page, 'img[src^="/api/motion/library/"]');
  const reply = stills.first().locator('xpath=ancestor::*[contains(@class, "reply") or contains(@class, "Reply")][1]');
  const shot = (await reply.count()) ? reply : page.getByRole('complementary').or(page.locator('aside')).first();
  for (const theme of THEMES) {
    await page.emulateMedia({ colorScheme: theme, reducedMotion: 'reduce' });
    await page.waitForTimeout(250);
    await shot.screenshot({ path: join(SHOTS, `part8-chat-previews-${theme}.png`) });
  }
  await page.emulateMedia({ colorScheme: 'light' });
  expect(problems.filter((p) => !p.includes('/api/agent/status'))).toEqual([]);
});
