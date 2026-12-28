// The agent's turn survives a refresh (backend/scene/turns.py, features/agent/turns.ts). The conversation, its saves
// and the plans are the test studio's own; the turn routes are answered here, on the network, by a small stand-in of
// the studio's turn (no language model is asked, and the test studio has none): what is tested is the page's side of
// it, a reload in the middle, Stop after a reload, and two windows where only one carries a plan on. The server's side
// is backend/tests/test_agent_turns.py.

import { expect, test, type BrowserContext, type Page, type Route } from '@playwright/test';
import { signIn } from './signin';

type Row = {
  id: string;
  tab: string;
  state: string;
  instruction: string;
  parts: unknown[];
  auto: boolean;
  changes: null;
  started: number;
  finished: number | null;
  kept: boolean;
  answer?: Record<string, unknown>;
};

const ndjson = (route: Route, lines: unknown[]) =>
  route
    .fulfill({
      status: 200,
      contentType: 'application/x-ndjson',
      body: lines.map((l) => JSON.stringify(l)).join('\n') + '\n',
    })
    .catch(() => {}); // the page went away (a reload) before the answer: nothing to answer

const json = (route: Route, body: unknown, status = 200) =>
  route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) }).catch(() => {});

const WORK = [
  { type: 'status', text: 'Reading' },
  { type: 'activity', icon: 'book', text: 'Read the script' },
];

/** The studio's turn routes, answered from one turn kept here. The message's own request and every watch after the
 *  first wait for release(); the first watch ends with the work so far and no last line, as a dropped connection does,
 *  so the page has to watch again by itself. Shared by every page of the context (two windows). */
async function standIn(
  context: BrowserContext,
  plan: Record<string, unknown> | ((post: number) => Record<string, unknown>),
  preset: Partial<Row> | null = null,
) {
  const stand = {
    turn: (preset
      ? {
          id: 'presetturn001',
          tab: 'tab1',
          state: 'running',
          instruction: '',
          parts: [],
          auto: false,
          changes: null,
          started: Date.now() / 1000,
          finished: null,
          kept: false,
          ...preset,
        }
      : null) as Row | null,
    posts: 0,
    watches: 0,
    keeps: [] as boolean[],
    stops: 0,
    release: () => {},
  };
  const released = new Promise<void>((done) => (stand.release = done));
  const answerOf = (post: number) => ({
    type: 'plan',
    steps: [],
    total: 0,
    activity: [],
    chips: {},
    seconds: 2,
    ...(typeof plan === 'function' ? plan(post) : plan),
  });
  const finish = () => {
    if (stand.turn && stand.turn.state === 'running')
      Object.assign(stand.turn, { state: 'done', answer: answerOf(stand.posts), finished: Date.now() / 1000 });
  };
  const last = () =>
    stand.turn?.state === 'done'
      ? [stand.turn.answer]
      : stand.turn?.state === 'stopped' || stand.turn?.state === 'interrupted'
        ? [{ type: stand.turn.state }]
        : [];

  await context.route('**/api/agent/plan', async (route) => {
    const body = route.request().postDataJSON() as {
      turn: string;
      run?: string;
      shown: string;
      parts: unknown[];
      auto: boolean;
    };
    stand.posts += 1;
    const post = stand.posts;
    stand.turn = {
      id: body.turn,
      tab: body.run || 'main',
      state: 'running',
      instruction: body.shown,
      parts: body.parts,
      auto: !!body.auto,
      changes: null,
      started: Date.now() / 1000,
      finished: null,
      kept: false,
    };
    await released;
    if (stand.turn?.id === body.turn && post === stand.posts) finish();
    await ndjson(route, [...WORK, ...last()]);
  });
  await context.route(/\/api\/agent\/turns(\?.*)?$/, (route) =>
    json(route, { turn: stand.turn && !stand.turn.kept ? stand.turn : null }),
  );
  await context.route(/\/api\/agent\/turns\/[^/?]+\/watch$/, async (route) => {
    stand.watches += 1;
    if (stand.turn?.state === 'running' && stand.watches === 1) return ndjson(route, WORK); // the connection drops
    if (stand.turn?.state === 'running') {
      await released;
      finish();
    }
    await ndjson(route, [...WORK, ...last()]);
  });
  await context.route(/\/api\/agent\/turns\/[^/?]+\/stop$/, (route) => {
    stand.stops += 1;
    if (stand.turn?.state === 'running') Object.assign(stand.turn, { state: 'stopped', finished: Date.now() / 1000 });
    return json(route, { state: stand.turn?.state ?? 'stopped' });
  });
  await context.route(/\/api\/agent\/turns\/[^/?]+\/kept$/, (route) => {
    const first = !!stand.turn && !stand.turn.kept; // one statement on the studio: the first window only
    if (stand.turn) stand.turn.kept = true;
    stand.keeps.push(first);
    return json(route, { first });
  });
  await context.route(/\/api\/agent\/turns\/[^/?]+$/, (route) =>
    stand.turn ? json(route, { turn: stand.turn }) : json(route, { detail: 'No such turn.' }, 404),
  );
  return stand;
}

/** An empty conversation on the boards of a fresh project, and the panel open on it. */
async function openFresh(page: Page, name: string, runs: unknown[] | null = null, open = true) {
  const place = (await (await page.request.post('/api/projects', { data: { name } })).json()) as {
    id: number;
    ref: string;
  };
  const put = (board: string, data: unknown) =>
    page.request.put(`/api/boards/${board}?project=${place.id}`, { data: { project: place.id, data } });
  await put('agent', {
    tabs: [{ id: 'tab1', name: 'Agent 1', created: 1, updated: 1, spent: null }],
    open: ['tab1'],
    active: 'tab1',
  });
  if (runs) await put('agent-tab1', { runs });
  if (open) await goTo(page, place.ref);
  return place;
}

async function goTo(page: Page, ref: string) {
  await page.goto(`/canvas/${ref}`);
  await expect(box(page)).toBeVisible({ timeout: 15_000 });
}

const box = (page: Page) => page.getByRole('textbox', { name: 'Message' });
const saved = async (page: Page, project: number) =>
  (
    (await (await page.request.get(`/api/boards/agent-tab1?project=${project}`)).json()) as {
      data: { runs?: { instruction: string; reply: string; turn?: string }[] };
    }
  ).data.runs ?? [];

async function send(page: Page, text: string) {
  await box(page).click();
  await page.keyboard.type(text);
  await page.keyboard.press('Enter');
}

test.beforeEach(async ({ page }) => {
  await signIn(page);
  await page.addInitScript(() => localStorage.setItem('scene.panel.last-tab', 'agent'));
});

test('a reload in the middle shows the message and the work so far, then the answer arrives once', async ({ page }) => {
  const stand = await standIn(page.context(), { reply: 'Done **thinking**.' });
  const place = await openFresh(page, 'Refresh mid-turn');
  await send(page, 'Hello agent');
  await expect.poll(() => stand.posts).toBe(1);
  await page.reload();
  await expect(box(page)).toBeVisible({ timeout: 15_000 });
  // the message, and the work so far (from a watch that dropped: the page watched again by itself)
  await expect(page.getByText('Hello agent', { exact: true })).toBeVisible();
  await expect(page.getByText('Read the script', { exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Stop', exact: true })).toBeVisible();
  await expect.poll(() => stand.watches).toBeGreaterThanOrEqual(2);
  await expect(page.getByText(/didn’t load|went wrong/i)).toHaveCount(0); // a dropped watch is not an error
  stand.release();
  await expect(page.getByText('thinking', { exact: true })).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText('thinking', { exact: true })).toHaveCount(1);
  await expect(page.getByText('Hello agent', { exact: true })).toHaveCount(1);
  // kept once in the saved conversation, with its turn; the studio was asked once
  await expect
    .poll(async () => (await saved(page, place.id)).map((r) => [r.instruction, r.reply, r.turn]))
    .toEqual([['Hello agent', 'Done **thinking**.', stand.turn!.id]]);
  await expect.poll(() => stand.keeps).toEqual([true]);
  expect(stand.posts).toBe(1);
  // and a reload after that shows it once, from the conversation
  await page.reload();
  await expect(page.getByText('thinking', { exact: true })).toHaveCount(1, { timeout: 15_000 });
});

test('Stop after a reload stops the turn, gives the message back, and nothing comes back later', async ({ page }) => {
  const stand = await standIn(page.context(), { reply: 'Should never show.' });
  const place = await openFresh(page, 'Refresh then stop');
  await send(page, 'Stop me');
  await expect.poll(() => stand.posts).toBe(1);
  await page.reload();
  await expect(page.getByText('Stop me', { exact: true })).toBeVisible({ timeout: 15_000 });
  await page.getByRole('button', { name: 'Stop', exact: true }).click();
  await expect.poll(() => stand.turn?.state).toBe('stopped');
  expect(stand.stops).toBe(1);
  await expect(box(page)).toHaveText('Stop me'); // back in the box, as Stop always did
  await expect(page.getByRole('button', { name: 'Stop', exact: true })).toHaveCount(0);
  stand.release(); // an answer, had it come, goes nowhere
  await expect.poll(() => stand.keeps).toEqual([true]);
  await page.reload();
  await expect(box(page)).toBeVisible({ timeout: 15_000 });
  await expect(page.getByRole('heading', { name: 'What are we making?' })).toBeVisible();
  await expect(page.getByText('Should never show.')).toHaveCount(0);
  expect(await saved(page, place.id)).toEqual([]);
});

test('two windows on one conversation with "Allow all": one plan is made and approved, not two', async ({ page }) => {
  await page.request.put('/api/agent/preferences', { data: { permission: 'all' } });
  try {
    const step = {
      name: 'Kite',
      kind: 'image',
      credits: 0,
      prompt: 'A red kite over green hills',
      workflow_title: 'FLUX.2',
      settings: { workflow: 'image/flux', values: {} },
      current: { orientation: 'landscape', resolution: 720 },
      menu: { workflows: [], shapes: true, resolutions: [720, 1080], durations: [] },
      uses: [],
    };
    const stand = await standIn(page.context(), { reply: 'One shot.', steps: [step], total: 0 });
    const made: string[] = [];
    page.context().on('request', (r) => {
      if (r.method() === 'POST' && /\/api\/agent\/plans$/.test(new URL(r.url()).pathname)) made.push(r.url());
    });
    const place = await openFresh(page, 'Two windows');
    const other = await page.context().newPage();
    await goTo(other, place.ref);
    await send(page, 'A kite');
    await expect.poll(() => stand.posts).toBe(1);
    await other.reload(); // the second window comes back to the turn too, and watches it
    await expect(other.getByText('A kite', { exact: true })).toBeVisible({ timeout: 15_000 });
    stand.release();
    await expect.poll(() => stand.keeps.length, { timeout: 15_000 }).toBeGreaterThanOrEqual(1);
    await expect.poll(() => made.length, { timeout: 15_000 }).toBe(1);
    await page.waitForTimeout(2500); // the other window had its chance: still one
    expect(made).toHaveLength(1);
    expect(stand.keeps.filter((first) => first)).toHaveLength(1);
    await other.close();
  } finally {
    await page.request.put('/api/agent/preferences', { data: { permission: 'always' } });
  }
});

const plainRun = (extra: Record<string, unknown>) => ({
  instruction: 'Earlier',
  parts: [{ text: 'Earlier' }],
  reply: 'Saved the plan.',
  activity: [],
  chips: {},
  steps: [],
  total: 0,
  state: 'answered',
  at: 1_700_000_000_000,
  ui: {},
  ...extra,
});

test('a turn that finished with no page open is there when the page comes back, once', async ({ page }) => {
  const stand = await standIn(page.context(), { reply: 'Finished while you were away.' });
  const place = await openFresh(page, 'Finished away');
  await send(page, 'Work while I am gone');
  await expect.poll(() => stand.posts).toBe(1);
  await page.close(); // the page is closed; the studio finishes the turn
  stand.release();
  await expect.poll(() => stand.turn?.state).toBe('done');
  const back = await page.context().newPage();
  await goTo(back, place.ref);
  await expect(back.getByText('Finished while you were away.')).toHaveCount(1, { timeout: 15_000 });
  await expect(back.getByText('Work while I am gone', { exact: true })).toHaveCount(1);
  await expect.poll(() => stand.keeps).toEqual([true]);
  await expect
    .poll(async () => (await saved(back, place.id)).map((r) => r.reply))
    .toEqual(['Finished while you were away.']);
  expect(stand.posts).toBe(1);
});

test('a turn a restart interrupted is said, and not sent again', async ({ page }) => {
  const stand = await standIn(
    page.context(),
    { reply: 'never' },
    {
      state: 'interrupted',
      instruction: 'Make a fox film',
      parts: [{ text: 'Make a fox film' }],
    },
  );
  const place = await openFresh(page, 'Interrupted');
  await expect(page.getByText('Make a fox film', { exact: true })).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText('Studio restarted before the agent finished. Send it again to go on.')).toBeVisible();
  await expect.poll(() => stand.keeps).toEqual([true]);
  await page.waitForTimeout(2000);
  expect(stand.posts).toBe(0);
  await expect.poll(async () => (await saved(page, place.id)).map((r) => r.instruction)).toEqual(['Make a fox film']);
});

test('a message the studio never got goes back in the box after a refresh', async ({ page }) => {
  await standIn(page.context(), { reply: 'never' });
  const place = await openFresh(page, 'Never arrived');
  await page.evaluate(
    (key) => sessionStorage.setItem(key, JSON.stringify({ turn: 'neverarrived01', pieces: ['My lost words'] })),
    `scene.unsent.${place.id}.tab1`,
  );
  await page.reload();
  await expect(box(page)).toHaveText('My lost words', { timeout: 15_000 });
  expect(await page.evaluate((key) => sessionStorage.getItem(key), `scene.unsent.${place.id}.tab1`)).toBeNull();
});

test('a conversation that fails to load says so with Try again, never as a new one', async ({ page }) => {
  await standIn(page.context(), { reply: 'never' });
  const place = await openFresh(page, 'Load fails', null, false);
  let fail = true;
  await page.route(/\/api\/boards\/agent-tab1\?/, (route) =>
    fail && route.request().method() === 'GET'
      ? json(route, { detail: 'The database is busy.' }, 500)
      : route.continue(),
  );
  await goTo(page, place.ref);
  await expect(page.getByText('This conversation didn’t load')).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText('The database is busy.')).toBeVisible();
  await expect(page.getByRole('heading', { name: 'What are we making?' })).toHaveCount(0);
  fail = false;
  await page.getByRole('button', { name: 'Try again' }).click();
  await expect(page.getByRole('heading', { name: 'What are we making?' })).toBeVisible();
});

test('a reload during an automatic "Continue the run" rejoins it, and the run then goes on once', async ({ page }) => {
  const stand = await standIn(page.context(), (post) =>
    post === 1 ? { reply: 'Saved the shot list.', continues: true } : { reply: 'Planned the rest.' },
  );
  const continues: string[] = [];
  page.context().on('request', (r) => {
    if (r.method() === 'POST' && new URL(r.url()).pathname === '/api/agent/plan')
      continues.push(String((r.postDataJSON() as { shown?: string }).shown));
  });
  // the newest turn only saved its work: the page carries the run on by itself as it opens
  const place = await openFresh(page, 'Auto continue', [plainRun({ continues: true })]);
  await expect.poll(() => stand.posts).toBe(1);
  expect(stand.turn?.auto).toBe(true);
  await page.reload();
  await expect(box(page)).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText('Carried on by itself', { exact: true })).toBeVisible();
  stand.release();
  await expect(page.getByText('Saved the shot list.')).toBeVisible({ timeout: 15_000 });
  // its answer goes on: the next "Continue the run" is sent once, by this page
  await expect.poll(() => stand.posts, { timeout: 15_000 }).toBe(2);
  await expect(page.getByText('Planned the rest.')).toBeVisible({ timeout: 15_000 });
  await page.waitForTimeout(2500);
  expect(stand.posts).toBe(2);
  expect(continues.filter((c) => c.startsWith('Continue the run'))).toHaveLength(2); // the first before the reload
  await expect
    .poll(async () => (await saved(page, place.id)).map((r) => r.reply))
    .toEqual(['Saved the plan.', 'Saved the shot list.', 'Planned the rest.']);
});
