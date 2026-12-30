// Task 42 (39-agent-stop-summary.md): the agent's Stop says what happened to every shot.
//
// A plan of three shots is being made: one clip already sent to a paid provider, two waiting. Stop generation sends
// one Stop to the studio; the summary under the plan says "2 shots cancelled, 1 is still being made and will be
// charged …"; it is kept with the conversation (there after a reload) and corrected when the clip is ready, and the
// clip arrives in the Library. A Stop that does not reach the studio says so, with Try again.
//
// The e2e studio has no model provider (global-setup.ts), so the paid provider and the plan's side of the studio are a
// stand-in here (page.route: the plan, the Stop and its report); the clip the provider "makes" is a real file put in
// the project's library. The server's own Stop (the order, the lock, credits returned once, the clip never let go) is
// backend/tests/test_task42.py's.

import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { expect, test, type Page, type Route } from '@playwright/test';
import { signIn } from './signin';

const HERE = dirname(fileURLToPath(import.meta.url));
const PLAN = 942001;
const PRICE = 400; // stored units: 40 credits

const json = (route: Route, body: unknown, status = 200) =>
  route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) }).catch(() => {});

const step = (name: string, job: string) => ({
  name,
  kind: 'video',
  job,
  settings: { workflow: 'video/@paid_clip', name, values: {} },
});

const RUN = {
  instruction: 'Three shots of the harbour',
  reply: 'Making three shots.',
  steps: [step('Harbour wide', 'job-sent'), step('Pier', 'job-wait1'), step('Gulls', 'job-wait2')],
  total: 3 * PRICE,
  state: 'approved',
  at: 1,
  approvedAt: 1,
  ui: {},
  plan: PLAN,
  planState: 'running',
};

const entry = (name: string, job: string, outcome: string, credits = PRICE) => ({
  plan: PLAN,
  step: 0,
  name,
  job,
  outcome,
  credits,
  reason: '',
});

/** The studio's plan and Stop, as a stand-in: the plan runs until stopped; the clip sent is made by the provider when
 *  `stand.made` is set. */
async function standIn(page: Page) {
  const stand = { stops: 0, reports: 0, made: false, unreachable: 0 };
  await page.route(new RegExp(`/api/agent/plans/${PLAN}$`), (route) =>
    json(route, {
      id: PLAN,
      state: stand.stops ? (stand.made ? 'stopped' : 'stopping') : 'running',
      total: 3 * PRICE,
      reserved_left: 0,
      steps: RUN.steps.map((s) => ({ job: s.job, made: null, error: '', waiting: false, skipped: false })),
    }),
  );
  const answer = () => ({
    at: 1767000000,
    entries: [
      entry('Harbour wide', 'job-sent', stand.made ? 'ready' : 'sent'),
      entry('Pier', 'job-wait1', 'cancelled'),
      entry('Gulls', 'job-wait2', 'cancelled'),
    ],
    plans: [{ id: PLAN, state: stand.made ? 'stopped' : 'stopping', returned: 0, pending: !stand.made }],
  });
  await page.route('**/api/agent/stop', (route) => {
    if (stand.unreachable > 0) {
      stand.unreachable -= 1;
      return route.abort('internetdisconnected');
    }
    stand.stops += 1;
    return json(route, answer());
  });
  await page.route('**/api/agent/stop/report', (route) => {
    stand.reports += 1;
    return json(route, answer());
  });
  return stand;
}

/** A project whose agent tab holds the running plan, and the panel open on it. */
async function openPlan(page: Page, name: string) {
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
  await put('agent-tab1', { runs: [RUN] });
  await page.goto(`/canvas/${place.ref}`);
  await expect(page.getByRole('textbox', { name: 'Message' })).toBeVisible({ timeout: 15_000 });
  return place;
}

const stopButton = (page: Page) => page.getByRole('button', { name: 'Stop generation' });
const summary = (page: Page) => page.getByTestId('stop-summary').locator('summary');

test.beforeEach(async ({ page }) => {
  await signIn(page);
  await page.addInitScript(() => localStorage.setItem('scene.panel.last-tab', 'agent'));
});

test('Stop with one clip sent and two waiting: the summary, kept after a reload, and the clip in the Library', async ({
  page,
}) => {
  const stand = await standIn(page);
  const place = await openPlan(page, `Stop summary ${Date.now()}`);
  await stopButton(page).click();
  await expect.poll(() => stand.stops).toBe(1);
  await expect(summary(page)).toHaveText(
    "Stopped. 2 shots cancelled, 1 is still being made and will be charged 40 credits. 80 credits returned. The plan's unused credits come back when it has ended.",
  );
  await summary(page).click(); // opening it shows a line per shot
  await expect(
    page.getByText('Already being made. It will be charged (40 credits) and go into the Library'),
  ).toBeVisible();
  await expect(page.getByText('Cancelled, 40 credits returned')).toHaveCount(2);

  // the provider makes the clip: it is filed in the project's library
  const up = await page.request.post('/api/library/upload', {
    multipart: {
      file: {
        name: 'Harbour wide.mp4',
        mimeType: 'video/mp4',
        buffer: readFileSync(join(HERE, 'fixtures', 'clip.mp4')),
      },
      project_id: String(place.id),
    },
  });
  expect(up.ok(), await up.text()).toBe(true);
  stand.made = true;

  // kept with the conversation: after a reload it is there, read again, and corrected
  await page.reload();
  await expect(summary(page)).toHaveText(
    'Stopped. 2 shots cancelled, 1 ready, charged 40 credits. 80 credits returned.',
    {
      timeout: 15_000,
    },
  );
  expect(stand.reports).toBeGreaterThanOrEqual(1);
  expect(stand.stops).toBe(1);
  const library = (await (await page.request.get(`/api/library?project=${place.id}`)).json()) as {
    items: { name: string }[];
  };
  expect(library.items.map((i) => i.name)).toContain('Harbour wide');
});

test("a Stop that doesn't reach the studio says so, and Try again stops it", async ({ page }) => {
  const stand = await standIn(page);
  stand.unreachable = 1;
  await openPlan(page, `Stop offline ${Date.now()}`);
  await stopButton(page).click();
  await expect(page.getByRole('alert').filter({ hasText: "Stop didn't reach Studio." })).toContainText(
    'Your shots are still being made.',
  );
  await expect(page.getByTestId('stop-summary')).toHaveCount(0); // nothing looks stopped
  await page.getByRole('button', { name: 'Try again' }).click();
  await expect.poll(() => stand.stops).toBe(1);
  await expect(summary(page)).toContainText('Stopped. 2 shots cancelled, 1 is still being made');
  await expect(page.getByRole('alert').filter({ hasText: "Stop didn't reach Studio." })).toHaveCount(0);
});
