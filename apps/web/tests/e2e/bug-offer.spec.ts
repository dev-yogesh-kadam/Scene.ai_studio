// Task 33 part 3 (30-home-models-bugs-invites.md): the agent offers to report a bug. A card the studio drafted
// (bug_offers, made here straight in the test studio's throwaway database, as an error of ours would make it) shows
// under its turn: "Something went wrong. Send a report to the Scene.ai team?" with Send report, See what is sent and
// Not now. Nothing is in bug_reports before the click; See what is sent opens the form filled in; Send report sends
// once ("Sent. Report BUG-…, thank you."), so after a refresh too; the hourly limit is said and the draft kept; Not now
// takes it away. Slack is not set up in the test studio: nothing leaves. Pictures of each state go to SCENE_SHOTS_DIR.

import { mkdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { expect, test, type Page } from '@playwright/test';
import { ACCOUNTS } from './accounts';
import { runSql } from './db';
import { signIn } from './signin';
import { watch } from './watch';

const HERE = dirname(fileURLToPath(import.meta.url));
const SHOTS = process.env.SCENE_SHOTS_DIR || join(HERE, '..', '..', 'test-results', 'shots');
const TURN = 'turn-e2ebug0001';

const run = {
  instruction: 'A rainy street at night',
  parts: [{ text: 'A rainy street at night' }],
  turn: TURN,
  reply: 'The agent stopped. Try again.',
  error: true,
  thought: '',
  activity: [],
  seconds: 3,
  chips: {},
  memoryUsed: [],
  steps: [],
  total: 0,
  state: 'answered',
  at: 1_700_000_000_000,
  ui: {},
  llm: null,
  question: null,
  questions: [],
  continues: false,
  context: null,
};

const DRAFT = {
  title: 'The agent stopped with an error',
  type: 'Agent chat',
  description:
    'What the person was doing: a message to the agent in the chat (its words are not in this report).\n' +
    'What happened: the agent’s turn ended with an error the studio did not expect: KeyError\nTurn: ' +
    TURN,
  facts: { turn: TURN },
};

async function openWithCard(page: Page, name: string, turn = TURN) {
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
  await put('agent-tab1', { runs: [{ ...run, turn }], workflows: [] });
  runSql(
    'INSERT INTO bug_offers (user_id, project_id, tab, turn_id, source, fingerprint, draft, status, created) ' +
      "SELECT id, %s, 'tab1', %s, 'turn', %s, %s::jsonb, 'offered', now() FROM users WHERE email = %s",
    [place.id, turn, 'turn:e2e:' + turn, JSON.stringify(DRAFT), ACCOUNTS.user.email],
  );
  await page.goto(`/canvas/${place.ref}`);
  await expect(page.getByRole('textbox', { name: 'Message' })).toBeVisible({ timeout: 15_000 });
  return place;
}

const reports = () => Number(runSql('SELECT COUNT(*) FROM bug_reports')[0][0]);
const card = (page: Page) => page.getByTestId('bug-offer');
const shot = (page: Page, name: string, theme: string) =>
  page.screenshot({ path: join(SHOTS, `bug-card-${name}-${theme}.png`) });

test.beforeAll(() => mkdirSync(SHOTS, { recursive: true }));
test.beforeEach(async ({ page }) => {
  await signIn(page);
  runSql('DELETE FROM bug_reports WHERE user_id = (SELECT id FROM users WHERE email = %s)', [ACCOUNTS.user.email]);
});

for (const theme of ['dark', 'light'] as const) {
  test(`the card under the turn: See what is sent, then Send report once, sent after a refresh (${theme})`, async ({
    page,
  }) => {
    const problems = watch(page);
    await page.emulateMedia({ colorScheme: theme, reducedMotion: 'reduce' });
    await openWithCard(page, `Bug card ${theme}`, `${TURN}${theme === 'dark' ? 'd' : 'l'}`);
    await expect(card(page)).toContainText('Something went wrong. Send a report to the Scene.ai team?');
    await expect(card(page).getByRole('button', { name: 'Send report' })).toBeVisible();
    await expect(card(page).getByRole('button', { name: 'Not now' })).toBeVisible();
    const before = reports();
    await shot(page, 'offered', theme);
    // See what is sent: the form, filled in with the draft, editable; closing it sends nothing
    await card(page).getByRole('button', { name: 'See what is sent' }).click();
    const form = page.getByRole('dialog');
    await expect(form.getByRole('textbox', { name: /title/i })).toHaveValue(DRAFT.title);
    await expect(form.getByRole('textbox', { name: /what happened|description/i })).toHaveValue(/KeyError/);
    await shot(page, 'see-what-is-sent', theme);
    await form.getByRole('button', { name: 'Cancel' }).click();
    await expect(page.getByRole('dialog')).toHaveCount(0);
    expect(reports()).toBe(before);
    // Send report, clicked twice quickly: one report
    const send = card(page).getByRole('button', { name: 'Send report' });
    await send.dblclick();
    await expect(card(page)).toHaveText(/^Sent\. Report BUG-\d+, thank you\.$/);
    expect(reports()).toBe(before + 1);
    await shot(page, 'sent', theme);
    await page.reload();
    await expect(card(page)).toHaveText(/^Sent\. Report BUG-\d+, thank you\.$/);
    expect(problems.filter((p) => !p.includes('/api/agent/status'))).toEqual([]);
  });
}

test('the hourly limit is said and the draft kept; Not now takes the card away', async ({ page }) => {
  await page.emulateMedia({ colorScheme: 'dark', reducedMotion: 'reduce' });
  // ten reports in the last hour already
  for (let n = 0; n < 10; n++)
    runSql(
      'INSERT INTO bug_reports (user_id, title, type, description, next_try, created) ' +
        "SELECT id, 'Earlier', 'Other', 'Earlier report', now(), now() FROM users WHERE email = %s",
      [ACCOUNTS.user.email],
    );
  await openWithCard(page, 'Bug card limit', `${TURN}lim`);
  await card(page).getByRole('button', { name: 'Send report' }).click();
  await expect(card(page).getByRole('alert')).toHaveText(/in the last hour/);
  await expect(card(page).getByRole('button', { name: 'Send report' })).toBeEnabled();
  expect(reports()).toBe(10);
  for (const theme of ['dark', 'light'] as const) {
    await page.emulateMedia({ colorScheme: theme, reducedMotion: 'reduce' });
    await shot(page, 'limit', theme);
  }
  await card(page).getByRole('button', { name: 'Not now' }).click();
  await expect(card(page)).toHaveCount(0);
  await page.reload();
  await expect(page.getByRole('textbox', { name: 'Message' })).toBeVisible({ timeout: 15_000 });
  await expect(card(page)).toHaveCount(0);
});
