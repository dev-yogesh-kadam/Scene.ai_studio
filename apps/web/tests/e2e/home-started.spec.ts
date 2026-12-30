// Task 33 part 1 (30-home-models-bugs-invites.md): Home asks whether the ORGANIZATION has started, not the person. An
// empty organization shows the three steps to everyone; an upload or an empty project doesn't change that; once
// someone there made the first result, everyone gets the Screening Room: live in an open page (the live connection's
// org_changed, as jobs.py sends it; here the result is marked as jobs.py marks it and the organization's own change
// brings the word), after a refresh, and for someone who joined today and has made nothing (Your projects: one quiet
// line and New project). Two organizations keep their own state. Pictures go to SCENE_SHOTS_DIR, dark and light.

import { mkdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { expect, test, type Browser, type Page, type Route } from '@playwright/test';
import { joinOrgOf, runSql, startOrg } from './db';
import { watch } from './watch';

const ADDRESS = { 'cf-connecting-ip': `198.51.100.${1 + Math.floor(Math.random() * 250)}` };
test.use({ extraHTTPHeaders: ADDRESS });
test.describe.configure({ mode: 'serial' });

const HERE = dirname(fileURLToPath(import.meta.url));
const SHOTS = process.env.SCENE_SHOTS_DIR || join(HERE, '..', '..', 'test-results', 'shots');
const PASSWORD = 'Home-started-2026-pass';
const STEPS = 'Make your first film in three steps';

type Person = { email: string; page: Page };
let owner: Person;
let ritesh: Person;
let rox: { ref: string };

async function person(browser: Browser, name: string, theme: 'dark' | 'light' = 'dark'): Promise<Person> {
  const context = await browser.newContext({ extraHTTPHeaders: ADDRESS, colorScheme: theme, reducedMotion: 'reduce' });
  const page = await context.newPage();
  const email = `${name.toLowerCase().replace(/\W+/g, '-')}-${Date.now()}-${Math.random().toString(36).slice(2, 6)}@local.test`;
  const made = await page.request.post('/api/auth/register', { data: { email, name, password: PASSWORD } });
  expect(made.ok(), await made.text()).toBe(true);
  // a studio with no model: First Steps' catalog answers with none (nothing is ever asked of a model)
  await page.route(
    (url) => url.pathname === '/api/workflows',
    (route: Route) =>
      route.request().method() === 'GET'
        ? route.fulfill({ json: { workflows: [], kinds: [], default: '' } })
        : route.fallback(),
  );
  return { email, page };
}

const steps = (page: Page) => page.getByRole('heading', { level: 1, name: STEPS });
const screening = (page: Page) => page.getByTestId('hero');

test.beforeAll(() => mkdirSync(SHOTS, { recursive: true }));

test('an empty organization shows the steps to everyone; an upload or an empty project changes nothing', async ({
  browser,
}) => {
  owner = await person(browser, 'Rox Owner');
  const made = await owner.page.request.post('/api/orgs', { data: { name: 'Rox' } });
  expect(made.ok()).toBe(true);
  rox = (await made.json()) as { ref: string };
  ritesh = await person(browser, 'Ritesh Rao', 'light');
  joinOrgOf(owner.email, ritesh.email);
  for (const who of [owner, ritesh]) {
    await who.page.goto('/home');
    await expect(steps(who.page)).toBeVisible();
  }
  await owner.page.screenshot({ path: join(SHOTS, 'home-empty-org-dark.png') });
  await ritesh.page.screenshot({ path: join(SHOTS, 'home-empty-org-light.png') });
  // an empty project and an upload: still the steps, also after a refresh
  const film = (await (
    await owner.page.request.post('/api/projects', { data: { name: 'Jet', org: rox.ref } })
  ).json()) as {
    id: number;
  };
  const up = await owner.page.request.post('/api/library/upload', {
    multipart: {
      file: { name: 'still.png', mimeType: 'image/png', buffer: Buffer.from(PNG, 'base64') },
      project_id: String(film.id),
    },
  });
  expect(up.ok(), await up.text()).toBe(true);
  await owner.page.reload();
  await expect(steps(owner.page)).toBeVisible();
  const orgs = (await (await owner.page.request.get('/api/orgs')).json()) as {
    orgs: { ref: string; started: boolean }[];
  };
  expect(orgs.orgs.find((o) => o.ref === rox.ref)?.started).toBe(false);
});

test("Ritesh's first image: everyone's open Home turns to the Screening Room without a reload, and stays so", async () => {
  const problems = watch(owner.page);
  await owner.page.goto('/home');
  await expect(steps(owner.page)).toBeVisible();
  // Ritesh's first result lands (jobs.py marks the organization started and tells everyone's open pages)
  startOrg(rox.ref);
  const renamed = await owner.page.request.put(`/api/orgs/${rox.ref}`, { data: { name: 'Rox' } }); // its org_changed word
  expect(renamed.ok(), await renamed.text()).toBe(true);
  await expect(screening(owner.page)).toBeVisible();
  await expect(steps(owner.page)).toHaveCount(0);
  await owner.page.reload();
  await expect(screening(owner.page)).toBeVisible();
  await expect(steps(owner.page)).toHaveCount(0); // never flashes first: the answer comes with the organizations
  for (const [who, theme] of [
    [owner, 'dark'],
    [ritesh, 'light'],
  ] as const) {
    await who.page.goto('/home');
    await expect(screening(who.page)).toBeVisible();
    await who.page.waitForTimeout(500);
    await who.page.screenshot({ path: join(SHOTS, `home-someone-made-first-${theme}.png`) });
  }
  // Ritesh sees no project of the owner's: Your projects says so, with New project
  const none = ritesh.page.getByTestId('home-no-projects');
  await expect(none).toContainText('No projects yet.');
  await expect(none.getByRole('button', { name: 'New project' })).toBeVisible();
  expect(problems.filter((p) => !p.includes('/api/agent/status'))).toEqual([]);
});

test('a member who joined today and made nothing gets the Screening Room; another organization keeps its steps', async ({
  browser,
}) => {
  const newcomer = await person(browser, 'New Today');
  joinOrgOf(owner.email, newcomer.email);
  await newcomer.page.goto('/home');
  await expect(screening(newcomer.page)).toBeVisible();
  // the newcomer makes an organization of their own: there, nothing is made yet
  const own = (await (await newcomer.page.request.post('/api/orgs', { data: { name: 'Aardvark Films' } })).json()) as {
    ref: string;
  };
  await newcomer.page.goto('/home');
  const ids = (await (await newcomer.page.request.get('/api/orgs')).json()) as {
    orgs: { ref: string; started: boolean }[];
  };
  expect(Object.fromEntries(ids.orgs.map((o) => [o.ref, o.started]))).toEqual({ [rox.ref]: true, [own.ref]: false });
  // the switcher's choice is a view: show each in turn
  await newcomer.page.evaluate(
    ([key, ref]) => localStorage.setItem(key, ref),
    [`scene.org.${await userId(newcomer.page)}`, own.ref],
  );
  await newcomer.page.goto('/home');
  await expect(steps(newcomer.page)).toBeVisible();
  await newcomer.page.evaluate(
    ([key, ref]) => localStorage.setItem(key, ref),
    [`scene.org.${await userId(newcomer.page)}`, rox.ref],
  );
  await newcomer.page.goto('/home');
  await expect(screening(newcomer.page)).toBeVisible();
  // the items deleted later: still yes
  runSql(
    'DELETE FROM generations WHERE project_id IN (SELECT id FROM projects WHERE org_id = (SELECT id FROM organizations WHERE ref = %s))',
    [rox.ref],
  );
  await newcomer.page.reload();
  await expect(screening(newcomer.page)).toBeVisible();
});

async function userId(page: Page) {
  return ((await (await page.request.get('/api/auth/me')).json()) as { id: number }).id;
}

const PNG = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==';
