// Task 35A (docs/tasks/2026-12-25/32-console-and-org-pages.md, fixes 6 to 16): a tidier admin console. Each panel that
// became a page opens at its address, keeps it on refresh and Back, and links back keeping the list's filters; every
// removed section's old address lands in its new place; the filters are in the address; the credit log's count equals
// the server's for the same filter, and its Export CSV follows it; staff roles see the sections they saw (Credits under
// Organizations); a provider's key never reaches the page beyond its last four; Site media uploads in each place, and
// no "Add from library" is left. The test studio has no model provider: one fake ComfyUI provider (an address nothing
// answers on) with a key whose secret is a marker is put in its throwaway database for this file and removed after.
// Pictures go to SCENE_SHOTS_DIR (else test-results/shots-35a), dark and light, 1920 and 1280 px wide.

import { mkdirSync } from 'node:fs';
import { join } from 'node:path';
import { expect, test, type Browser, type Page } from '@playwright/test';
import { CONSOLE } from '../../playwright.config';
import { ACCOUNTS } from './accounts';
import { runSql, testModels } from './db';
import { watch } from './watch';

const ADDRESS = { 'cf-connecting-ip': `198.51.100.${1 + Math.floor(Math.random() * 250)}` };
test.use({ extraHTTPHeaders: ADDRESS });
test.describe.configure({ mode: 'default' }); // independent tests: one failing does not skip the rest

const SHOTS = process.env.SCENE_SHOTS_DIR || join('test-results', 'shots-35a');
const SECRET = 'sk-T35A-NEVER-SHOWN-9f8e7d6c5b4aWXYZ';
const FINANCE = {
  email: `t35a-finance-${Date.now()}@local.test`,
  name: 'Fin Ance',
  password: 'Finance-35a-2026-pass',
};
const PNG = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAEAAAAAwCAIAAAAuKetIAAAAZ0lEQVR4nNXOQREAIAzAsFI1868CWYjgsWsU5NwZyiRO4iRO4iRO4iRO4iRO4iRO4iRO4iRO4iRO4iRO4iRO4iRO4iRO4iRO4iRO4iRO4iRO4iRO4iRO4iRO4iRO4iRO4iRO4twO/HqC0gF4n7H/GAAAAABJRU5ErkJggg==',
  'base64',
);

let providerId = 0;
let keyId = 0;

const main = (page: Page) => page.getByRole('main');

async function desk(browser: Browser, who = ACCOUNTS.admin) {
  const page = await (await browser.newContext({ extraHTTPHeaders: ADDRESS })).newPage();
  const answer = await page.request.post(CONSOLE + '/api/console/login', {
    data: { email: who.email, password: who.password },
  });
  expect(answer.ok(), await answer.text()).toBe(true);
  return page;
}

/** The page as it is, at 1920 and 1280 px, dark and light. */
async function shots(page: Page, name: string) {
  mkdirSync(SHOTS, { recursive: true });
  const was = page.viewportSize();
  for (const width of [1920, 1280]) {
    await page.setViewportSize({ width, height: 1000 });
    for (const theme of ['dark', 'light'] as const) {
      await page.emulateMedia({ colorScheme: theme, reducedMotion: 'reduce' });
      await page.evaluate((t) => {
        document.documentElement.dataset.theme = t;
      }, theme);
      await page.waitForTimeout(120);
      await page.screenshot({ path: join(SHOTS, `${name}-${width}-${theme}.png`), fullPage: true });
    }
  }
  if (was) await page.setViewportSize(was);
}

/** The data rows of a CSV file (a quoted cell may hold a line break). */
function csvRows(text: string) {
  let rows = 0;
  let quoted = false;
  let filled = false;
  for (const ch of text) {
    if (ch === '"') quoted = !quoted;
    if (ch === '\n' && !quoted) {
      if (filled) rows += 1;
      filled = false;
    } else if (ch !== '\r') filled = true;
  }
  if (filled) rows += 1;
  return Math.max(0, rows - 1); // less its header
}

const noSideways = (page: Page) =>
  page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth);

test.beforeAll(() => {
  void testModels(false); // only this file's provider: the tests' fake provider's (paid) models would be listed too
  providerId = Number(
    runSql(
      "INSERT INTO providers (kind, name, base_url, active, priority) VALUES ('comfyui', 'Zoro 35A (tests)', " +
        "'http://127.0.0.1:9', 1, 0) RETURNING id",
    )[0][0],
  );
  // a key whose stored secret is a marker: it must never reach the page (only its label and last 4 do)
  keyId = Number(
    runSql(
      "INSERT INTO provider_keys (provider_id, label, secret, last4, status, max_concurrent) VALUES (%s, 'Studio key', %s, 'WXYZ', 'ok', 1) RETURNING id",
      [providerId, SECRET],
    )[0][0],
  );
  const schema = JSON.stringify({ type: 'object', required: ['prompt'], properties: { prompt: { type: 'string' } } });
  for (const [id, name, capability] of [
    ['t35a_minimax', 'MiniMax H3 (35A)', 'text_to_video'],
    ['t35a_flux', 'Flux (35A)', 'image'],
  ])
    runSql(
      'INSERT INTO provider_models (provider_id, key_id, model_id, capability, name, input_schema, limits, pricing) ' +
        "VALUES (%s, %s, %s, %s, %s, %s::jsonb, '{}'::jsonb, '{}'::jsonb)",
      [providerId, keyId, id, capability, name, schema],
    );
});

test.afterAll(async () => {
  await testModels(true);
  if (providerId) {
    runSql('DELETE FROM provider_models WHERE provider_id = %s', [providerId]);
    runSql('DELETE FROM provider_keys WHERE provider_id = %s', [providerId]);
    runSql('DELETE FROM providers WHERE id = %s', [providerId]);
  }
});

test('the menu after 35A, and every removed section opens its new place', async ({ browser }) => {
  const page = await desk(browser);
  const problems = watch(page);
  await page.goto(`${CONSOLE}/overview`);
  const menu = page.getByRole('navigation', { name: 'Sections' });
  await expect(menu.getByRole('link')).toHaveText([
    'Overview',
    /^Jobs/,
    /^System/,
    'Users',
    'Organizations',
    'Moderation',
    'Pricing',
    'Economics',
    'Models',
    'Agent',
    'Skills',
    'Site media',
    'APIs & servers',
    'Roles',
    'Audit log',
    'Settings',
  ]);
  for (const [old, now] of [
    ['credits', /\/organizations\?tab=log$/],
    ['showcase', /\/sitemedia\?tab=home$/],
    ['sessions', /\/agent\?tab=sessions$/],
    ['library', /\/users$/],
    ['projects', /\/organizations$/],
    ['servers', /\/endpoints$/],
  ] as const) {
    await page.goto(`${CONSOLE}/${old}`);
    await expect(page, old).toHaveURL(now);
    await expect(main(page).locator('p.error')).toHaveCount(0); // a failed answer (a 0 balance is drawn .error too)
  }
  await page.goto(`${CONSOLE}/sessions/SESabcdefghijklm`); // one session keeps its address, in the Agent section
  await expect(page).toHaveURL(/\/sessions\/SESabcdefghijklm$/);
  await expect(page.getByRole('heading', { name: 'Agent', level: 1 })).toBeVisible();
  expect(problems.filter((p) => !p.includes('/api/admin/sessions/'))).toEqual([]);
  await page.context().close();
});

test('Organizations: tiles, two tabs at their addresses, Deleted as a filter, Add credits asks for the organization', async ({
  browser,
}) => {
  const page = await desk(browser);
  await page.goto(`${CONSOLE}/organizations`);
  const tiles = main(page).getByTestId('credit-tiles');
  for (const t of ['Held by organizations', 'Spent', 'Added by admins'])
    await expect(tiles.getByText(t, { exact: true })).toBeVisible();
  await expect(tiles.getByText("People's old credits")).toHaveCount(0);
  await main(page).getByRole('button', { name: 'Deleted', exact: true }).click();
  await expect(page).toHaveURL(/\/organizations\?show=deleted$/);
  await expect(main(page).getByTestId('deleted-orgs')).toBeVisible();
  await page.reload();
  await expect(main(page).getByTestId('deleted-orgs')).toBeVisible();
  await main(page).getByRole('button', { name: 'Active', exact: true }).click();

  await main(page).getByRole('button', { name: 'Add credits' }).click();
  const picker = page.locator('dialog[open]');
  await picker.getByPlaceholder('Search organization').fill("E2E user's");
  await picker.getByText("E2E user's team").click();
  const dialog = page.locator('dialog[open]');
  await expect(dialog.getByLabel('Amount')).toBeVisible(); // the window of the organization's page
  await expect(dialog.getByText('From a plan')).toBeVisible();
  await dialog.getByRole('button', { name: 'Cancel' }).click();

  // the Credit log tab: its filters in the address, a refresh keeps them, the count is the server's
  await main(page).getByRole('button', { name: 'Credit log', exact: true }).click();
  await expect(page).toHaveURL(/\/organizations\?tab=log$/);
  const log = main(page).getByTestId('credit-log');
  await log.getByRole('button', { name: 'By admins' }).click();
  await log.getByRole('button', { name: '7 days' }).click();
  await expect(page).toHaveURL(/tab=log/);
  await expect(page).toHaveURL(/reason=admin\+grant/);
  await expect(page).toHaveURL(/period=7d/);
  await page.reload();
  await expect(log.getByRole('button', { name: '7 days' })).toHaveAttribute('aria-pressed', 'true');
  const asked = (await (
    await page.request.get(`${CONSOLE}/api/admin/credits?reason=admin+grant&period=7d`)
  ).json()) as { total: number; summary: unknown };
  await expect(log.getByTestId('credit-log-count')).toContainText(`${asked.total} change`);
  // the tiles are the Credits page's: the same summary whatever the filter
  const all = (await (await page.request.get(`${CONSOLE}/api/admin/credits`)).json()) as { summary: unknown };
  expect(asked.summary).toEqual(all.summary);
  // Export CSV follows the filter: as many rows as the count
  const href = await log.getByTestId('credits-export').getAttribute('href');
  expect(href).toContain('reason=admin+grant');
  expect(href).toContain('period=7d');
  const csv = await (await page.request.get(CONSOLE + href)).text();
  expect(csvRows(csv)).toBe(asked.total);
  // a custom range
  await log.getByRole('button', { name: 'From… to…' }).click();
  await log.getByLabel('From').fill('2026-01-01');
  await expect(page).toHaveURL(/start=2026-01-01/);
  expect(await noSideways(page)).toBe(true);
  await shots(page, 'credit-log');
  await page.context().close();
});

test("an organization's page: one People list, a person opens their page on their use there, the log's date filter", async ({
  browser,
}) => {
  const page = await desk(browser);
  await page.goto(`${CONSOLE}/organizations`);
  await main(page).getByText("E2E user's team").click();
  await expect(page).toHaveURL(/\/organizations\/ORG[A-Za-z0-9]{13}$/);
  const orgUrl = page.url();
  const people = main(page).getByTestId('org-people');
  await expect(people.getByRole('columnheader')).toHaveText(['Person', 'Role', 'Used today', 'Used this month']);
  await expect(main(page).getByRole('heading', { name: 'Who used what' })).toHaveCount(0);
  const orgLog = main(page).getByTestId('org-credit-log');
  await orgLog.getByRole('button', { name: 'Today' }).click();
  await expect(page).toHaveURL(/period=today/);
  await expect(orgLog.getByRole('button', { name: 'Before organizations' })).toHaveCount(0);
  await shots(page, 'org-page');

  await people.getByText('e2e-user@local.test').click();
  await expect(page).toHaveURL(/\/users\/\d+\?org=ORG[A-Za-z0-9]{13}$/);
  const use = main(page).getByTestId('use-in-org');
  await expect(use.getByRole('heading', { name: "Use in E2E user's team" })).toBeVisible();
  await expect(use.getByRole('columnheader')).toHaveText(['Model', 'Credits', 'Our cost', 'Times', 'Last']);
  await page.reload(); // its address keeps it
  await expect(main(page).getByTestId('use-in-org')).toBeVisible();
  expect(await noSideways(page)).toBe(true);
  await shots(page, 'user-page-in-org');
  await main(page).getByTestId('back-link').click();
  await expect(page).toHaveURL(/\/organizations\/ORG[A-Za-z0-9]{13}\?period=today$/);
  expect(page.url().startsWith(orgUrl)).toBe(true);
  await page.goBack();
  await expect(page).toHaveURL(/\/users\/\d+\?org=/);
  await page.context().close();
});

test("a person's page: by address, refresh and Back; its items open in the viewer; no sideways scroll", async ({
  browser,
}) => {
  const page = await desk(browser);
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto(`${CONSOLE}/users?show=`);
  await main(page).getByPlaceholder('Search name or email').fill('e2e-user');
  await expect(page).toHaveURL(/q=e2e-user/);
  await main(page).getByText('e2e-user@local.test').click();
  await expect(page).toHaveURL(/\/users\/\d+$/);
  const person = main(page).getByTestId('user-page');
  for (const words of ['Organizations', 'Account', 'Latest items', 'Latest jobs', 'Credit history'])
    await expect(person.getByRole('heading', { name: words })).toBeVisible();
  for (const name of ['Set password', 'Disable account'])
    await expect(person.getByRole('button', { name })).toBeVisible();
  expect(await noSideways(page)).toBe(true);
  await page.reload();
  await expect(main(page).getByTestId('user-page')).toBeVisible();
  const items = person.getByRole('button', { name: /^Open / });
  if (await items.count()) {
    await items.first().click();
    await expect(page.locator('dialog[aria-label="Viewer"][open]')).toBeVisible();
    await page.keyboard.press('Escape');
  }
  await page.goBack();
  await expect(page).toHaveURL(/\/users\?q=e2e-user$/);
  await page.goto(`${CONSOLE}/users/99999999`);
  await expect(main(page).getByText('No such user.')).toBeVisible();
  await page.context().close();
});

test('Jobs: Organization and Project filters with their columns, in the address, and Export CSV follows them', async ({
  browser,
}) => {
  const page = await desk(browser);
  await page.goto(`${CONSOLE}/jobs`);
  await expect(page).toHaveURL(/\/jobs$/);
  await main(page).getByRole('button', { name: 'All', exact: true }).click();
  await expect(main(page).getByRole('columnheader', { name: 'Organization' })).toBeVisible();
  await expect(main(page).getByRole('columnheader', { name: 'Project' })).toBeVisible();
  await expect(main(page).getByLabel('Project')).toBeDisabled();
  const org = main(page).getByLabel('Organization');
  await org.selectOption({ label: "E2E user's team" });
  await expect(page).toHaveURL(/org=ORG[A-Za-z0-9]{13}/);
  await expect(main(page).getByLabel('Project')).toBeEnabled();
  await page.reload();
  await expect(main(page).getByLabel('Organization')).toHaveValue(/^ORG/);
  const href = await main(page).getByTestId('jobs-export').getAttribute('href');
  expect(href).toMatch(/org=ORG[A-Za-z0-9]{13}/);
  const listed = (await (
    await page.request.get(`${CONSOLE}/api/admin/jobs?${new URL(CONSOLE + href).searchParams.toString()}`)
  ).json()) as { total: number };
  const csv = await (await page.request.get(CONSOLE + href)).text();
  expect(csvRows(csv)).toBe(listed.total);
  await org.selectOption('none');
  await expect(page).toHaveURL(/org=none/);
  await shots(page, 'jobs');
  await page.context().close();
});

test("Models: the type filter with counts in the address, and a model's page by address, refresh and Back", async ({
  browser,
}) => {
  const page = await desk(browser);
  await page.goto(`${CONSOLE}/workflows`);
  const types = main(page).getByTestId('model-types');
  await expect(types.getByRole('button', { name: /^All · \d+$/ })).toBeVisible();
  await types.getByRole('button', { name: /^Image · \d+$/ }).click();
  await expect(page).toHaveURL(/type=image/);
  await page.reload();
  await expect(
    main(page)
      .getByTestId('model-types')
      .getByRole('button', { name: /^Image/ }),
  ).toHaveAttribute('aria-pressed', 'true');
  await main(page).getByText('Flux (35A)').click();
  await expect(page).toHaveURL(/\/workflows\/image%2F/);
  const model = main(page).getByTestId('model-page');
  for (const name of ['Offered to', 'In the model picker', 'Resolutions', 'Try it', 'About it'])
    await expect(model.getByRole('heading', { name })).toBeVisible();
  await page.reload();
  await expect(main(page).getByTestId('model-page').getByRole('heading', { name: 'Flux (35A)' })).toBeVisible();
  await shots(page, 'model-page');
  await main(page).getByTestId('back-link').click();
  await expect(page).toHaveURL(/\/workflows\?type=image$/);
  await page.goBack();
  await expect(page).toHaveURL(/\/workflows\/image%2F/);
  await page.goto(`${CONSOLE}/workflows/nope%2Fnothing`);
  await expect(main(page).getByText('No such model.')).toBeVisible();
  await page.context().close();
});

test("APIs & servers: short cards, What makes what's search and filters, a provider's page; the key never reaches the page", async ({
  browser,
}) => {
  const page = await desk(browser);
  const bodies: string[] = [];
  page.on('response', async (r) => {
    if (r.url().includes('/api/')) bodies.push(await r.text().catch(() => ''));
  });
  await page.goto(`${CONSOLE}/endpoints`);
  const tile = main(page).getByTestId(`tile-${providerId}`);
  await expect(tile.getByTestId(`tile-${providerId}-line`)).toHaveText('2 models · 1 key');
  await expect(tile.getByRole('button', { name: 'Switch off' })).toBeVisible();
  for (const id of ['claude', 'comfyui', 'render', 'langfuse'])
    await expect(main(page).getByTestId(`tile-${id}`)).toBeVisible();
  const table = main(page).getByTestId('what-makes-what');
  await table.getByPlaceholder('Search model, work or provider').fill('minimax');
  await expect(table.getByRole('cell', { name: 'MiniMax H3 (35A)' })).toBeVisible();
  await expect(table.getByRole('cell', { name: 'Flux (35A)' })).toHaveCount(0);
  await expect(table.getByRole('row').filter({ hasText: 'MiniMax H3 (35A)' })).toContainText('Zoro 35A (tests)');
  await table.getByLabel('Has a key').selectOption('no');
  await expect(table.getByRole('cell', { name: 'MiniMax H3 (35A)' })).toHaveCount(0);
  await table.getByLabel('Has a key').selectOption('');
  await shots(page, 'apis-and-servers');

  await tile.getByRole('link', { name: 'Open' }).click();
  await expect(page).toHaveURL(new RegExp(`/endpoints/${providerId}$`));
  const card = main(page).getByTestId(`provider-${providerId}`);
  await expect(card.getByText('…WXYZ')).toBeVisible();
  for (const name of ['Test', 'Edit', 'Switch off', 'Remove'])
    await expect(card.getByRole('button', { name }).first()).toBeVisible();
  const models = card.getByTestId(`provider-models-${providerId}`);
  await models.getByText(/^Video \(1\)$/).click();
  await expect(models.getByText('MiniMax H3 (35A)')).toBeVisible();
  await page.reload();
  await expect(main(page).getByTestId(`provider-${providerId}`)).toBeVisible();
  await shots(page, 'provider-page');
  expect(await page.content()).not.toContain(SECRET);
  expect(bodies.join('\n')).not.toContain(SECRET);
  expect(bodies.join('\n')).not.toContain('NEVER-SHOWN');
  await main(page).getByTestId('back-link').click();
  await expect(page).toHaveURL(/\/endpoints$/);
  await page.goto(`${CONSOLE}/endpoints/987654`);
  await expect(main(page).getByText('No such provider.')).toBeVisible();
  await page.context().close();
});

test('Site media: Landing and Home tabs, each place says where it shows with a Preview, uploads in each, no Add from library', async ({
  browser,
}) => {
  const page = await desk(browser);
  await page.goto(`${CONSOLE}/sitemedia`);
  await expect(page).toHaveURL(/\/sitemedia$/);
  const groups = main(page).locator('section');
  await expect(main(page).getByRole('heading', { name: 'Landing · hero scenes' })).toBeVisible();
  await expect(main(page).getByRole('heading', { name: 'Home · Welcome wall' })).toHaveCount(0);
  for (const place of await groups.all()) {
    await expect(place.getByTestId('place-shows')).toContainText('Shows on:');
    await expect(place.getByRole('link', { name: /^Preview / })).toHaveAttribute('target', '_blank');
  }
  // an upload in a landing place, then deleted
  await main(page).getByLabel('Upload to Landing · the same face in three shots').setInputFiles({
    name: 'face.png',
    mimeType: 'image/png',
    buffer: PNG,
  });
  const face = main(page).getByRole('region', { name: 'Landing · the same face in three shots' });
  await expect(face.getByText('1 of 3')).toBeVisible();
  await shots(page, 'site-media-landing');
  await face
    .getByRole('button', { name: /^Delete/ })
    .first()
    .click();
  await page.locator('dialog[open]').getByRole('button', { name: 'OK' }).click();
  await expect(face.getByText('0 of 3')).toBeVisible();

  await main(page).getByRole('button', { name: 'Home', exact: true }).click();
  await expect(page).toHaveURL(/\/sitemedia\?tab=home$/);
  for (const heading of [
    'Home · Screening Room hero',
    'Home · Welcome wall',
    'Home · First Steps examples',
    'Home · Made on Scene.ai',
  ])
    await expect(main(page).getByRole('heading', { name: heading })).toBeVisible();
  await expect(main(page).getByRole('heading', { name: 'Landing · hero scenes' })).toHaveCount(0);
  await expect(main(page).getByText('Add from library')).toHaveCount(0);
  await expect(main(page).getByTestId('showcase-shows')).toContainText('Shows on: Home');
  await main(page).getByLabel('Upload to Home · Welcome wall').setInputFiles({
    name: 'wall.png',
    mimeType: 'image/png',
    buffer: PNG,
  });
  const wall = main(page).getByRole('region', { name: 'Home · Welcome wall' });
  await expect(wall.getByText(/^1 of /)).toBeVisible();
  await main(page).getByLabel('Upload to Made on Scene.ai').setInputFiles({
    name: 'made-here.png',
    mimeType: 'image/png',
    buffer: PNG,
  });
  await expect(main(page).getByLabel('Name')).toHaveValue(/made-here/);
  await page.reload();
  await expect(main(page).getByLabel('Name')).toHaveValue(/made-here/);
  await shots(page, 'site-media-home');
  // tidy: the two uploads go
  await wall
    .getByRole('button', { name: /^Delete/ })
    .first()
    .click();
  await page.locator('dialog[open]').getByRole('button', { name: 'OK' }).click();
  await main(page).getByRole('button', { name: 'Remove', exact: true }).click();
  await page.locator('dialog[open]').getByRole('button', { name: 'OK' }).click();
  await expect(main(page).getByText('Nothing here yet')).toBeVisible();
  await page.context().close();
});

test('Agent: five tabs at their addresses (Skills since Task 37); the Failed tile opens the failed calls; Sessions is an admin tab', async ({
  browser,
}) => {
  const page = await desk(browser);
  await page.goto(`${CONSOLE}/agent`);
  const tabs = main(page).getByTestId('section-tabs');
  await expect(tabs.getByRole('button')).toHaveText(['Overview', 'Sessions', 'Runs', 'Settings', 'Skills']);
  await main(page).getByTestId('failed-tile').click();
  await expect(main(page).getByTestId('failed-calls')).toBeVisible();
  await tabs.getByRole('button', { name: 'Sessions' }).click();
  await expect(page).toHaveURL(/\/agent\?tab=sessions$/);
  await expect(main(page).getByRole('heading', { name: 'Claude sessions' })).toBeVisible();
  await page.reload();
  await expect(main(page).getByRole('heading', { name: 'Claude sessions' })).toBeVisible();
  await tabs.getByRole('button', { name: 'Runs' }).click();
  await expect(main(page).getByTestId('agent-runs')).toBeVisible();
  await page.goBack(); // the tab changes the address in place: Back leaves the section
  await shots(page, 'agent');
  await page.context().close();
});

test('a Finance staff member sees Organizations with the Credit log only, and nothing it could not read before', async ({
  browser,
}) => {
  const admin = await desk(browser);
  const studio = await (await browser.newContext({ extraHTTPHeaders: ADDRESS })).newPage();
  const made = await studio.request.post('/api/auth/register', { data: FINANCE });
  expect(made.ok(), await made.text()).toBe(true);
  const id = ((await made.json()) as { id: number }).id;
  expect((await admin.request.put(`${CONSOLE}/api/admin/users/${id}`, { data: { role: 'finance' } })).ok()).toBe(true);
  const page = await desk(browser, FINANCE);
  await page.goto(`${CONSOLE}/overview`);
  const menu = page.getByRole('navigation', { name: 'Sections' });
  await expect(menu.getByRole('link')).toHaveText([
    'Overview',
    /^Jobs/,
    'Users',
    'Organizations',
    'Pricing',
    'Economics',
  ]);
  await page.goto(`${CONSOLE}/credits`);
  await expect(page).toHaveURL(/\/organizations(\?tab=log)?$/); // the one tab it has: the address needs no tab
  await expect(main(page).getByTestId('credit-log')).toBeVisible();
  await expect(main(page).getByTestId('credit-tiles')).toBeVisible();
  await expect(main(page).getByRole('button', { name: 'Add credits' })).toHaveCount(0);
  await expect(main(page).getByTestId('section-tabs')).toHaveCount(0); // one tab alone: no tabs drawn
  expect((await page.request.get(`${CONSOLE}/api/admin/organizations`)).status()).toBe(403);
  await page.goto(`${CONSOLE}/sitemedia`); // never theirs
  await expect(page).toHaveURL(/\/overview$/);
  // an organization's page is an admin's: Finance lands on its Credit log, as from /projects
  const ref = String(runSql('SELECT ref FROM organizations WHERE deleted IS NULL ORDER BY id LIMIT 1')[0][0]);
  await page.goto(`${CONSOLE}/organizations/${ref}`);
  await expect(page).toHaveURL(/\/organizations(\?tab=log)?$/);
  await expect(main(page).getByTestId('credit-log')).toBeVisible();
  await page.goto(`${CONSOLE}/projects`);
  await expect(main(page).getByTestId('credit-log')).toBeVisible();
  // one Claude session's address is an admin's too: anyone else goes to their first section, as before
  await page.goto(`${CONSOLE}/sessions/SESabcdefghijklm`);
  await expect(page).toHaveURL(/\/overview$/);
  // Jobs: Finance reads the credit log, so it sees organizations there too
  await page.goto(`${CONSOLE}/jobs`);
  await expect(main(page).getByLabel('Organization')).toBeVisible();
  await page.context().close();
  // a Moderator never saw an organization's name: no Organization filter or column in Jobs
  const moderator = { ...FINANCE, email: FINANCE.email.replace('finance', 'moderator'), name: 'Mod Erator' };
  const made2 = await studio.request.post('/api/auth/register', { data: moderator });
  expect(made2.ok(), await made2.text()).toBe(true);
  const id2 = ((await made2.json()) as { id: number }).id;
  expect((await admin.request.put(`${CONSOLE}/api/admin/users/${id2}`, { data: { role: 'moderator' } })).ok()).toBe(
    true,
  );
  const mod = await desk(browser, moderator);
  await mod.goto(`${CONSOLE}/jobs`);
  await expect(main(mod).getByRole('columnheader', { name: 'Project' })).toBeVisible();
  await expect(main(mod).getByRole('columnheader', { name: 'Organization' })).toHaveCount(0);
  await expect(main(mod).getByLabel('Organization')).toHaveCount(0);
  await mod.context().close();
  await admin.context().close();
  await studio.context().close();
});
