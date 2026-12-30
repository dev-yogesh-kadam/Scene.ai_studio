// Organization skills (Task 37D, backend/scene/org_skills.py): a Creator shares one of their skills with the
// organization from the Skills page; a Manager sees it waiting and approves it; another Creator sees /org-… on their
// Skills page and in the agent box's skill list; a Viewer sees it and can't share; someone in another organization
// sees nothing. Made-up people only; no models.

import { expect, test, type Browser, type Page } from '@playwright/test';

const ADDRESS = { 'cf-connecting-ip': `198.51.100.${1 + Math.floor(Math.random() * 250)}` };
test.use({ extraHTTPHeaders: ADDRESS });
test.describe.configure({ mode: 'serial' });

const SKILL = `---
name: lantern-reel
description: Our three-shot lantern reel.
---
# Lantern reel
1. Plan three shots of a paper lantern rising.
`;

type Person = { email: string; name: string; password: string; page: Page };

async function person(browser: Browser, name: string): Promise<Person> {
  const page = await (await browser.newContext({ extraHTTPHeaders: ADDRESS })).newPage();
  await page.setViewportSize({ width: 1440, height: 900 });
  const account = {
    email: `${name.toLowerCase().replace(/\W+/g, '-')}-${Date.now()}-${Math.random().toString(36).slice(2, 6)}@local.test`,
    name,
    password: 'Org-skill-2026-pass',
  };
  const made = await page.request.post('/api/auth/register', { data: account });
  expect(made.ok(), await made.text()).toBe(true);
  return { ...account, page };
}

const ids = async (page: Page) =>
  ((await (await page.request.get('/api/skills')).json()) as { skills: { id: string }[] }).skills.map((s) => s.id);

test('a Creator shares a skill, a Manager approves it, members see it and nobody outside does', async ({ browser }) => {
  const owner = await person(browser, 'Rhea Owner');
  const manager = await person(browser, 'Milo Manager');
  const creator = await person(browser, 'Cora Creator');
  const other = await person(browser, 'Cleo Creator');
  const viewer = await person(browser, 'Vik Viewer');
  const outsider = await person(browser, 'Otto Outside');
  const made = await owner.page.request.post('/api/orgs', { data: { name: 'Lantern Pictures' } });
  const org = (await made.json()) as { ref: string; name: string };
  await outsider.page.request.post('/api/orgs', { data: { name: 'Elsewhere Films' } });
  const added = await owner.page.request.post(`/api/orgs/${org.ref}/people`, {
    data: {
      people: [
        { email: manager.email, role: 'manager' },
        { email: creator.email, role: 'member' },
        { email: other.email, role: 'member' },
        { email: viewer.email, role: 'viewer' },
      ],
    },
  });
  expect(added.ok(), await added.text()).toBe(true);

  // the Creator uploads a skill and shares it from the Skills page
  const page = creator.page;
  const upload = await page.request.post('/api/skills/mine', {
    multipart: { file: { name: 'reel.md', mimeType: 'text/markdown', buffer: Buffer.from(SKILL) } },
  });
  expect(upload.ok(), await upload.text()).toBe(true);
  await page.goto('/skills');
  const card = page.locator(`[data-testid="org-skills"][data-org="${org.ref}"]`);
  await expect(card).toContainText('No skills shared here yet.');
  await card.getByRole('button', { name: 'Share a skill with Lantern Pictures' }).click();
  await card.getByLabel('My skill to share with Lantern Pictures').selectOption({ label: 'Lantern reel' });
  await card.getByRole('button', { name: 'Share with Lantern Pictures' }).click();
  await expect(card).toContainText('Sent to the Owner and Managers of Lantern Pictures');
  await expect(page.getByTestId('my-shares')).toContainText('Waiting for approval');
  expect(await ids(other.page)).not.toContain('org-lantern-reel');

  // the Manager approves it
  await manager.page.goto('/skills');
  const waiting = manager.page.getByTestId('org-waiting');
  await expect(waiting).toContainText('Lantern reel');
  await waiting.locator('summary').click();
  await expect(waiting).toContainText('Plan three shots of a paper lantern rising.');
  await waiting.getByRole('button', { name: 'Approve' }).click();
  await expect(manager.page.getByTestId('org-waiting')).toHaveCount(0);
  await expect(manager.page.locator(`[data-testid="org-skills"][data-org="${org.ref}"]`)).toContainText(
    '/org-lantern-reel',
  );

  // another Creator sees it on the Skills page and in the skill list the agent box offers
  await other.page.goto('/skills');
  await expect(other.page.locator(`[data-testid="org-skills"][data-org="${org.ref}"]`)).toContainText(
    'by Cora Creator',
  );
  expect(await ids(other.page)).toContain('org-lantern-reel');

  // the Viewer sees it but can't share; the server refuses even when asked straight
  await viewer.page.goto('/skills');
  const viewerCard = viewer.page.locator(`[data-testid="org-skills"][data-org="${org.ref}"]`);
  await expect(viewerCard).toContainText('/org-lantern-reel');
  await expect(viewerCard.getByRole('button', { name: /^Share/ })).toHaveCount(0);
  const mine = await viewer.page.request.post('/api/skills/mine', {
    multipart: { file: { name: 'v.md', mimeType: 'text/markdown', buffer: Buffer.from('# V\n1. Go.') } },
  });
  const row = ((await mine.json()) as { skill: { row: number } }).skill.row;
  expect((await viewer.page.request.post(`/api/skills/mine/${row}/share`, { data: { org: org.ref } })).status()).toBe(
    403,
  );

  // someone in another organization: nothing, and North's approvals are not theirs to make
  expect(await ids(outsider.page)).not.toContain('org-lantern-reel');
  const shares = (await (await page.request.get('/api/skills/org')).json()) as { shares: { id: number }[] };
  expect(
    (
      await outsider.page.request.post(`/api/orgs/${org.ref}/skills/${shares.shares[0].id}/approve`, {
        data: { revision: 1 },
      })
    ).status(),
  ).toBe(404);

  // the Creator takes it back: gone for everyone
  await page.reload();
  await page.getByTestId('my-shares').getByRole('button', { name: 'Take back' }).click();
  await expect(page.getByTestId('my-shares')).toHaveCount(0);
  expect(await ids(other.page)).not.toContain('org-lantern-reel');
});
