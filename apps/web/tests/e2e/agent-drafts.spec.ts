// The agent's reply shown as it is written (backend/scene/drafts.py, features/agent/LiveTurn.tsx): "draft" lines, each
// the whole reply so far, grow in the chat; the plan line that ends the turn puts the finished reply in their place; a
// reload in the middle shows the newest draft. No language model is asked (the test studio has none): the message's
// stream and the turn's watch are played here, inside the page, a line at a time, as the studio sends them; the turn
// routes are answered on the network. The server's side is backend/tests/test_drafts.py.

import { expect, test, type BrowserContext, type Page, type Route } from '@playwright/test';
import { signIn } from './signin';

type Row = Record<string, unknown> & { id: string; state: string; kept: boolean };

const json = (route: Route, body: unknown, status = 200) =>
  route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) }).catch(() => {});

/** The message's request and every watch of a turn are answered by a stream this test writes to (window.__push). */
function playedStreams() {
  const w = window as unknown as {
    __streams: ReadableStreamDefaultController<Uint8Array>[];
    __turn: string;
    __push: (line: unknown) => void;
  };
  w.__streams = [];
  w.__turn = '';
  const original = window.fetch.bind(window);
  window.fetch = (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(typeof input === 'string' || input instanceof URL ? input : input.url, location.href);
    const played = url.pathname === '/api/agent/plan' || /^\/api\/agent\/turns\/[^/]+\/watch$/.test(url.pathname);
    if (!played) return original(input, init);
    if (url.pathname === '/api/agent/plan') w.__turn = String(JSON.parse(String(init?.body || '{}')).turn || '');
    let control: ReadableStreamDefaultController<Uint8Array> | null = null;
    const body = new ReadableStream<Uint8Array>({ start: (c) => void (control = c) });
    w.__streams.push(control!);
    init?.signal?.addEventListener('abort', () => {
      try {
        control!.error(new DOMException('Aborted', 'AbortError'));
      } catch {
        /* closed already */
      }
    });
    return Promise.resolve(new Response(body, { status: 200, headers: { 'Content-Type': 'application/x-ndjson' } }));
  };
  const encoder = new TextEncoder();
  w.__push = (line: unknown) => {
    const newest = w.__streams[w.__streams.length - 1];
    newest.enqueue(encoder.encode(JSON.stringify(line) + '\n'));
    if ((line as { type?: string }).type === 'plan') newest.close();
  };
}

const push = (page: Page, line: unknown) =>
  page.evaluate((l) => (window as unknown as { __push: (x: unknown) => void }).__push(l), line);
const streams = (page: Page) =>
  page.evaluate(() => (window as unknown as { __streams: unknown[] }).__streams.length);

/** The turn routes, answered from the one turn kept here. */
async function turnRoutes(context: BrowserContext) {
  const stand = { turn: null as Row | null, keeps: 0 };
  await context.route(/\/api\/agent\/turns(\?.*)?$/, (route) =>
    json(route, { turn: stand.turn && !stand.turn.kept ? stand.turn : null }),
  );
  await context.route(/\/api\/agent\/turns\/[^/?]+\/kept$/, (route) => {
    const first = !!stand.turn && !stand.turn.kept;
    if (stand.turn) stand.turn.kept = true;
    stand.keeps += 1;
    return json(route, { first });
  });
  await context.route(/\/api\/agent\/turns\/[^/?]+$/, (route) =>
    stand.turn ? json(route, { turn: stand.turn }) : json(route, { detail: 'No such turn.' }, 404),
  );
  return stand;
}

const box = (page: Page) => page.getByRole('textbox', { name: 'Message' });

async function openFresh(page: Page, name: string) {
  const place = (await (await page.request.post('/api/projects', { data: { name } })).json()) as {
    id: number;
    ref: string;
  };
  await page.request.put(`/api/boards/agent?project=${place.id}`, {
    data: {
      project: place.id,
      data: { tabs: [{ id: 'tab1', name: 'Agent 1', created: 1, updated: 1, spent: null }], open: ['tab1'], active: 'tab1' },
    },
  });
  await page.goto(`/canvas/${place.ref}`);
  await expect(box(page)).toBeVisible({ timeout: 15_000 });
  return place;
}

const REPLY = 'A dog runs along the **beach** at dawn.\n\nThe waves roll in behind it, and the light is soft and warm.';
// the reply as Claude writes it, a few words more in each draft
const DRAFTS = [
  'A dog',
  'A dog runs along the',
  'A dog runs along the **beach** at dawn.',
  'A dog runs along the **beach** at dawn.\n\nThe waves roll',
  'A dog runs along the **beach** at dawn.\n\nThe waves roll in behind it, and the',
];
const shown = (text: string) => text.replace(/\*\*/g, '').replace(/\n\n/g, '');

test.beforeEach(async ({ page }) => {
  await signIn(page);
  await page.addInitScript(() => localStorage.setItem('scene.panel.last-tab', 'agent'));
  await page.addInitScript(playedStreams);
});

test('drafts grow, a reload in the middle shows the newest one, and the finished reply takes their place', async ({
  page,
}) => {
  const stand = await turnRoutes(page.context());
  await openFresh(page, 'Drafts');
  await box(page).click();
  await page.keyboard.type('A dog on the beach');
  await page.keyboard.press('Enter');
  await expect.poll(() => streams(page)).toBe(1);
  const draft = page.getByTestId('draft');
  await push(page, { type: 'status', text: 'Thinking…' });
  await expect(draft).toHaveCount(0); // nothing written yet: no empty reply
  for (const text of DRAFTS.slice(0, 3)) {
    await push(page, { type: 'draft', text });
    await expect(draft).toHaveText(shown(text)); // each replaces the last, never added below it
  }
  await expect(draft).toHaveCount(1);
  await expect(draft.locator('b')).toHaveText('beach'); // drawn as the finished reply is

  // a reload in the middle: the studio sends the turn's lines so far, of which only the newest draft is kept
  const turn = await page.evaluate(() => (window as unknown as { __turn: string }).__turn);
  stand.turn = {
    id: turn,
    tab: 'tab1',
    state: 'running',
    instruction: 'A dog on the beach',
    parts: [{ text: 'A dog on the beach' }],
    auto: false,
    changes: null,
    started: Date.now() / 1000,
    finished: null,
    kept: false,
  };
  await page.reload();
  await expect(box(page)).toBeVisible({ timeout: 15_000 });
  await expect.poll(() => streams(page)).toBe(1);
  await push(page, { type: 'activity', id: 'a1', tool: 'thinking', state: 'done', icon: 'think', text: 'Thought' });
  await push(page, { type: 'draft', text: DRAFTS[3] });
  await expect(page.getByText('A dog on the beach', { exact: true })).toBeVisible();
  await expect(draft).toHaveText(shown(DRAFTS[3]));
  await push(page, { type: 'draft', text: DRAFTS[4] });
  await expect(draft).toHaveText(shown(DRAFTS[4]));

  // the plan line ends the turn: the finished reply, once, and no draft
  stand.turn.state = 'done';
  await push(page, { type: 'plan', reply: REPLY, steps: [], total: 0, activity: [], chips: {}, seconds: 4 });
  await expect(draft).toHaveCount(0);
  await expect(page.getByText('The waves roll in behind it, and the light is soft and warm.')).toHaveCount(1);
  await expect(page.getByText('beach', { exact: true })).toHaveCount(1);
  await expect.poll(() => stand.keeps).toBeGreaterThanOrEqual(1);
});

test('the chat follows a growing draft unless the person scrolled up, and stays put when the reply arrives', async ({
  page,
}) => {
  await page.setViewportSize({ width: 1280, height: 720 });
  await turnRoutes(page.context());
  await openFresh(page, 'Drafts scrolling');
  await box(page).click();
  await page.keyboard.type('A long story');
  await page.keyboard.press('Enter');
  await expect.poll(() => streams(page)).toBe(1);
  const log = page.locator('[class*="agent-log"]:not([class*="agent-log-wrap"])').first();
  const left = () => log.evaluate((n) => n.scrollHeight - n.scrollTop - n.clientHeight);
  const lines = Array.from({ length: 40 }, (_, n) => `Line ${n + 1} of the story, written a little at a time.`);
  for (const count of [10, 20, 30]) {
    await push(page, { type: 'draft', text: lines.slice(0, count).join('\n\n') });
    await expect(page.getByTestId('draft')).toContainText(`Line ${count} of`);
    await expect.poll(left).toBeLessThan(48); // followed to the end
  }
  // the person scrolls up to read: new words do not take them away
  await log.evaluate((n) => {
    n.scrollTop = 0;
    n.dispatchEvent(new Event('scroll'));
  });
  await push(page, { type: 'draft', text: lines.slice(0, 40).join('\n\n') });
  await expect(page.getByTestId('draft')).toContainText('Line 40 of');
  expect(await log.evaluate((n) => n.scrollTop)).toBe(0);
  await push(page, { type: 'plan', reply: lines.join('\n\n'), steps: [], total: 0, activity: [], chips: {}, seconds: 4 });
  await expect(page.getByTestId('draft')).toHaveCount(0);
  await expect(page.getByText('Line 40 of the story, written a little at a time.')).toHaveCount(1);
  expect(await log.evaluate((n) => n.scrollTop)).toBe(0); // still where they were reading
});
