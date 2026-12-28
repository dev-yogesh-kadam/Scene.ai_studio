// The settings on the approval card (Task 12 Part 1): under the pictures of every step, without opening it, its
// model, ratio, sound, resolution and length as pills; each works by keyboard and has its name for screen readers;
// the price on Generate follows each change, and Generate waits while a change is priced. Made-up plans only: the
// studio's answer to a change is played here, on the network (/api/agent/step), so no model is asked and nothing is
// made. Pictures of the card (one video, several videos, a 360 px panel; light and dark) go to SCENE_SHOTS_DIR.

import { mkdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { expect, test, type Page, type Request } from '@playwright/test';
import { shownCredits } from '../../src/common/format';
import { signIn } from './signin';
import { watch } from './watch';

const HERE = dirname(fileURLToPath(import.meta.url));
const SHOTS = process.env.SCENE_SHOTS_DIR || join(HERE, '..', '..', 'test-results', 'shots');
const THEMES = ['light', 'dark'] as const;

// as a plan gives them: those that can't make the step greyed with why; the prices come when the menu opens
const MODELS = [
  { id: 'video/@seedance_2_5', title: 'Seedance 2.5', kind: 'video' },
  { id: 'video/@kling_4_0', title: 'Kling 4.0', kind: 'video' },
  { id: 'video/@veo_3_1', title: 'Veo 3.1', kind: 'video' },
  { id: 'video/@h3_all_in_one', title: 'MiniMax H3', kind: 'video', why: "MiniMax H3 can't start on a picture here." },
];
const MENU_PRICES = { 'video/@kling_4_0': { credits: 120 }, 'video/@veo_3_1': { credits: 310 } };
const TITLES: Record<string, string> = Object.fromEntries(MODELS.map((m) => [m.id, m.title]));
const PER_SECOND: Record<number, number> = { 480: 12, 720: 20, 1080: 34 };

type Current = { orientation: string; ratio: string; resolution: number; duration: number; sound: string };
const price = (c: Current, workflow: string) =>
  c.duration * PER_SECOND[c.resolution] + (workflow.includes('kling') ? 24 : 0) + (c.sound === 'on' ? 0 : 0);

function video(name: string, prompt: string, extra: Record<string, unknown> = {}) {
  const current: Current = { orientation: 'landscape', ratio: '16:9', resolution: 480, duration: 8, sound: 'off' };
  return {
    name,
    kind: 'video',
    prompt,
    workflow_title: 'Seedance 2.5',
    credits: price(current, 'seedance'),
    settings: { workflow: 'video/@seedance_2_5', values: {}, options: {} },
    current,
    menu: {
      workflows: MODELS,
      shapes: true,
      ratios: ['16:9', '9:16', '1:1', '4:3', '3:4'],
      resolutions: [480, 720, 1080],
      durations: Array.from({ length: 27 }, (_, i) => i + 4),
      sound: {
        mode: 'switch',
        choices: [
          { id: 'on', label: 'With sound' },
          { id: 'off', label: 'Silent' },
        ],
      },
    },
    uses: [],
    shot_id: name.toLowerCase().replace(/\W/g, '').slice(0, 8),
    ...extra,
  };
}

const run = (steps: unknown[]) => ({
  instruction: 'A rainy street at night',
  parts: [{ text: 'A rainy street at night' }],
  reply: 'Here is the plan.',
  thought: '',
  activity: [],
  seconds: 3,
  chips: {},
  memoryUsed: [],
  steps,
  total: (steps as { credits: number }[]).reduce((sum, s) => sum + s.credits, 0),
  state: 'proposed',
  at: 1_700_000_000_000,
  ui: {},
  llm: null,
  question: null,
  questions: [],
  continues: false,
  context: null,
});

/** The studio's answer to a change on the card, played here: the change made, priced by a made-up rate, after `wait`. */
async function playChanges(page: Page, wait = 0, refuse?: (change: Record<string, unknown>) => string | null) {
  const seen: Record<string, unknown>[] = [];
  await page.route('**/api/agent/step/menu', async (route) => {
    await new Promise((r) => setTimeout(r, 500)); // the menu says it is working the prices out meanwhile
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        models: {
          ...MENU_PRICES,
          'video/@h3_all_in_one': { why: "MiniMax H3 can't start on a picture here." },
        },
      }),
    });
  });
  await page.route('**/api/agent/step', async (route) => {
    const { step, change } = route.request().postDataJSON() as {
      step: ReturnType<typeof video>;
      change: Record<string, unknown>;
    };
    seen.push(change);
    if (wait) await new Promise((r) => setTimeout(r, wait));
    const why = refuse?.(change);
    if (why)
      return route.fulfill({ status: 400, contentType: 'application/json', body: JSON.stringify({ detail: why }) });
    const workflow = String(change.workflow || step.settings.workflow);
    const current = { ...step.current };
    if (typeof change.ratio === 'string')
      Object.assign(current, { ratio: change.ratio, orientation: change.orientation });
    if (typeof change.sound === 'string') current.sound = change.sound;
    if (typeof change.resolution === 'number') current.resolution = change.resolution;
    if (typeof change.duration === 'number') current.duration = change.duration;
    const made = {
      ...step,
      workflow_title: TITLES[workflow],
      settings: { ...step.settings, workflow },
      current,
      credits: price(current, workflow),
      adjusted: [],
      silent_words: current.sound === 'off' && /"/.test(step.prompt),
    };
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(made) });
  });
  return seen;
}

/** A conversation with this plan on the boards of a new project, and the panel open on it. */
async function openWith(page: Page, name: string, steps: unknown[]) {
  const place = (await (await page.request.post('/api/projects', { data: { name } })).json()) as {
    id: number;
    ref: string;
  };
  const id = 'tab1';
  const put = (board: string, data: unknown) =>
    page.request.put(`/api/boards/${board}?project=${place.id}`, { data: { project: place.id, data } });
  await put('agent', { tabs: [{ id, name: 'Agent 1', created: 1, updated: 1, spent: null }], open: [id], active: id });
  await put('agent-' + id, { runs: [run(steps)] });
  await page.goto(`/canvas/${place.ref}`);
  await expect(page.getByLabel('What to change in this plan')).toBeVisible({ timeout: 15_000 });
  return place;
}

const card = (page: Page) => page.getByRole('button', { name: /^Approve \d/ }).locator('xpath=..');
const generate = (page: Page) => page.getByRole('button', { name: /^Generate/ });

async function pictures(page: Page, name: string) {
  for (const theme of THEMES) {
    await page.emulateMedia({ colorScheme: theme, reducedMotion: 'reduce' });
    await page.waitForTimeout(250);
    await card(page).screenshot({ path: join(SHOTS, `${name}-${theme}.png`) });
  }
  await page.emulateMedia({ colorScheme: 'light' });
}

test.beforeAll(() => mkdirSync(SHOTS, { recursive: true }));

test.beforeEach(async ({ page }) => {
  await signIn(page);
  await page.addInitScript(() => localStorage.setItem('scene.panel.last-tab', 'agent'));
});

test('the five settings are on a closed row; each changes by keyboard and the price follows', async ({ page }) => {
  const problems = watch(page);
  const seen = await playChanges(page, 400);
  await openWith(page, 'Card one', [video('Rain street', 'SCENE CONTEXT: a wet street at night. ACTION: she walks.')]);
  const pills = {
    model: page.getByRole('button', { name: 'Model: Seedance 2.5' }),
    ratio: page.getByRole('button', { name: 'Aspect ratio: 16:9' }),
    sound: page.getByRole('button', { name: 'Sound: Silent' }),
    resolution: page.getByRole('button', { name: 'Resolution: 480p' }),
    duration: page.getByRole('button', { name: 'Duration: 8s' }),
  };
  for (const pill of Object.values(pills)) await expect(pill).toBeVisible(); // the row is closed
  await expect(page.getByRole('button', { name: 'Show the whole step' })).toBeVisible();
  await expect(generate(page)).toContainText(shownCredits(96)); // Task 8: the card says credits, 10 units each
  await pictures(page, 'card-one-video');

  // the model menu: each priced for this step, one greyed with why
  await pills.model.focus();
  await page.keyboard.press('Enter');
  const menu = page.getByRole('menu');
  await expect(menu.getByLabel('Working out the price').first()).toBeVisible(); // priced when opened, not before
  await expect(menu.getByRole('menuitemradio', { name: /Kling 4\.0.*[^0-9.]12 ?credits/ })).toBeVisible(); // Task 8: 120 units
  await expect(menu.getByRole('menuitemradio', { name: /MiniMax H3/ })).toHaveAttribute('aria-disabled', 'true');
  await expect(menu.getByText("MiniMax H3 can't start on a picture here.")).toBeVisible();
  await page.keyboard.press('ArrowDown'); // from Seedance (chosen) to Kling
  await page.keyboard.press('Enter');
  await expect(generate(page)).toBeDisabled(); // its price is being worked out: no approving an old one
  await expect(page.getByRole('button', { name: 'Model: Kling 4.0' })).toBeVisible();
  await expect(generate(page)).toBeEnabled();
  await expect(generate(page)).toContainText(shownCredits(120));

  // ratio, sound, resolution and length, each by keyboard; the price follows each
  const pick = async (pill: string, item: RegExp) => {
    await page.getByRole('button', { name: pill }).focus();
    await page.keyboard.press('Enter');
    await page.getByRole('menu').getByRole('menuitemradio', { name: item }).focus();
    await page.keyboard.press('Enter');
  };
  await pick('Aspect ratio: 16:9', /^4:3$/);
  await expect(page.getByRole('button', { name: 'Aspect ratio: 4:3' })).toBeVisible();
  await pick('Sound: Silent', /With sound/);
  await expect(page.getByRole('button', { name: 'Sound: With sound' })).toBeVisible();
  await pick('Resolution: 480p', /^720p$/);
  await expect(page.getByRole('button', { name: 'Resolution: 720p' })).toBeVisible();
  await expect(generate(page)).toContainText(shownCredits(8 * 20 + 24));
  await pick('Duration: 8s', /^12 seconds$/);
  await expect(page.getByRole('button', { name: 'Duration: 12s' })).toBeVisible();
  await expect(generate(page)).toContainText(shownCredits(12 * 20 + 24));
  expect(seen).toEqual([
    { workflow: 'video/@kling_4_0' },
    { ratio: '4:3', orientation: 'landscape' }, // the exact ratio, and its orientation for an older server
    { sound: 'on' },
    { resolution: 720 },
    { duration: 12 },
  ]);

  // a reload keeps the choices (the conversation is saved with them)
  await page.waitForTimeout(800);
  await page.reload();
  await expect(page.getByRole('button', { name: 'Duration: 12s' })).toBeVisible({ timeout: 15_000 });
  await expect(page.getByRole('button', { name: 'Aspect ratio: 4:3' })).toBeVisible();
  await expect(generate(page)).toContainText(shownCredits(12 * 20 + 24));
  expect(problems).toEqual([]);
});

test('two quick changes both count, and a refused one keeps the old value with the reason', async ({ page }) => {
  const seen = await playChanges(page, 600, (change) =>
    change.ratio === '3:4' ? 'Seedance 2.5 has no 3:4 here.' : null,
  );
  await openWith(page, 'Card quick', [video('Rain street', 'A wet street.')]);
  await page.getByRole('button', { name: 'Resolution: 480p' }).click();
  await page.getByRole('menuitemradio', { name: '1080p', exact: true }).click();
  await page.getByRole('button', { name: 'Duration: 8s' }).click(); // before the first answer
  await page.getByRole('menuitemradio', { name: '5 seconds', exact: true }).click();
  await expect(generate(page)).toBeDisabled();
  await expect(page.getByRole('button', { name: 'Duration: 5s' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Resolution: 1080p' })).toBeVisible(); // the first was not lost
  await expect(generate(page)).toContainText(shownCredits(5 * 34));
  expect(seen).toEqual([{ resolution: 1080 }, { duration: 5 }]);
  await page.getByRole('button', { name: 'Aspect ratio: 16:9' }).click();
  await page.getByRole('menuitemradio', { name: '3:4' }).click();
  await expect(page.getByText('Not changed: Seedance 2.5 has no 3:4 here.')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Aspect ratio: 16:9' })).toBeVisible();
  await expect(generate(page)).toBeEnabled();
});

test('several videos: each has its own pills, and a menu can use a setting for all', async ({ page }) => {
  const seen = await playChanges(page);
  await openWith(page, 'Card several', [
    video('Rain street', 'A wet street at night, she walks fast.'),
    video('Doorway', 'She stops at a red door and says "We are late."', {
      current: { orientation: 'portrait', ratio: '9:16', resolution: 720, duration: 6, sound: 'off' },
      silent_words: true,
    }),
    video('Close-up', 'Her face in the rain.', {
      start: { id: 1, name: 'Her face' }, // a portrait picture: the shot keeps its shape
      current: { orientation: 'portrait', ratio: '9:16', resolution: 480, duration: 8, sound: 'off' },
    }),
  ]);
  await expect(page.getByRole('button', { name: 'Model: Seedance 2.5' })).toHaveCount(3);
  await expect(page.getByRole('button', { name: 'Aspect ratio: 9:16' })).toBeVisible();
  // a shot that starts on a picture keeps its shape: plain words, with why
  await expect(page.getByRole('note', { name: 'Aspect ratio: 9:16' })).toBeVisible();
  await expect(page.getByText("This shot is silent: the words in its prompt won't be heard.")).toBeVisible();
  await pictures(page, 'card-several-videos');

  await page.getByRole('button', { name: 'Sound: Silent' }).first().click();
  await page.getByRole('menuitemradio', { name: 'With sound' }).click();
  await expect(page.getByRole('button', { name: 'Sound: With sound' })).toHaveCount(1);
  await page.getByRole('button', { name: 'Sound: With sound' }).click();
  await page.getByRole('menuitem', { name: 'Use for all videos in this plan' }).click();
  await expect(page.getByRole('button', { name: 'Sound: With sound' })).toHaveCount(3);
  await page.getByRole('button', { name: 'Aspect ratio: 16:9' }).click();
  await page.getByRole('menuitem', { name: 'Use for all videos in this plan' }).click();
  await expect(page.getByText(/Not changed: It starts on a picture, so it keeps that picture's shape/)).toBeVisible();
  await expect(page.getByRole('button', { name: 'Aspect ratio: 16:9' })).toHaveCount(2);
  expect(seen.filter((c) => c.ratio)).toEqual([{ ratio: '16:9', orientation: 'landscape' }]);
});

test('on a 360 px panel the pills wrap and stay on the card', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('scene.panel.width', '360'));
  await page.setViewportSize({ width: 1100, height: 820 });
  await openWith(page, 'Card narrow', [
    video('Rain street', 'A wet street at night.', { workflow_title: 'Seedance 2.5 Flash' }),
    video('Doorway', 'At the red door.'),
  ]);
  const box = await card(page).boundingBox();
  expect(box && box.width).toBeLessThanOrEqual(362);
  const group = page.getByRole('group', { name: 'Settings of step 1' });
  const fits = await group.evaluate((el) => el.scrollWidth <= el.clientWidth + 1);
  expect(fits).toBe(true);
  const sound = await page.getByRole('button', { name: 'Sound: Silent' }).first().boundingBox();
  const model = await page
    .getByRole('button', { name: /^Model:/ })
    .first()
    .boundingBox();
  expect(sound && model && sound.x + sound.width <= (box?.x ?? 0) + (box?.width ?? 0)).toBe(true);
  await pictures(page, 'card-narrow-360');
});

test('Enter in the note box sends the change with the settings I chose, and never generates', async ({ page }) => {
  await playChanges(page);
  const plans: Request[] = [];
  const asked: string[] = [];
  page.on('request', (r) => {
    if (r.method() === 'POST' && /\/api\/agent\/plans(\/|$)/.test(new URL(r.url()).pathname)) plans.push(r);
  });
  await page.route('**/api/agent/plan', async (route) => {
    asked.push(String((route.request().postDataJSON() as { instruction: string }).instruction));
    await route.fulfill({
      status: 200,
      contentType: 'application/x-ndjson',
      body:
        JSON.stringify({
          type: 'plan',
          reply: 'Bluer now.',
          steps: [video('Rain street', 'A blue wet street.')],
          total: 96,
          activity: [],
          chips: {},
          seconds: 1,
        }) + '\n',
    });
  });
  await openWith(page, 'Card note', [video('Rain street', 'A wet street.')]);
  await page.getByRole('button', { name: 'Duration: 8s' }).click();
  await page.getByRole('menuitemradio', { name: '10 seconds', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Duration: 10s' })).toBeVisible();
  const note = page.getByLabel('What to change in this plan');
  await note.fill('make it bluer');
  await note.press('Enter');
  await expect(page.getByText('Bluer now.')).toBeVisible({ timeout: 15_000 });
  expect(asked[0]).toContain('Change the plan you just proposed (it was not run): make it bluer');
  expect(asked[0]).toContain('Keep these settings I chose on the card, unless my words above change them:');
  expect(asked[0]).toContain('- step 1 “Rain street”: 10 s');
  // what I chose is put back on the new plan
  await expect(page.getByRole('button', { name: 'Duration: 10s' })).toBeVisible();
  expect(plans).toEqual([]); // nothing was approved
});

test('"ok" in the note box is a change for the agent, never an approval', async ({ page }) => {
  const approved: string[] = [];
  page.on('request', (r) => {
    if (r.method() === 'POST' && /\/api\/agent\/plans(\/|$)/.test(new URL(r.url()).pathname)) approved.push(r.url());
  });
  await page.route('**/api/agent/plan', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/x-ndjson',
      body:
        JSON.stringify({ type: 'plan', reply: 'Noted.', steps: [], total: 0, activity: [], chips: {}, seconds: 1 }) +
        '\n',
    }),
  );
  await openWith(page, 'Card ok', [video('Rain street', 'A wet street.')]);
  const note = page.getByLabel('What to change in this plan');
  await note.fill('ok');
  await note.press('Enter');
  await expect(page.getByText('Noted.')).toBeVisible({ timeout: 15_000 });
  expect(approved).toEqual([]);
});

test('a limit that stops a plan or a message offers Ask for more (Task 6)', async ({ page }) => {
  const org = ((await (await page.request.get('/api/orgs')).json()) as { orgs: { ref: string; name: string }[] })
    .orgs[0];
  const stop = (detail: string) => ({
    status: 429,
    contentType: 'application/json',
    body: JSON.stringify({ detail, limit: { period: 'day', org: org.ref, need: 160, left: 0 } }),
  });
  await page.route('**/api/agent/plans', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ id: 990001 }) }),
  );
  await page.route('**/api/agent/plans/990001/approve', (route) =>
    route.fulfill(stop(`You have 0 credits left today in ${org.name}. This needs 160.`)),
  );
  await openWith(page, 'Card limit', [video('Rain street', 'A wet street.')]);
  await generate(page).click();
  await expect(page.getByText(`You have 0 credits left today in ${org.name}. This needs 160.`).first()).toBeVisible();
  const ask = page.getByTestId('agent-limit-stop').getByRole('button', { name: 'Ask for more' });
  await expect(ask).toBeVisible();
  await ask.click();
  const dialog = page.getByRole('dialog', { name: 'Ask for more' });
  await expect(dialog.getByRole('heading', { name: 'Ask for more' })).toBeVisible();
  await dialog.getByRole('button', { name: 'Cancel' }).click();

  // a message the limit refuses before it starts (here a change sent from the note box): the reply says so, with Ask
  // for more beside it
  await page.route('**/api/agent/plan', (route) =>
    route.fulfill(stop(`You have 0 credits left today in ${org.name}. This needs 2.`)),
  );
  await openWith(page, 'Card limit message', [video('Rain street', 'A wet street.')]);
  const note = page.getByLabel('What to change in this plan');
  await note.fill('one more shot of the rain');
  await note.press('Enter');
  await expect(page.getByText(`You have 0 credits left today in ${org.name}. This needs 2.`).first()).toBeVisible({
    timeout: 15_000,
  });
  await expect(page.getByTestId('agent-limit-stop').getByRole('button', { name: 'Ask for more' })).toHaveCount(1);
});
