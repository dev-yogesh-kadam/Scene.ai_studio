// Task 41 (38-price-shown-and-no-double-charge.md): the price shown is the price paid, and one click is one job.
//
// 1. On Create, the length is changed from 5 to 15 seconds at once while the answer for 5 s is held back: the price
//    shown is the one for 15 s, also after the late answer for 5 s arrives (it is dropped). The model list, the model
//    and the price are the test's own (page.route): nothing is made.
// 2. The answer of POST /api/jobs is dropped on its way back (the job was made and charged): the page sends the same
//    request again by itself with the same submission id, and the studio answers with that job. One job, one charge.
//    The studio's side is a fake in page.route (the e2e studio has no model provider); the server's own handling of a
//    repeated submission is backend/tests/test_task41.py's.

import { expect, test } from '@playwright/test';
import { signIn } from './signin';

const WF = 'video/@t41_clip';
const CATALOG = {
  kinds: ['video'],
  default: WF,
  workflows: [{ id: WF, kind: 'video', title: 'Task 41 clip', description: 'A clip priced by its length.' }],
};
const WORKFLOW = {
  id: WF,
  title: 'Task 41 clip',
  description: 'A clip priced by its length.',
  controls: [
    { id: 'p', label: 'Prompt', role: 'prompt', type: 'text', default: '' },
    { id: 'd', label: 'Duration', role: 'duration', type: 'number', default: 5 },
  ],
  options: [],
  refs: [],
  slots: {},
  size: null,
  resolutions: [],
  confirm: [],
  hints: [],
};
const quoteFor = (seconds: number) => ({
  credits: seconds * 100, // 10 credits a second, in stored units
  text: `About ${seconds} s`,
  seconds,
  balance: 100_000,
  payer: 'Price team',
});

test('the price shown is the one for the newest settings: a held-back answer for 5 s never replaces 15 s', async ({
  page,
}) => {
  await signIn(page);
  await page.route(/\/api\/workflows(\?.*)?$/, (route) => route.fulfill({ json: CATALOG }));
  await page.route(/\/api\/workflows\/video\/@t41_clip$/, (route) => route.fulfill({ json: WORKFLOW }));
  let heldFor5 = 0;
  await page.route('**/api/estimate', async (route) => {
    const body = route.request().postDataJSON() as { values?: Record<string, unknown> };
    const seconds = Number(body.values?.d ?? 5);
    if (seconds === 5) {
      heldFor5++;
      await new Promise((r) => setTimeout(r, 2500)); // the first answer, held back
    }
    try {
      await route.fulfill({ json: quoteFor(seconds) });
    } catch {
      // the page cancelled this question (a newer one was asked): nothing to answer
    }
  });
  await page.goto('/create');
  await page.getByRole('button', { name: 'Video', exact: true }).click();
  await expect(page.getByRole('combobox', { name: 'Model' })).toHaveValue(WF);
  await expect.poll(() => heldFor5).toBeGreaterThan(0); // the question for 5 s is on its way, unanswered
  await page.getByRole('button', { name: '15 s', exact: true }).click();
  const generate = page.getByRole('button', { name: /^Generate/ });
  await expect(generate).toContainText('150 credits');
  await page.waitForTimeout(3000); // the late answer for 5 s has arrived by now
  await expect(generate).toContainText('150 credits');
  await expect(generate).not.toHaveText(/(^|\D)50 credits/);
  await expect(page.getByTestId('create-price')).toHaveAttribute('data-state', 'ready');
});

test('a dropped answer of POST /api/jobs: the same press is sent again, one job, the balance down once', async ({
  page,
}) => {
  // Self-contained: the model, its price and the studio's side of POST /api/jobs are this test's own (the e2e studio
  // has no model provider). The fake studio keeps one job per submission id and charges it once, as create_job does.
  await signIn(page);
  await page.route(/\/api\/workflows(\?.*)?$/, (route) => route.fulfill({ json: CATALOG }));
  await page.route(/\/api\/workflows\/video\/@t41_clip$/, (route) => route.fulfill({ json: WORKFLOW }));
  await page.route('**/api/estimate', (route) => route.fulfill({ json: quoteFor(5) }));
  const made = new Map<string, { id: string; credits: number }>();
  let balance = 100_000;
  const sent: { submission: string; max_credits: number }[] = [];
  await page.route('**/api/jobs', async (route) => {
    if (route.request().method() !== 'POST') return route.continue();
    const body = route.request().postData() || '';
    const settings = JSON.parse(/\{"workflow"[\s\S]*\}/.exec(body)?.[0] ?? '{}') as {
      submission: string;
      max_credits: number;
    };
    sent.push({ submission: settings.submission, max_credits: settings.max_credits });
    const first = made.get(settings.submission);
    if (first) return route.fulfill({ json: { ...first, repeated: true } });
    const job = { id: `job${made.size + 1}`, credits: 500 };
    made.set(settings.submission, job);
    balance -= job.credits; // made and charged...
    if (sent.length === 1) return route.abort('failed'); // ...and the first answer never reaches the page
    return route.fulfill({ json: job });
  });

  await page.goto('/create');
  await page.getByRole('button', { name: 'Video', exact: true }).click();
  await expect(page.getByRole('combobox', { name: 'Model' })).toHaveValue(WF);
  await page.locator('textarea').first().fill('A lighthouse at dusk');
  await expect(page.getByTestId('create-price')).toHaveAttribute('data-state', 'ready');
  await page.getByRole('button', { name: /^Generate/ }).click();

  await expect.poll(() => sent.length, { timeout: 10_000 }).toBe(2); // sent again by itself, after a second
  expect(sent[0].submission).toMatch(/^[A-Za-z0-9-]{8,64}$/);
  expect(sent[1].submission).toBe(sent[0].submission); // the same press
  expect(sent.map((s) => s.max_credits)).toEqual([500, 500]); // the price shown
  await expect(page.getByText("Studio didn't answer")).toHaveCount(0);
  await expect(page.getByRole('button', { name: /^Generate/ })).toBeEnabled();
  expect(made.size).toBe(1); // one job
  expect(balance).toBe(100_000 - 500); // the balance down once
  await page.waitForTimeout(4500); // nothing more is sent by itself
  expect(sent).toHaveLength(2);
});
