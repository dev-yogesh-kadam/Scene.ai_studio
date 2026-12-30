// Home (Task 25): signing in lands there; Welcome for someone in no organization, First Steps until anyone has made
// something in the organization (Task 33: an upload doesn't count; home-started.spec.ts), then the Screening Room: its hero screens Home's films (Site media uploads, else the bundled ones), with
// Play and "Make one like this"; its bar's "Make it" makes a project and gives the prompt and the kind picked to the
// Scene Director (checked up to the call that asks for the plan: answered here, so no model is ever asked); Your
// projects says where each stands; calm motion stills the hero; only the picked tile under the pointer plays; a shared
// canvas link still opens straight after sign-in; axe finds nothing serious on any face. Seeded by uploads only.

import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { expect, test, type Browser, type Page, type Route } from '@playwright/test';
import { CONSOLE } from '../../playwright.config';
import { ACCOUNTS } from './accounts';
import { axe } from './axe';
import { addGuest, runSql, startOrg } from './db';
import { watch } from './watch';

const ADDRESS = { 'cf-connecting-ip': `198.51.100.${1 + Math.floor(Math.random() * 250)}` };
test.use({ extraHTTPHeaders: ADDRESS });
test.describe.configure({ mode: 'serial' });

const HERE = dirname(fileURLToPath(import.meta.url));
const CLIP = readFileSync(join(HERE, 'fixtures', 'hover-silent.webm'));
const PASSWORD = 'Home-person-2026-pass';

type Person = { email: string; name: string; page: Page };
let mira: Person;
let org: { ref: string; name: string };
let night: { id: number; ref: string };

/** A new made-up person with an account and no organization, in a browser of their own. */
async function person(browser: Browser, name: string): Promise<Person> {
  const page = await (await browser.newContext({ extraHTTPHeaders: ADDRESS })).newPage();
  const email = `${name.toLowerCase().replace(/\W+/g, '-')}-${Date.now()}-${Math.random().toString(36).slice(2, 6)}@local.test`;
  const made = await page.request.post('/api/auth/register', { data: { email, name, password: PASSWORD } });
  expect(made.ok(), await made.text()).toBe(true);
  return { email, name, page };
}

/** The sign-in form, filled and sent (on /signin it is the region "Sign-in form", under the landing's own button). */
async function signInWithForm(page: Page, email: string) {
  await page.getByPlaceholder('you@company.com').fill(email);
  await page.getByPlaceholder('Your password').fill(PASSWORD);
  const form = page.getByRole('region', { name: 'Sign-in form' });
  const scope = (await form.count()) ? form : page;
  await scope.getByRole('button', { name: 'Sign in', exact: true }).click();
}

async function upload(page: Page, projectId: number, name: string) {
  const up = await page.request.post('/api/library/upload', {
    multipart: { file: { name, mimeType: 'video/webm', buffer: CLIP }, project_id: String(projectId) },
  });
  expect(up.ok(), await up.text()).toBe(true);
  return ((await up.json()) as { id: number }).id;
}

// The top bar's credit badge is the shell's (Task 23 changes it in another lane): its name ("Harbour Films: 0 credits.
// Show…") differs from its text ("0credits"), which axe calls label-content-name-mismatch on every page. Home's own
// parts are checked here; the badge is left to the shell's tests.
const SHELL = ['[data-testid="credit-badge"]'];

const settled = async (page: Page) => {
  await page.waitForLoadState('networkidle');
  await page.waitForTimeout(400);
};

test('a new account lands on Home and sees Welcome; Create an organization opens its window', async ({ browser }) => {
  mira = await person(browser, 'Mira Kapoor');
  const page = mira.page;
  const problems = watch(page);
  await page.context().clearCookies();
  await page.goto('/signin');
  await signInWithForm(page, mira.email);
  await expect(page).toHaveURL(/\/home$/);
  const welcome = page.getByTestId('no-org');
  await expect(welcome.getByRole('heading', { level: 1, name: 'Welcome to Scene.ai, Mira' })).toBeVisible();
  await expect(
    welcome.getByText(
      'Your films live in an organization: one shared place for your team, its projects and its credits.',
    ),
  ).toBeVisible();
  await expect(welcome.getByText('Anything already shared with you is waiting inside.')).toBeVisible();
  await expect(welcome.getByRole('link', { name: 'Older projects' })).toHaveCount(0); // none from before
  expect(await welcome.locator('img[src*="_app/"]').count()).toBeGreaterThan(8); // the wall of stills
  await settled(page);
  expect(await axe(page, 'Welcome', SHELL)).toEqual([]);
  // All projects says the same to someone in no organization
  await page.goto('/projects');
  await expect(page.getByTestId('no-org').getByRole('heading', { name: 'Welcome to Scene.ai, Mira' })).toBeVisible();
  await page.goto('/home');
  await page.getByRole('button', { name: 'Join with an invite link' }).click();
  await expect(page.getByRole('heading', { name: 'Join with an invite link' })).toBeVisible();
  await page.getByLabel('Invite link').fill('https://example.test/not-an-invite');
  await page.getByRole('button', { name: 'Open the invite' }).click();
  await expect(page.getByRole('dialog').getByRole('alert')).toHaveText(
    'Paste the whole invite link: it has /join# in it.',
  );
  await page.getByRole('button', { name: 'Cancel' }).click();
  await page.getByRole('button', { name: 'Create an organization' }).click();
  await expect(page.getByRole('heading', { name: 'New organization' })).toBeVisible();
  await page.getByLabel('Name', { exact: true }).fill('Harbour Films');
  await page.getByRole('button', { name: 'Create organization', exact: true }).click();
  await expect(page).toHaveURL(/\/home$/);
  await expect(page.getByText('Welcome to Harbour Films, Mira')).toBeVisible();
  org = ((await (await page.request.get('/api/orgs')).json()) as { orgs: { ref: string; name: string }[] }).orgs[0];
  expect(problems).toEqual([]);
});

test('in an organization with nothing made: First Steps, and an example fills the prompt', async () => {
  const page = mira.page;
  const problems = watch(page);
  // A studio with no model: its catalog (GET /api/workflows, what First Steps asks) answers with none. The test studio
  // may have one of its own (a seeded ComfyUI provider whose render PC answers), so the answer is set here.
  const noModels = async (route: Route) => {
    if (route.request().method() !== 'GET') return route.fallback();
    await route.fulfill({ json: { workflows: [], kinds: [], default: '' } });
  };
  const catalog = (url: URL) => url.pathname === '/api/workflows';
  await page.route(catalog, noModels);
  await page.goto('/home');
  await expect(page.getByRole('heading', { level: 1, name: 'Make your first film in three steps' })).toBeVisible();
  const steps = page.getByRole('list', { name: 'Three steps' }).getByRole('listitem');
  await expect(steps).toHaveText([/Describe it/, /Approve the plan/, /Watch it land/]);
  await expect(steps.nth(0)).toHaveAttribute('aria-current', 'step');
  const prompt = page.getByRole('textbox', { name: 'Prompt' });
  await expect(prompt).toHaveValue(/lighthouse at dawn/);
  await expect(page.getByText('Try this one')).toBeVisible();
  // four examples, each with a still made on the studio (shown with no model set up, as this studio has none)
  const examples = page.getByRole('button', {
    name: /A rainy night chase|Sky lanterns|A period birthday|Above the clouds/,
  });
  await expect(examples).toHaveCount(4);
  await expect(examples.first().locator('img')).toHaveAttribute('src', /_app\/.+\.webp$/);
  await page.getByRole('button', { name: /A period birthday/ }).click();
  await expect(prompt).toHaveValue(/grand birthday at an old manor/);
  await expect(page.getByText('Try this one')).toHaveCount(0);
  await expect(page.getByRole('link', { name: 'Watch a 60-second tour' })).toHaveAttribute('href', '/guide');
  await expect(page.getByRole('link', { name: 'Invite your team' })).toHaveAttribute(
    'href',
    '/settings/organization#people',
  );
  // no red error when the studio has no model (its catalog said none, above): one quiet line
  await expect(page.getByText('This studio has no models set up yet.', { exact: false })).toBeVisible();
  await expect(page.getByText('No models yet. An admin adds a provider key')).toHaveCount(0);
  await settled(page);
  expect(await axe(page, 'First Steps', SHELL)).toEqual([]);
  expect(problems).toEqual([]);
  await page.unroute(catalog, noModels);
});

// Changed on purpose in Task 33: an upload no longer turns Home into the Screening Room; the organization's first
// result does (made here as jobs.py would mark it).
test('after the first result: the Screening Room screens the bundled films; Make it hands the film to the Director', async () => {
  const page = mira.page;
  const problems = watch(page);
  night = (await (await page.request.post('/api/projects', { data: { name: 'Night Run', org: org.ref } })).json()) as {
    id: number;
    ref: string;
  };
  await upload(page, night.id, 'night-run.webm');
  await page.goto('/home');
  await expect(page.getByRole('heading', { level: 1, name: 'Make your first film in three steps' })).toBeVisible();
  startOrg(org.ref);
  await page.goto('/home');
  // the hero: no upload for Home's hero yet, so the films the user chose (homeMedia.ts), the jet first
  const hero = page.getByTestId('hero');
  await expect(hero.getByRole('heading', { level: 1, name: 'Above the clouds' })).toBeVisible();
  await expect(hero.getByText('Made on Scene.ai · Films')).toBeVisible();
  await expect(hero.getByText('A still · golden hour')).toBeVisible();
  await expect(hero.locator('p')).toContainText(/^01:00:00:00 · 35MM · T2\.8 · 5600K$/); // the camera readout
  const dots = hero.getByRole('group', { name: 'Films' }).getByRole('button');
  await expect(dots).toHaveCount(4);
  await expect(dots.first()).toHaveAttribute('aria-current', 'true');
  await expect(page.getByText(/^Good (morning|afternoon|evening)/)).toHaveCount(0); // the hero is the greeting
  await settled(page);
  expect(await axe(page, 'Screening Room', SHELL)).toEqual([]);
  // Play: the film on its own, in a window
  await hero.getByRole('button', { name: 'Play' }).click();
  const screening = page.getByRole('dialog', { name: 'Above the clouds' });
  await expect(screening.getByRole('img', { name: 'Above the clouds' })).toBeVisible();
  await screening.getByRole('button', { name: 'Close' }).click();
  await expect(screening).toHaveCount(0);
  // Make one like this: its prompt in the bar, ready to send
  const bar = page.getByRole('form', { name: 'Make a film' });
  const prompt = bar.getByRole('textbox', { name: 'Prompt' });
  await expect(prompt).toHaveAttribute('placeholder', 'Describe a shot, or a whole film for the agent…');
  await hero.getByRole('button', { name: 'Make one like this' }).click();
  await expect(prompt).toHaveValue(/^A fighter jet skims just above a sea of clouds/);
  await expect(prompt).toBeFocused();
  // a dot shows another film: only its clip is loaded, muted, over its poster
  await dots.nth(1).click();
  await expect(hero.getByRole('heading', { level: 1, name: 'Sky lanterns' })).toBeVisible();
  await expect(hero.locator('video')).toHaveCount(1);
  await expect(hero.locator('video')).toHaveAttribute('src', /hero-lanterns-(?!small)[^/]*\.mp4$/); // 1600 px
  expect(await hero.locator('video').evaluate((v) => (v as HTMLVideoElement).muted)).toBe(true);
  await expect(bar.getByRole('button', { name: 'Attach a script or reference' })).toBeVisible();

  // the Director's answer comes from here: the plan is asked for, and no model is
  const sent: { brief: string }[] = [];
  await page.route('**/api/director/*/message', async (route) => {
    sent.push(route.request().postDataJSON() as { brief: string });
    await route.fulfill({ json: { reply: 'I will plan the shots now.', cost: 0, run: false } });
  });
  const words = 'A paper boat races down a monsoon gutter, kids chasing it';
  await prompt.fill(words);
  await bar.getByRole('button', { name: 'Kind of film' }).click();
  await page.getByRole('menuitemradio', { name: /^Film/ }).click();
  await expect(bar.getByRole('button', { name: 'Kind: Film' })).toBeVisible();
  await bar.getByRole('button', { name: 'Make it' }).click();
  await expect(page).toHaveURL(/\/project\/PRJ\w+$/);
  await expect.poll(() => sent.length).toBe(1);
  expect(sent[0].brief).toBe(`${words}\n\nKind: Film. Use the /story-to-screen skill.`);
  const director = page.getByRole('complementary', { name: 'Scene Director' });
  await expect(director.getByText(words)).toBeVisible();
  await expect(director.getByText('I will plan the shots now.')).toBeVisible();
  const { projects } = (await (await page.request.get('/api/projects')).json()) as {
    projects: { name: string; ref: string; org?: { ref: string } | null }[];
  };
  const made = projects.find((p) => p.name === 'A paper boat races down a');
  expect(made?.org?.ref).toBe(org.ref);
  expect(new URL(page.url()).pathname).toBe('/project/' + made!.ref);
  // taken once: a reload does not send it again
  await page.reload();
  await expect(page.getByRole('complementary', { name: 'Scene Director' })).toBeVisible();
  await page.waitForTimeout(800);
  expect(sent).toHaveLength(1);
  await page.unroute('**/api/director/*/message');
  expect(problems).toEqual([]);
});

test('Your projects: each with where it stands and its line; a plan waiting opens its agent tab', async () => {
  const page = mira.page;
  await page.goto(`/canvas/${night.ref}`);
  await expect(page.getByRole('complementary', { name: 'Make something' })).toBeVisible({ timeout: 20_000 });
  // the place worked in last is kept with the person's choices on the server
  await expect
    .poll(async () => ((await (await page.request.get('/api/preferences')).json()) as { project: number }).project)
    .toBe(night.id);
  await page.goto('/home');
  const mine = page.getByRole('region', { name: 'Your projects' });
  await expect(mine.getByText('Pick up where you stopped')).toBeVisible();
  await expect(mine.getByRole('link', { name: 'All projects' })).toHaveAttribute('href', '/projects');
  const card = mine.getByRole('link', { name: /^Night Run/ });
  await expect(card).toContainText('Last opened');
  await expect(card).toHaveAttribute('href', `/canvas/${night.ref}`);
  await expect(card.locator('img')).toHaveAttribute('src', /\/api\/library\/\d+\/poster$/); // its own cover
  const boat = mine.getByRole('link', { name: /^A paper boat races down a/ });
  await expect(boat).toContainText('Nothing made yet');
  await expect(boat.locator('svg')).toHaveCount(1); // an empty project: the frame mark on its colour
  // a plan of three shots waiting in Night Run (no route makes one without a model)
  const me = (await (await page.request.get('/api/auth/me')).json()) as { id: number };
  const [[planId]] = runSql(
    'INSERT INTO agent_plans (id, user_id, project_id, tab, name, steps, progress, state, total, created) VALUES ' +
      "((SELECT COALESCE(max(id), 0) + 1 FROM agent_plans), %s, %s, 'k1x2', 'Three shots', %s::jsonb, '[{},{},{}]'::jsonb, 'waiting', 30, now()) RETURNING id",
    [me.id, night.id, JSON.stringify([{ kind: 'video' }, { kind: 'video' }, { kind: 'video' }])],
  );
  try {
    await page.reload();
    await expect(card).toContainText('3 shots to approve');
    await expect(card).toHaveAttribute('href', `/canvas/${night.ref}?agent=AGTk1x2`);
    await expect(card.locator('i')).toHaveCount(1); // its progress line: none of its shots made yet
  } finally {
    runSql('DELETE FROM agent_plans WHERE id = %s', [planId]);
  }
});

test('uploads for Home (Site media) replace the bundled films', async () => {
  const page = mira.page;
  const clip = await upload(page, night.id, 'Monsoon reel.webm');
  await page.route('**/api/site-media', (route) =>
    route.fulfill({
      json: {
        version: 'e2e',
        places: {
          'home-hero': [
            {
              key: 'k0e2e0monsoon',
              kind: 'video',
              src: `/api/library/${clip}/file`,
              poster: `/api/library/${clip}/poster`,
              width: 160,
              height: 90,
              duration: 10,
              title: 'Monsoon reel',
              sentence: 'Rain hammers a tin roof in a monsoon street, kids splashing below',
              note: 'Ads',
            },
          ],
        },
      },
    }),
  );
  try {
    await page.goto('/home');
    const hero = page.getByTestId('hero');
    await expect(hero.getByRole('heading', { level: 1, name: 'Monsoon reel' })).toBeVisible();
    await expect(hero.getByText('Made on Scene.ai · Ads')).toBeVisible();
    await expect(hero.getByText('Above the clouds')).toHaveCount(0); // the bundled films are replaced
    await expect(hero.getByRole('group', { name: 'Films' })).toHaveCount(0); // one film: no dots
    const video = hero.locator('video');
    await expect(video).toHaveAttribute('src', `/api/library/${clip}/file`);
    await expect.poll(() => video.evaluate((v) => (v as HTMLVideoElement).paused)).toBe(false); // it plays, muted
    await hero.getByRole('button', { name: 'Make one like this' }).click();
    await expect(page.getByRole('textbox', { name: 'Prompt' })).toHaveValue(
      'Rain hammers a tin roof in a monsoon street, kids splashing below',
    );
  } finally {
    await page.unroute('**/api/site-media');
  }
});

test('on a phone the hero loads the lighter clip of the film shown, and only that one', async () => {
  const page = mira.page;
  await page.setViewportSize({ width: 390, height: 844 });
  const clips: string[] = [];
  const heard = (request: { url: () => string }) => {
    if (/\.mp4$/.test(request.url())) clips.push(new URL(request.url()).pathname);
  };
  page.on('request', heard);
  try {
    await page.goto('/home');
    const hero = page.getByTestId('hero');
    await expect(hero.getByRole('heading', { level: 1, name: 'Above the clouds' })).toBeVisible();
    await hero.getByRole('button', { name: 'Show Sky lanterns' }).click();
    await expect(hero.locator('video')).toHaveAttribute('src', /hero-lanterns-small.*\.mp4$/);
    await expect.poll(() => clips.length).toBeGreaterThan(0);
    expect(clips.every((path) => /hero-lanterns-small/.test(path))).toBe(true); // no other clip, nor the large one
  } finally {
    page.off('request', heard);
    await page.setViewportSize({ width: 1280, height: 720 });
  }
});

test('with reduced motion the hero is a still: no clip, and it does not move on by itself', async () => {
  const page = mira.page;
  await page.emulateMedia({ reducedMotion: 'reduce' }); // the studio itself has no Motion setting: the computer's
  try {
    await page.goto('/home');
    const hero = page.getByTestId('hero');
    await expect(hero.getByRole('heading', { level: 1, name: 'Above the clouds' })).toBeVisible();
    await hero.getByRole('button', { name: 'Show Sky lanterns' }).click();
    await expect(hero.getByRole('heading', { level: 1, name: 'Sky lanterns' })).toBeVisible();
    await expect(hero.locator('video')).toHaveCount(0); // its poster only
    await page.waitForTimeout(11_000); // longer than a film is shown with full motion
    await expect(hero.getByRole('heading', { level: 1, name: 'Sky lanterns' })).toBeVisible();
  } finally {
    await page.emulateMedia({ reducedMotion: 'no-preference' });
  }
});

test('the picked row plays only the tile under the pointer', async ({ browser }) => {
  const page = mira.page;
  const ids = [
    await upload(page, night.id, 'Sky lanterns.webm'),
    await upload(page, night.id, 'Above the clouds.webm'),
  ];
  const desk = await browser.newContext({ extraHTTPHeaders: ADDRESS });
  const login = await desk.request.post(`${CONSOLE}/api/console/login`, {
    data: { email: ACCOUNTS.admin.email, password: ACCOUNTS.admin.password },
  });
  expect(login.ok(), await login.text()).toBe(true);
  const keys: string[] = [];
  try {
    for (const id of ids) {
      const added = await desk.request.post(`${CONSOLE}/api/admin/showcase`, {
        data: { item_id: id, section: 'Film' },
      });
      expect(added.ok(), await added.text()).toBe(true);
      const items = ((await added.json()) as { items: { key: string; from: number }[] }).items;
      keys.push(items.find((i) => i.from === id)!.key);
    }
    await page.goto('/home');
    // the picked work has its own row under Your projects; the hero still screens Home's own films
    await expect(page.getByTestId('hero').getByRole('heading', { level: 1, name: 'Above the clouds' })).toBeVisible();
    const row = page.getByRole('region', { name: 'Made on Scene.ai' });
    await expect(row.getByText('Picked by the studio')).toBeVisible();
    const tiles = row.getByRole('button', { name: /Sky lanterns|Above the clouds/ });
    await expect(tiles).toHaveCount(2);
    await expect(tiles.first()).toContainText('Film');
    await expect(row.getByRole('link', { name: 'See all' })).toHaveAttribute('href', '/library');
    const videos = row.locator('video');
    const paused = () => videos.evaluateAll((list) => list.map((v) => (v as HTMLVideoElement).paused));
    // nothing plays, nor loads, until pointed at
    expect(await paused()).toEqual([true, true]);
    expect(await videos.evaluateAll((list) => list.map((v) => (v as HTMLVideoElement).preload))).toEqual([
      'none',
      'none',
    ]);
    await tiles.first().hover();
    await expect.poll(paused).toEqual([false, true]);
    await tiles.nth(1).hover();
    await expect.poll(paused).toEqual([true, false]);
    await page.mouse.move(2, 2);
    await expect.poll(paused).toEqual([true, true]);
  } finally {
    for (const key of keys) await desk.request.delete(`${CONSOLE}/api/admin/showcase/${key}`);
    await desk.close();
  }
});

test('a shared canvas link still opens straight after signing in', async ({ browser }) => {
  const theo = await person(browser, 'Theo Guest');
  // added from outside before Task 33 (part 4): a guest keeps the place; a project's Add now takes only its organization's people
  addGuest(night.id, theo.email, 'viewer');
  await theo.page.context().clearCookies();
  await theo.page.goto(`/canvas/${night.ref}`);
  await expect(theo.page.getByText('Sign in to open the shared canvas.')).toBeVisible();
  await signInWithForm(theo.page, theo.email);
  await expect(theo.page.getByRole('toolbar', { name: 'Canvas tools' })).toBeVisible({ timeout: 20_000 });
  expect(new URL(theo.page.url()).pathname).toBe(`/canvas/${night.ref}`);
});

// Task 29, Fix 11: the message bar sits below the film with a clear space (16px, 12px from 860px down), never on it,
// empty or with six lines typed; at 1280x720 the film, the whole bar and "Your projects" are all in view.
test('the message bar sits below the film, never on it, in both themes and at every width', async ({ browser }) => {
  test.setTimeout(120_000);
  const page = mira.page;
  const six = 'A paper boat\nraces down\na monsoon gutter\nkids chasing it\nunder grey skies\nfade out';
  for (const theme of ['dark', 'light'] as const) {
    await page.emulateMedia({ colorScheme: theme });
    for (const [width, height] of [
      [1920, 1080],
      [1280, 720],
      [860, 900],
      [390, 844],
    ] as const) {
      await page.setViewportSize({ width, height });
      await page.goto('/home');
      const hero = page.getByTestId('hero');
      const bar = page.getByRole('form', { name: 'Make a film' });
      const prompt = bar.getByRole('textbox', { name: 'Prompt' });
      await expect(prompt).toBeVisible();
      const space = width > 860 ? 16 : 12;
      for (const typed of ['', six]) {
        await prompt.fill(typed);
        const film = (await hero.boundingBox())!;
        const box = (await bar.boundingBox())!;
        expect(
          box.y - (film.y + film.height),
          `${theme} ${width}px, ${typed ? 'six lines' : 'empty'}`,
        ).toBeGreaterThanOrEqual(space - 1); // the film's edge falls between pixels
      }
      if (width === 1280) {
        await prompt.fill('');
        await expect(hero).toBeInViewport({ ratio: 1 });
        await expect(bar).toBeInViewport({ ratio: 1 });
        await expect(page.getByRole('heading', { name: 'Your projects' })).toBeInViewport({ ratio: 1 });
      }
    }
  }
  await page.setViewportSize({ width: 1280, height: 720 });
  // Welcome (a person's first Home) has no bar over a film either
  const ida = await person(browser, 'Ida Welcome');
  await ida.page.goto('/home');
  await expect(ida.page.getByTestId('no-org')).toBeVisible();
  await expect(ida.page.getByRole('form', { name: 'Make a film' })).toHaveCount(0);
  // First Steps (the first Home inside an organization): its message box lies on nothing, empty or with six lines,
  // at every width; nothing is made in its organization, and the catalog answers with no model (no model is asked)
  const made = await ida.page.request.post('/api/orgs', { data: { name: 'Ida Pictures' } });
  expect(made.ok(), await made.text()).toBe(true);
  await ida.page.route(
    (url) => url.pathname === '/api/workflows',
    (route) =>
      route.request().method() === 'GET'
        ? route.fulfill({ json: { workflows: [], kinds: [], default: '' } })
        : route.fallback(),
  );
  for (const theme of ['dark', 'light'] as const) {
    await ida.page.emulateMedia({ colorScheme: theme });
    for (const [width, height] of [
      [1920, 1080],
      [1280, 720],
      [860, 900],
      [390, 844],
    ] as const) {
      await ida.page.setViewportSize({ width, height });
      await ida.page.goto('/home');
      await expect(ida.page.getByRole('heading', { name: 'Make your first film in three steps' })).toBeVisible();
      const form = ida.page.getByRole('form', { name: 'Your first film' });
      for (const typed of ['', six]) {
        await form.getByRole('textbox', { name: 'Prompt' }).fill(typed);
        const lies = await form.evaluate((f) => {
          const box = f.getBoundingClientRect();
          const main = f.closest('main') ?? document.body;
          return [...main.querySelectorAll('h1, h2, ol, img, video, p, a, button')]
            .filter((el) => !f.contains(el) && !el.contains(f))
            .filter((el) => {
              const r = el.getBoundingClientRect();
              if (!r.width || !r.height) return false;
              const w = Math.min(r.right, box.right) - Math.max(r.left, box.left);
              const h = Math.min(r.bottom, box.bottom) - Math.max(r.top, box.top);
              return w > 1 && h > 1;
            })
            .map((el) => el.tagName + ' ' + (el.textContent || '').trim().slice(0, 30));
        });
        expect(lies, `First Steps, ${theme} ${width}px, ${typed ? 'six lines' : 'empty'}`).toEqual([]);
      }
    }
  }
});
