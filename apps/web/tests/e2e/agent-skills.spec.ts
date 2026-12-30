// Task 37E: the console's Agent section has a Skills view for an admin: per skill (Studio and craft skills by title,
// users' own skills as one group), how often it ran, finished and failed turns, its jobs' failures and retakes, its
// grade; filtered by period and organization. Never a skill's text or mark, never a user's own skill's name.

import { expect, test } from '@playwright/test';
import { CONSOLE } from '../../playwright.config';
import { ACCOUNTS } from './accounts';
import { runSql } from './db';

const USE =
  'INSERT INTO skill_uses (run, user_id, org_id, skill, kind, outcome, grade, at) ' +
  'SELECT %s, u.id, (SELECT org_id FROM organization_members WHERE user_id = u.id ORDER BY joined LIMIT 1), %s, %s, %s, %s, now() - make_interval(days => %s) ' +
  'FROM users u WHERE u.email = %s ON CONFLICT DO NOTHING';
const JOB =
  'INSERT INTO jobs (id, user_id, name, workflow, kind, settings, status, created) ' +
  "SELECT %s, u.id, %s, 'video/x', 'video', %s::jsonb, %s, now() FROM users u WHERE u.email = %s ON CONFLICT (id) DO NOTHING";

test.beforeAll(() => {
  const who = ACCOUNTS.user.email;
  runSql('DELETE FROM skill_uses');
  runSql(USE, ['e2eskill1', 'reel', 'studio', 'done', 0.75, 0, who]);
  runSql(USE, ['e2eskill1', 'director-horror', 'craft', 'done', 0.75, 0, who]);
  runSql(USE, ['e2eskill1', '', 'user', 'done', null, 0, who]);
  runSql(USE, ['e2eskill2', 'reel', 'studio', 'failed', null, 0, who]);
  runSql(USE, ['e2eskill4', 'reel', 'studio', '', null, 0, who]); // open or stopped
  runSql(USE, ['e2eskill3', 'ad-film', 'studio', 'done', null, 12, who]); // 12 days ago: only in 30 days
  const turn = (take?: number) =>
    JSON.stringify({ turn: { run: 'e2eskill1', name: 'Agent turn' }, ...(take ? { shot: { id: 's1', take } } : {}) });
  runSql(JOB, ['e2eskjob1', 'Skill job 1', turn(), 'failed', who]);
  runSql(JOB, ['e2eskjob2', 'Skill job 2', turn(2), 'done', who]);
});

test('Agent, Skills: each skill by title with its turns, failures, retakes and grade; by period', async ({ page }) => {
  const { email, password } = ACCOUNTS.admin;
  expect((await page.request.post(CONSOLE + '/api/console/login', { data: { email, password } })).ok()).toBe(true);
  await page.goto(`${CONSOLE}/agent`);
  const main = page.getByRole('main');
  await main.getByRole('button', { name: 'Skills', exact: true }).click();

  const studio = main.locator('[data-skill-group="studio"]');
  const reel = studio.getByRole('row').filter({ hasText: 'Reel and social video' });
  // Turns 3, People 1, Finished 1, Failed 1, Open or stopped 1, Jobs 2, Jobs failed 1, Retakes 1, Grade 75% (1)
  await expect(reel.getByRole('cell')).toHaveText([
    'Reel and social video',
    '3',
    '1',
    '1',
    '1',
    '1',
    '2',
    '1',
    '1',
    '75% (1)',
  ]);
  await expect(studio.getByText('Ad film')).toHaveCount(0); // 12 days ago: not in 7 days
  await expect(main.locator('[data-skill-group="craft"]').getByText('Craft Director · Horror')).toBeVisible();
  await expect(
    main.locator('[data-skill-group="user"]').getByRole('cell', { name: "Users' own skills" }),
  ).toBeVisible();
  await expect(main.getByText(/SAI-[A-Z0-9]+-[A-Z0-9]+/)).toHaveCount(0); // no skill's mark

  await main.getByRole('button', { name: '30 days' }).click();
  await expect(studio.getByRole('row').filter({ hasText: /^Ad film/ })).toBeVisible();
  await expect(main.getByLabel('Organization')).toBeVisible();
});

test("Agent, Skills: the answer is an admin's only", async ({ page }) => {
  // a person who is not staff can't sign in to the console at all; the route is refused to anyone signed out
  const answer = await page.request.get(CONSOLE + '/api/admin/skill-quality');
  expect([401, 403]).toContain(answer.status());
});
