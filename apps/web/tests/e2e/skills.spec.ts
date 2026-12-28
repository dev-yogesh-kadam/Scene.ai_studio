// A skill a user uploads (backend/scene/user_skills.py): upload, the preview, Save, pick it in the agent box, the plan
// card's note, and delete. The agent's reply is answered here, on the network, so no language model is asked.
// SKILL_SHOTS=<folder>: screenshots of each step are kept there.

import { expect, test, type Page } from '@playwright/test';
import { project } from './seed';
import { signIn } from './signin';

const SKILL = `---
name: e2e-reel
description: A test reel in two shots.
---
# E2E reel
1. Plan two shots of a red kite.
`;

const shots = process.env.SKILL_SHOTS || '';
const shot = async (page: Page, name: string) => {
  if (shots) await page.screenshot({ path: `${shots}/${name}.png` });
};

async function clearMine(page: Page) {
  const listed = (await (await page.request.get('/api/skills')).json()) as {
    skills: { mine?: boolean; row?: number }[];
  };
  for (const skill of listed.skills.filter((s) => s.mine)) await page.request.delete(`/api/skills/mine/${skill.row}`);
}

test.beforeEach(async ({ page }) => {
  await signIn(page);
  await clearMine(page);
  await page.addInitScript(() => localStorage.setItem('scene.panel.last-tab', 'agent'));
});

test('a skill is uploaded, previewed, saved, picked in the agent box and deleted', async ({ page }) => {
  await page.goto('/skills');
  await expect(page.getByRole('heading', { name: 'My skills' })).toBeVisible();
  await expect(page.getByText('Upload a skill to teach the agent your way of working.')).toBeVisible();
  await page
    .locator('input[type="file"][accept=".md,.markdown,.txt,.skill,.zip"]')
    .setInputFiles({ name: 'reel.md', mimeType: 'text/markdown', buffer: Buffer.from(SKILL) });
  const dialog = page.getByRole('dialog', { name: 'Upload a skill' });
  await expect(dialog.getByLabel('Name')).toHaveValue('E2E reel');
  await expect(dialog.getByLabel('Command')).toHaveValue('e2e-reel');
  await expect(dialog.getByText('Plan two shots of a red kite.')).toBeVisible();
  await shot(page, 'upload-preview');
  // nothing is kept before Save
  expect(
    ((await (await page.request.get('/api/skills')).json()) as { skills: { mine?: boolean }[] }).skills.some(
      (s) => s.mine,
    ),
  ).toBe(false);
  await dialog.getByLabel('Name').fill('Kite reel');
  await dialog.getByRole('button', { name: 'Save' }).click();
  await expect(dialog).toBeHidden();
  await expect(page.getByText('Kite reel')).toBeVisible();
  await expect(page.getByText('Only you', { exact: true })).toBeVisible();
  await expect(page.getByText('/my-e2e-reel')).toBeVisible();
  await shot(page, 'my-skills');

  // the picker: my skills in their own group, marked Mine
  const place = await project(page, 'Skills e2e ' + Date.now());
  await page.goto(`/canvas/${place.ref}`);
  const box = page.getByRole('textbox', { name: 'Message' });
  await expect(box).toBeVisible({ timeout: 15_000 });
  await page.getByRole('button', { name: 'Skills' }).click();
  const menu = page.getByRole('listbox');
  await expect(menu.getByText('My skills', { exact: true })).toBeVisible();
  const mine = menu.getByRole('option', { name: /Kite reel/ });
  await expect(mine).toContainText('Mine');
  await shot(page, 'picker');
  await mine.dispatchEvent('mousedown');
  await expect(box).toContainText('/my-e2e-reel');

  // a plan made with it waits for Approve, and says why
  await page.route('**/api/agent/plan', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/x-ndjson',
      body:
        JSON.stringify({
          type: 'plan',
          reply: 'Two kite shots.',
          activity: [],
          chips: {},
          seconds: 1,
          total: 40,
          unapproved_skill: true,
          steps: [
            {
              name: 'Kite',
              kind: 'image',
              credits: 40,
              prompt: 'A red kite over green hills',
              workflow_title: 'FLUX.2',
              settings: { workflow: 'image/flux', values: {} },
              current: { orientation: 'landscape', resolution: 720 },
              menu: { workflows: [], shapes: true, resolutions: [720, 1080], durations: [] },
              uses: [],
            },
          ],
        }) + '\n',
    }),
  );
  await box.click();
  await page.keyboard.type(' make it');
  await page.keyboard.press('Enter');
  await expect(page.getByText("This uses a skill that isn't approved yet.")).toBeVisible();
  await shot(page, 'approve-note');

  // delete, with a confirm
  await page.goto('/skills');
  await page.getByText('Kite reel').click();
  await page.getByRole('button', { name: 'Delete' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Delete' }).click();
  await expect(page.getByText('Upload a skill to teach the agent your way of working.')).toBeVisible();
});
