// Paid models shown locked (Task 34, 31-locked-paid-models.md). A new organization starts on "ComfyUI models only";
// its people see the paid models after the others in the agent's model picker, gray with a lock, and choosing one (by
// mouse or by keyboard) opens "Purchase credits to use this model" and changes nothing: the Owner reads "Pick a plan and
// contact the Scene.ai team…", a Creator "Ask the Owner of … to purchase credits." A kind with only paid models says
// "These need purchased credits." The Create page's list keeps them in their own group, and picking one opens the same
// window. In the console, giving a plan offers "Also open paid models (change to Both)", ticked, and an open Create page
// follows at once.
//
// The test studio has no model provider: a fake ComfyUI provider and a fake paid one (kind openrouter, no key, an
// address nothing answers on) are put in its throwaway database for this file and removed after. Nothing is ever sent
// to a model: no job is made. Pictures (dark and light, the picker at its narrowest: a 390 px phone) go to
// SCENE_SHOTS_DIR (else test-results/shots-locked-models).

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
const SHOTS = process.env.SCENE_SHOTS_DIR || join(HERE, '..', '..', 'test-results', 'shots-locked-models');
const THEMES = ['dark', 'light'] as const;
const PHONE = { width: 390, height: 844 };
const ORG_NAME = `Lark Films ${Math.random().toString(36).slice(2, 6)}`;
const PAID = 'Paid Kite (fake)';
const COMFY = 'H3 Lark (fake ComfyUI)';
const VOICE = 'Paid Voice (fake)';

let owner: Page;
let creator: Page;
let orgRef = '';
let project = { id: 0, ref: '' };
const providers: number[] = [];
let planId = 0;

const account = (who: string) => ({
  email: `${who}-${Date.now()}-${Math.random().toString(36).slice(2, 6)}@local.test`,
  name: `Lark ${who}`,
  password: 'Locked-models-2026-pass',
});

async function newPerson(browser: Browser, who: string) {
  const page = await (await browser.newContext({ extraHTTPHeaders: ADDRESS })).newPage();
  const me = account(who);
  const made = await page.request.post('/api/auth/register', { data: me });
  expect(made.ok(), await made.text()).toBe(true);
  return { page, email: me.email };
}

function fakeProvider(kind: string, name: string, models: [string, string, string][]) {
  const id = Number(
    runSql(
      'INSERT INTO providers (kind, name, base_url, active, priority) VALUES (%s, %s, %s, 1, 0) RETURNING id',
      [kind, name, 'http://127.0.0.1:9'],
    )[0][0],
  );
  providers.push(id);
  const key = Number(
    runSql(
      "INSERT INTO provider_keys (provider_id, label, status, max_concurrent) VALUES (%s, 'No key', 'ok', 1) RETURNING id",
      [id],
    )[0][0],
  );
  const schema = JSON.stringify({
    type: 'object',
    required: ['prompt'],
    properties: { prompt: { type: 'string', title: 'Prompt' } },
  });
  for (const [model, title, capability] of models)
    runSql(
      'INSERT INTO provider_models (provider_id, key_id, model_id, capability, name, input_schema, limits, pricing) ' +
        "VALUES (%s, %s, %s, %s, %s, %s::jsonb, '{}'::jsonb, '{}'::jsonb)",
      [id, key, model, capability, title, schema],
    );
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

/** The project's canvas with one empty agent tab, its panel open, at phone width (the picker at its narrowest). */
async function openAgent(page: Page) {
  await page.setViewportSize(PHONE);
  await page.addInitScript(() => localStorage.setItem('scene.panel.last-tab', 'agent'));
  const id = 'tab1';
  const put = (board: string, data: unknown) =>
    page.request.put(`/api/boards/${board}?project=${project.id}`, { data: { project: project.id, data } });
  await put('agent', { tabs: [{ id, name: 'Agent 1', created: 1, updated: 1, spent: null }], open: [id], active: id });
  await put('agent-' + id, { runs: [], workflows: [] });
  await page.goto(`/canvas/${project.ref}`);
  await expect(page.getByRole('textbox', { name: 'Message' })).toBeVisible({ timeout: 15_000 });
}

/** The mode button's menu, Custom opened, on a kind's tab. */
async function openKind(page: Page, kind: 'Video' | 'Audio') {
  await page.getByRole('button', { name: / mode: / }).click();
  const custom = page.getByRole('menuitemradio', { name: /^Custom/ });
  if ((await custom.getAttribute('aria-expanded')) !== 'true') await custom.click();
  await page.getByRole('tab', { name: kind }).click();
}

const lockedRow = (page: Page, title: string) => page.locator('button[data-locked]', { hasText: title.split(' ').slice(0, 2).join(' ') });

async function popupSays(page: Page, ask: string, model = PAID) {
  const box = page.getByTestId('locked-model');
  await expect(box).toBeVisible();
  await expect(box.getByRole('heading', { name: 'Purchase credits to use this model' })).toBeVisible();
  await expect(box).toContainText(`${model} is a paid model. ${ORG_NAME} can use ComfyUI models now.`);
  await expect(box).toContainText(ask);
  await expect(box.getByTestId('locked-plans')).toHaveText('See plans');
  await expect(box.getByTestId('locked-close')).toHaveText('Close');
  return box;
}

test.beforeAll(async ({ browser }) => {
  void testModels(false); // only this file's providers: the tests' fake provider's (paid) models would be listed too
  const o = await newPerson(browser, 'owner');
  owner = o.page;
  const org = await owner.request.post('/api/orgs', { data: { name: ORG_NAME } });
  expect(org.ok(), await org.text()).toBe(true);
  orgRef = ((await org.json()) as { ref: string }).ref;
  project = (await (
    await owner.request.post('/api/projects', { data: { name: 'Lark film', org: orgRef } })
  ).json()) as typeof project;
  runSql("UPDATE projects SET org_open = 'creator' WHERE id = %s", [project.id]);
  const c = await newPerson(browser, 'creator');
  creator = c.page;
  runSql(
    "INSERT INTO organization_members (org_id, user_id, role, joined) SELECT o.id, u.id, 'member', now() " +
      'FROM organizations o, users u WHERE o.ref = %s AND u.email = %s',
    [orgRef, c.email],
  );
  fakeProvider('comfyui', 'Fake ComfyUI (tests)', [['t34_h3', COMFY, 'text_to_video']]);
  fakeProvider('openrouter', 'Fake paid (tests)', [
    ['t34_paid', PAID, 'text_to_video'],
    ['t34_voice', VOICE, 'speech'],
  ]);
});

test.afterAll(async () => {
  for (const id of providers) {
    runSql('DELETE FROM provider_models WHERE provider_id = %s', [id]);
    runSql('DELETE FROM provider_keys WHERE provider_id = %s', [id]);
    runSql('DELETE FROM providers WHERE id = %s', [id]);
  }
  if (planId) runSql('DELETE FROM credit_packages WHERE id = %s', [planId]);
  await testModels(true);
  await owner?.context().close();
  await creator?.context().close();
});

test('a new organization starts on ComfyUI models only; the console says so', async ({ browser }) => {
  expect(runSql('SELECT model_source FROM organizations WHERE ref = %s', [orgRef])[0][0]).toBe('comfyui');
  const desk = await (await browser.newContext({ extraHTTPHeaders: ADDRESS })).newPage();
  const { email, password } = ACCOUNTS.admin;
  expect((await desk.request.post(CONSOLE + '/api/console/login', { data: { email, password } })).ok()).toBe(true);
  await desk.goto(`${CONSOLE}/organizations/${orgRef}`);
  const models = desk.getByTestId('org-models');
  await expect(models.getByRole('radio', { name: 'ComfyUI models only' })).toBeChecked();
  await expect(models.getByTestId('org-models-new')).toHaveText('New organizations start on ComfyUI models only.');
  await desk.close();
});

for (const who of ['Owner', 'Creator'] as const) {
  test(`${who}: the agent's picker shows the paid models locked, and choosing one by mouse or keyboard opens the pop-up`, async () => {
    const page = who === 'Owner' ? owner : creator;
    const ask =
      who === 'Owner'
        ? 'Pick a plan and contact the Scene.ai team to open paid models.'
        : `Ask the Owner of ${ORG_NAME} to purchase credits.`;
    const problems = watch(page);
    await openAgent(page);
    await openKind(page, 'Video');
    const rows = page.locator('[data-row]');
    const names = await rows.allInnerTexts();
    const paidAt = names.findIndex((t) => t.includes('Paid Kite'));
    expect(paidAt).toBeGreaterThan(names.findIndex((t) => t.includes('H3 Lark'))); // after the ones it can use
    await expect(page.getByTestId('pick-locked')).toHaveText('Need purchased credits');
    const row = lockedRow(page, PAID);
    await expect(row).toHaveAttribute('title', 'Needs purchased credits');
    await expect(row).toHaveAttribute('aria-checked', 'false');
    for (const theme of THEMES) {
      await theme_(page, theme);
      await page.screenshot({ path: join(SHOTS, `picker-${who.toLowerCase()}-${theme}.png`) });
    }

    // by mouse: the pop-up, and nothing chosen
    await row.click();
    const box = await popupSays(page, ask);
    for (const theme of THEMES) {
      await theme_(page, theme);
      await page.screenshot({ path: join(SHOTS, `popup-${who.toLowerCase()}-${theme}.png`) });
    }
    await box.getByTestId('locked-close').click();
    await expect(page.getByTestId('locked-model')).toHaveCount(0);

    // by keyboard: down the list to it, then Enter
    await openKind(page, 'Video');
    await page.locator('[data-row]').first().focus();
    for (let i = 0; i < 12; i++) {
      if (await page.evaluate(() => document.activeElement?.hasAttribute('data-locked'))) break;
      await page.keyboard.press('ArrowDown');
    }
    expect(await page.evaluate(() => document.activeElement?.hasAttribute('data-locked'))).toBe(true);
    await page.keyboard.press('Enter');
    await popupSays(page, ask);
    await page.keyboard.press('Escape');
    await expect(page.getByTestId('locked-model')).toHaveCount(0);

    // a kind with only paid models: just those, with one line above
    // (another file's fake ComfyUI audio model may still be on in a full run: then the usual section's words)
    await openKind(page, 'Audio');
    await expect(lockedRow(page, VOICE)).toBeVisible();
    // Task 33: the model rows are radios now (one a tab); "Agent selects" is not a model
    const usable = await page
      .locator('[class*="pin-list"] [role=menuitemradio][data-row]:not([data-locked]):not([class*="pick-auto"])')
      .count();
    await expect(page.getByTestId('pick-locked')).toHaveText(
      usable ? 'Need purchased credits' : 'These need purchased credits.',
    );
    await expect(lockedRow(page, VOICE)).toBeVisible();
    for (const theme of THEMES) {
      await theme_(page, theme);
      await page.screenshot({ path: join(SHOTS, `picker-audio-${who.toLowerCase()}-${theme}.png`) });
    }
    await page.keyboard.press('Escape');
    // nothing pinned for the chat: the mode button counts no model
    await expect(page.getByRole('button', { name: / mode: / })).toHaveAttribute('title', /the agent chooses the rest/);
    expect(problems.filter((p) => !p.includes('/api/agent/status'))).toEqual([]);
  });
}

test('Create: the paid models in their own group, disabled; the button under the list opens the pop-up', async () => {
  const problems = watch(owner);
  await owner.setViewportSize({ width: 1280, height: 860 });
  await owner.goto('/create');
  await owner.getByRole('heading', { name: 'Create', level: 1 }).waitFor();
  const list = owner.getByRole('combobox', { name: 'Model' });
  await expect(list).toHaveValue('video/@t34_h3');
  const locked = list.locator('optgroup option');
  await expect(locked).toHaveText([`${PAID} (locked)`]);
  await expect(locked.first()).toBeDisabled();
  // the arrow keys of the closed list never land on it, and never open the pop-up
  await list.focus();
  await owner.keyboard.press('ArrowDown');
  await owner.keyboard.press('ArrowDown');
  await expect(owner.getByTestId('locked-model')).toHaveCount(0);
  await expect(list).toHaveValue('video/@t34_h3');
  await owner.getByTestId('locked-button').click();
  await popupSays(owner, 'Pick a plan and contact the Scene.ai team to open paid models.');
  for (const theme of THEMES) {
    await theme_(owner, theme);
    await owner.screenshot({ path: join(SHOTS, `create-popup-${theme}.png`) });
  }
  await owner.getByTestId('locked-close').click();
  await expect(list).toHaveValue('video/@t34_h3'); // nothing chosen
  // by keyboard: the button, then Enter
  await owner.getByTestId('locked-button').focus();
  await owner.keyboard.press('Enter');
  await expect(owner.getByTestId('locked-model')).toBeVisible();
  await owner.keyboard.press('Escape');
  expect(problems).toEqual([]);
});

test('the console gives a plan with "Also open paid models", and the open Create page follows at once', async ({
  browser,
}) => {
  const desk = await (await browser.newContext({ extraHTTPHeaders: ADDRESS })).newPage();
  const { email, password } = ACCOUNTS.admin;
  expect((await desk.request.post(CONSOLE + '/api/console/login', { data: { email, password } })).ok()).toBe(true);
  const made = await desk.request.post(CONSOLE + '/api/admin/pricing/packages', {
    data: { name: 'Lark plan', price_inr: 999, credits: 1000, bonus_credits: 0, active: true },
  });
  expect(made.ok(), await made.text()).toBe(true);
  planId = ((await made.json()) as { id: number }).id;
  await owner.goto('/create');
  const list = owner.getByRole('combobox', { name: 'Model' });
  await expect(list.locator('optgroup option')).toHaveCount(1);

  await desk.setViewportSize({ width: 1280, height: 860 });
  await desk.goto(`${CONSOLE}/organizations/${orgRef}`);
  await desk.getByRole('button', { name: 'Add or take credits' }).click();
  await desk.getByRole('radio', { name: 'From a plan' }).click();
  await desk.getByRole('radio', { name: /Lark plan/ }).check();
  const box = desk.getByTestId('dialog-open-models');
  await expect(box).toContainText('Also open paid models (change to Both)');
  await expect(box.getByRole('checkbox')).toBeChecked();
  for (const theme of THEMES) {
    await theme_(desk, theme);
    await desk.screenshot({ path: join(SHOTS, `console-plan-tick-${theme}.png`) });
  }
  await desk.getByRole('button', { name: /^Give Lark plan/ }).click();
  await expect(desk.getByTestId('org-models').getByText('Saved: Both')).toBeVisible();
  expect(runSql('SELECT model_source FROM organizations WHERE ref = %s', [orgRef])[0][0]).toBe('both');
  // the Create page, open all along: the paid model can be chosen now, nothing locked
  await expect(list.locator('optgroup option')).toHaveCount(0, { timeout: 15_000 });
  await expect(list.locator('option', { hasText: PAID })).toHaveCount(1);
  await expect(owner.getByTestId('locked-button')).toHaveCount(0);
  await desk.close();
  runSql("UPDATE organizations SET model_source = 'comfyui' WHERE ref = %s", [orgRef]);
});
