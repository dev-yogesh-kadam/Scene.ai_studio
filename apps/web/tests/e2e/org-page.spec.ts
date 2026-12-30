// An organization's own page in the console (Task 31, 28-organization-page-models.md): opened from the list at its own
// address (refresh, Back, Forward and a new tab keep it), "No such organization." for an id that isn't one, no sideways
// scrolling at 1280 px; its Models choice (Both, ComfyUI models only, Paid API models only) saved after a question, and
// the Studio's Create picker following it. The test studio has no model provider, so one fake ComfyUI provider (an
// address nothing answers on, on this PC only) is put in its throwaway database for this file and removed after; no
// paid provider is added (its address is fixed, and its key would be checked against the real service).
// Pictures go to SCENE_SHOTS_DIR (else test-results/shots-org-page).

import { mkdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { expect, test, type Browser, type Page } from '@playwright/test';
import { CONSOLE } from '../../playwright.config';
import { ACCOUNTS } from './accounts';
import { runSql, testModels } from './db';
import { watch } from './watch';

const ADDRESS = { 'cf-connecting-ip': `198.51.100.${1 + Math.floor(Math.random() * 250)}` };
test.use({ extraHTTPHeaders: ADDRESS });
test.describe.configure({ mode: 'serial' });

const HERE = dirname(fileURLToPath(import.meta.url));
const SHOTS = process.env.SCENE_SHOTS_DIR || join(HERE, '..', '..', 'test-results', 'shots-org-page');
const THEMES = ['dark', 'light'] as const;
const ORG_NAME = `Kite Films ${Math.random().toString(36).slice(2, 6)}`;

let owner: Page;
let orgRef = '';
let providerId = 0;

async function console_(browser: Browser) {
  const desk = await (await browser.newContext({ extraHTTPHeaders: ADDRESS })).newPage();
  const { email, password } = ACCOUNTS.admin;
  const answer = await desk.request.post(CONSOLE + '/api/console/login', { data: { email, password } });
  expect(answer.ok()).toBe(true);
  return desk;
}

async function theme_(page: Page, theme: (typeof THEMES)[number]) {
  mkdirSync(SHOTS, { recursive: true });
  await page.emulateMedia({ colorScheme: theme, reducedMotion: 'reduce' });
  await page.evaluate((t) => {
    try {
      localStorage.setItem('scene.theme', t);
    } catch {
      /* private window */
    }
    document.documentElement.dataset.theme = t;
  }, theme);
  await page.waitForTimeout(150);
}

async function shot(page: Page, name: string, theme: (typeof THEMES)[number], full = true) {
  await theme_(page, theme);
  await page.screenshot({ path: join(SHOTS, `${name}-${theme}.png`), fullPage: full });
}

/** The Models section alone, in both themes. */
async function modelsShot(page: Page, name: string) {
  for (const theme of THEMES) {
    await theme_(page, theme);
    await page.getByTestId('org-models').screenshot({ path: join(SHOTS, `models-${name}-${theme}.png`) });
  }
}

const noSideways = (page: Page) =>
  page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth);

test.beforeAll(async ({ browser }) => {
  void testModels(false); // only this file's provider: the tests' fake provider's (paid) models would be listed too
  owner = await (await browser.newContext({ extraHTTPHeaders: ADDRESS })).newPage();
  const account = {
    email: `kite-${Date.now()}-${Math.random().toString(36).slice(2, 6)}@local.test`,
    name: 'Kite Owner',
    password: 'Org-page-2026-pass',
  };
  const made = await owner.request.post('/api/auth/register', { data: account });
  expect(made.ok(), await made.text()).toBe(true);
  const org = await owner.request.post('/api/orgs', { data: { name: ORG_NAME } });
  expect(org.ok(), await org.text()).toBe(true);
  orgRef = ((await org.json()) as { ref: string }).ref;
  // a new organization starts on ComfyUI models only (Task 34): this file's flow starts from Both, as Task 31 made it
  expect(runSql('SELECT model_source FROM organizations WHERE ref = %s', [orgRef])[0][0]).toBe('comfyui');
  runSql("UPDATE organizations SET model_source = 'both' WHERE ref = %s", [orgRef]);
  // one fake ComfyUI provider with a video and a picture model (nothing is ever sent: no job is made here)
  providerId = Number(
    runSql(
      "INSERT INTO providers (kind, name, base_url, active, priority) VALUES ('comfyui', 'Fake ComfyUI (tests)', " +
        "'http://127.0.0.1:9', 1, 0) RETURNING id",
    )[0][0],
  );
  const key = Number(
    runSql(
      "INSERT INTO provider_keys (provider_id, label, status, max_concurrent) VALUES (%s, 'No key', 'ok', 1) RETURNING id",
      [providerId],
    )[0][0],
  );
  const schema = (words: string) =>
    JSON.stringify({ type: 'object', required: ['prompt'], properties: { prompt: { type: 'string', title: words } } });
  for (const [id, name, capability] of [
    ['t31_h3', 'H3 (fake ComfyUI)', 'text_to_video'],
    ['t31_flux', 'Flux (fake ComfyUI)', 'image'],
  ]) {
    runSql(
      'INSERT INTO provider_models (provider_id, key_id, model_id, capability, name, input_schema, limits, pricing) ' +
        "VALUES (%s, %s, %s, %s, %s, %s::jsonb, '{}'::jsonb, '{}'::jsonb)",
      [providerId, key, id, capability, name, schema('Prompt')],
    );
  }
});

test.afterAll(async () => {
  await testModels(true);
  if (providerId) {
    runSql('DELETE FROM provider_models WHERE provider_id = %s', [providerId]);
    runSql('DELETE FROM provider_keys WHERE provider_id = %s', [providerId]);
    runSql('DELETE FROM providers WHERE id = %s', [providerId]);
  }
  if (orgRef) runSql("UPDATE organizations SET model_source = 'both' WHERE ref = %s", [orgRef]);
  await owner?.context().close();
});

test('an organization opens as its own page: refresh, Back, Forward and a new tab keep it; an unknown id says so', async ({
  browser,
}) => {
  const desk = await console_(browser);
  const problems = watch(desk);
  await desk.setViewportSize({ width: 1280, height: 860 });
  await desk.goto(`${CONSOLE}/organizations`);
  await desk.getByPlaceholder('Search organization').fill(orgRef);
  await expect(desk).toHaveURL(new RegExp(`/organizations\\?q=${orgRef}$`)); // the search is in the list's address
  await desk.getByRole('row', { name: new RegExp(orgRef) }).click();
  await expect(desk).toHaveURL(new RegExp(`/organizations/${orgRef}$`));
  const main = desk.getByRole('main');
  await expect(main.getByRole('heading', { name: ORG_NAME, level: 2 })).toBeVisible();
  await expect(main.getByTestId('org-ref')).toHaveText(orgRef);
  await expect(main.getByTestId('org-owner')).toContainText('Kite Owner');
  // Task 35A: People and Who used what are one People list
  for (const name of ['Models', 'People', 'Credit log'])
    await expect(main.getByRole('heading', { name, exact: true, level: 2 })).toBeVisible();
  await expect(main.getByRole('heading', { name: 'Who used what', exact: true })).toHaveCount(0);
  for (const tile of ['Balance', 'People', 'Used this month', 'Current plan'])
    await expect(main.getByText(tile, { exact: true }).first()).toBeVisible();
  await expect(desk.getByRole('heading', { name: 'Organizations', level: 1 })).toBeVisible(); // the section stays marked
  expect(await noSideways(desk)).toBe(true);
  // a refresh keeps it
  await desk.reload();
  await expect(main.getByRole('heading', { name: ORG_NAME, level: 2 })).toBeVisible();
  // Back: the list, with its search kept; Forward: the page again
  await desk.goBack();
  await expect(desk).toHaveURL(new RegExp(`/organizations\\?q=${orgRef}$`));
  await expect(desk.getByPlaceholder('Search organization')).toHaveValue(orgRef);
  await expect(desk.getByRole('row', { name: new RegExp(orgRef) })).toBeVisible();
  await desk.goForward();
  await expect(main.getByRole('heading', { name: ORG_NAME, level: 2 })).toBeVisible();
  // the link back keeps the search too
  await main.getByRole('link', { name: 'Organizations' }).click();
  await expect(desk).toHaveURL(new RegExp(`/organizations\\?q=${orgRef}$`));
  await expect(desk.getByPlaceholder('Search organization')).toHaveValue(orgRef);
  // a new tab at the address opens it
  const tab = await desk.context().newPage();
  await tab.goto(`${CONSOLE}/organizations/${orgRef}`);
  await expect(tab.getByRole('heading', { name: ORG_NAME, level: 2 })).toBeVisible();
  await tab.close();
  // an id that isn't one
  await desk.goto(`${CONSOLE}/organizations/ORGzzzzzzzzzzzzz`);
  await expect(desk.getByText('No such organization.')).toBeVisible();
  await expect(desk.getByRole('main').getByRole('link', { name: 'Organizations' })).toBeVisible();
  await desk.goto(`${CONSOLE}/organizations/not-an-id`);
  await expect(desk.getByText('No such organization.')).toBeVisible();
  expect(problems.filter((p) => !/404/.test(p))).toEqual([]);
  await desk.close();
});

async function pickerShows(page: Page) {
  await page.goto('/create');
  await page.getByRole('heading', { name: 'Create', level: 1 }).waitFor();
  await page.waitForLoadState('networkidle');
  return page;
}

async function choose(desk: Page, label: string) {
  const models = desk.getByTestId('org-models');
  await models.getByRole('radio', { name: label }).click();
  await models.getByRole('button', { name: 'Save' }).click();
  const question = desk.locator('dialog[open]');
  await expect(question).toContainText(`Change which models ${ORG_NAME} may use?`);
  await expect(question).toContainText(`→ ${label}.`);
  await question.getByRole('button', { name: 'Save' }).click();
  await expect(models.getByText(`Saved: ${label}`)).toBeVisible();
}

test('the Models choice is saved after a question and the Studio picker follows it', async ({ browser }) => {
  const desk = await console_(browser);
  const problems = watch(desk);
  await desk.setViewportSize({ width: 1920, height: 1080 });
  await desk.goto(`${CONSOLE}/organizations/${orgRef}`);
  const models = desk.getByTestId('org-models');
  await expect(models.getByRole('radio', { name: 'Both' })).toBeChecked();
  await expect(models.getByTestId('org-models-video')).toContainText('H3 (fake ComfyUI)');
  await expect(models).toContainText('Not covered by this choice');
  // the page, both themes, two widths
  for (const width of [1920, 1280]) {
    await desk.setViewportSize({ width, height: width === 1920 ? 1080 : 860 });
    expect(await noSideways(desk)).toBe(true);
    for (const theme of THEMES) await shot(desk, `page-${width}`, theme);
  }
  await desk.setViewportSize({ width: 1280, height: 860 });
  await modelsShot(desk, 'both');

  // Studio, Both: the ComfyUI video model is offered
  await pickerShows(owner);
  await expect(owner.getByRole('combobox', { name: 'Model' })).toContainText('H3 (fake ComfyUI)');
  for (const theme of THEMES) await shot(owner, 'studio-picker-both', theme, false);

  // ComfyUI only: the same models (they are ComfyUI's)
  await models.getByRole('radio', { name: 'ComfyUI models only' }).click();
  await expect(models.getByTestId('org-models-video')).toContainText('H3 (fake ComfyUI)');
  await choose(desk, 'ComfyUI models only');
  await modelsShot(desk, 'comfyui');
  await pickerShows(owner);
  await expect(owner.getByRole('combobox', { name: 'Model' })).toContainText('H3 (fake ComfyUI)');
  for (const theme of THEMES) await shot(owner, 'studio-picker-comfyui', theme, false);

  // Paid API only: no paid provider here, so every kind is empty, said before saving
  await models.getByRole('radio', { name: 'Paid API models only' }).click();
  await expect(models.getByTestId('org-models-empty')).toContainText('With this choice there is no video model.');
  await expect(models.getByTestId('org-models-empty')).toContainText('With this choice there is no image model.');
  await modelsShot(desk, 'paid-before-saving');
  await choose(desk, 'Paid API models only');
  await modelsShot(desk, 'paid');
  await pickerShows(owner);
  await expect(owner.getByText(`${ORG_NAME} has no video model available. Ask the Studio admin.`)).toBeVisible();
  for (const theme of THEMES) await shot(owner, 'studio-picker-paid', theme, false);

  // and back to Both: offered again
  await choose(desk, 'Both');
  await pickerShows(owner);
  await expect(owner.getByRole('combobox', { name: 'Model' })).toContainText('H3 (fake ComfyUI)');
  expect(problems).toEqual([]);
  await desk.close();
});
