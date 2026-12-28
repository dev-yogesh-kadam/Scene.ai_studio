// An uploaded skill asked to be published (backend/scene/user_skills.py): a user uploads it and asks, an admin reviews
// it in the console and publishes it, and another person finds it in the agent's skill picker. A declined one shows
// the admin's note to its owner. SKILL_SHOTS=<folder>: screenshots are kept there.

import { expect, test, type Page } from '@playwright/test';
import { CONSOLE } from '../../playwright.config';
import { ACCOUNTS } from './accounts';
import { project } from './seed';
import { signIn } from './signin';

const shots = process.env.SKILL_SHOTS || '';
const shot = async (page: Page, name: string) => {
  if (shots) await page.screenshot({ path: `${shots}/${name}.png`, fullPage: false });
};
const skill = (name: string, step: string) =>
  `---\nname: ${name}\ndescription: A ${name} for tests.\n---\n# ${name}\n1. ${step}\n2. Read https://example.com/brief first.\n`;

async function clearMine(page: Page) {
  const listed = (await (await page.request.get('/api/skills')).json()) as {
    skills: { mine?: boolean; row?: number }[];
  };
  for (const s of listed.skills.filter((x) => x.mine)) await page.request.delete(`/api/skills/mine/${s.row}`);
}

async function uploadAndAsk(page: Page, name: string, step: string) {
  await page.goto('/skills');
  await page
    .locator('input[type="file"][accept=".md,.markdown,.txt,.skill,.zip"]')
    .setInputFiles({ name: name + '.md', mimeType: 'text/markdown', buffer: Buffer.from(skill(name, step)) });
  const dialog = page.getByRole('dialog', { name: 'Upload a skill' });
  await dialog.getByRole('button', { name: 'Save' }).click();
  await expect(dialog).toBeHidden();
  await page.getByText('/my-' + name).click();
  await page.getByRole('button', { name: 'Ask to publish' }).click();
  await expect(page.getByText('If approved, everyone in Studio can use this skill. Others see its name and description, not its text.')).toBeVisible();
  await page.getByRole('dialog').getByRole('button', { name: 'Ask to publish' }).click();
  await expect(page.getByText('Waiting for approval', { exact: true })).toBeVisible();
}

async function consoleSkills(page: Page) {
  await page.context().clearCookies();
  await page.goto(`${CONSOLE}/skills`);
  await page.getByPlaceholder('you@company.com').fill(ACCOUNTS.admin.email);
  await page.getByPlaceholder('Your password').fill(ACCOUNTS.admin.password);
  await page.getByRole('region', { name: 'Sign-in form' }).getByRole('button', { name: 'Sign in' }).click();
  await expect(page.getByRole('heading', { name: /Waiting for approval/ })).toBeVisible({ timeout: 15_000 });
}

test('a user asks, an admin publishes in the console, and another person finds it in the picker', async ({ page }) => {
  const stamp = Date.now().toString(36);
  const name = 'kite-' + stamp;
  await signIn(page, 'user');
  await clearMine(page);
  await uploadAndAsk(page, name, 'Plan two shots of a red kite.');
  await shot(page, 'asked');

  await consoleSkills(page);
  const row = page.getByRole('row', { name: new RegExp(name) });
  await row.getByRole('button', { name: 'Review' }).click();
  const review = page.getByRole('dialog', { name: new RegExp('Uploaded skill') });
  await expect(review.getByText('Look at these')).toBeVisible();
  await expect(review.locator('code', { hasText: 'https://example.com/brief' })).toBeVisible();
  await expect(review.getByText(ACCOUNTS.user.email, { exact: false })).toBeVisible();
  await shot(page, 'console-review');
  await review.getByRole('button', { name: 'Publish' }).click();
  await expect(review).toBeHidden();
  await expect(page.getByRole('heading', { name: 'Waiting for approval (0)' })).toBeVisible();

  // another person (the admin, in the studio) finds it among the studio's skills in the picker
  await page.context().clearCookies();
  await signIn(page, 'admin');
  const place = await project(page, 'Published skill ' + stamp);
  await page.addInitScript(() => localStorage.setItem('scene.panel.last-tab', 'agent'));
  await page.goto(`/canvas/${place.ref}`);
  const box = page.getByRole('textbox', { name: 'Message' });
  await expect(box).toBeVisible({ timeout: 15_000 });
  await page.getByRole('button', { name: 'Skills' }).click();
  await page.getByPlaceholder('Search all skills…').fill(name);
  const option = page.getByRole('listbox').getByRole('option', { name: new RegExp(name) });
  await expect(option).toBeVisible();
  await expect(option).not.toContainText('Mine');
  await option.dispatchEvent('mousedown');
  await expect(box).toContainText('/' + name);

  // its owner sees it published
  await page.context().clearCookies();
  await signIn(page, 'user');
  await page.goto('/skills');
  await expect(page.getByText('Published', { exact: true })).toBeVisible();
  await clearMine(page);
});

test('a declined request shows the admin note to its owner', async ({ page }) => {
  const name = 'decl-' + Date.now().toString(36);
  await signIn(page, 'user');
  await clearMine(page);
  await uploadAndAsk(page, name, 'Do it.');
  await consoleSkills(page);
  await page
    .getByRole('row', { name: new RegExp(name) })
    .getByRole('button', { name: 'Review' })
    .click();
  const review = page.getByRole('dialog', { name: new RegExp('Uploaded skill') });
  await review.getByLabel('Note to the user (when you decline)').fill('Say which music model to use.');
  await review.getByRole('button', { name: 'Decline' }).click();
  await expect(review).toBeHidden();
  await page.context().clearCookies();
  await signIn(page, 'user');
  await page.goto('/skills');
  await expect(page.getByText('Not approved', { exact: true })).toBeVisible();
  await page.getByText('/my-' + name).click();
  await expect(page.getByText('Not approved: Say which music model to use.')).toBeVisible();
  await shot(page, 'declined');
  await clearMine(page);
});
