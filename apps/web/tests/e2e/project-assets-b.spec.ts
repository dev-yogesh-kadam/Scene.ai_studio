// A project's Assets, Release B (Task 30): the Assets agent beside the groups, a newer version offered in the modules
// that use a copy ("Newer version in project assets", Update, Keep this one), and the asset page saying which version
// each module has. The test studio has no model provider: the agent's answers are given here, on the network (as in
// agent.spec.ts), and the character it makes lands as an upload into Assets, as a finished render's result does
// (backend tests/test_project_assets_b.py records a real result there). Nothing paid runs.

import { expect, test, type Page } from '@playwright/test';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { project } from './seed';
import { signIn } from './signin';
import { watch } from './watch';

const PNG = readFileSync(join(dirname(fileURLToPath(import.meta.url)), 'fixtures', 'shape-4x3.png'));
const rail = (page: Page) => page.getByRole('toolbar', { name: 'Panel' });

/** The agent's next answer, as lines of JSON (the reply and the links the studio checked). An answer given here has
 *  no turn on the server: its turn's routes are answered here too (as in agent-drafts.spec.ts). */
async function answerWith(page: Page, plan: Record<string, unknown>) {
  await page.unroute('**/api/agent/plan');
  await page.route(/\/api\/agent\/turns\/[^/?]+\/kept$/, (route) => route.fulfill({ json: { first: true } }));
  await page.route(/\/api\/agent\/turns\/[^/?]+$/, (route) => route.fulfill({ json: { turn: null } }));
  await page.route('**/api/agent/plan', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/x-ndjson',
      body:
        JSON.stringify({ type: 'status', text: 'Thinking' }) +
        '\n' +
        JSON.stringify({ type: 'plan', steps: [], total: 0, activity: [], chips: {}, seconds: 2, ...plan }) +
        '\n',
    }),
  );
}

async function memoryOf(page: Page, path: string) {
  await page.goto(path);
  const panel = page.getByRole('complementary', { name: 'Make something' });
  await expect(panel).toBeVisible({ timeout: 15_000 });
  if ((await rail(page).locator('button[aria-pressed="true"]').getAttribute('aria-label')) !== 'NeuralCore')
    await rail(page).getByRole('button', { name: 'NeuralCore' }).click();
  return panel;
}

async function takeInto(page: Page, path: string, moduleName: string) {
  const panel = await memoryOf(page, path);
  await panel.getByRole('button', { name: 'Add', exact: true }).click();
  await page.getByRole('menuitem', { name: /From project assets/ }).click();
  const dialog = page.getByRole('dialog', { name: 'From project assets' });
  await expect(dialog.getByText(`Pick what ${moduleName} should use`)).toBeVisible();
  await dialog.getByRole('button', { name: /Asha/ }).click();
  await dialog.getByRole('button', { name: 'Add 1 asset' }).click();
  await expect(dialog).toBeHidden();
  await expect(panel.getByText(/Project asset · v\d/)).toBeVisible();
}

test('a character made in Assets with the agent, used in Modules 1 and 2, changed, and updated in one', async ({
  page,
}) => {
  const problems = watch(page);
  await signIn(page);
  const film = await project(page, `Assets agent ${Date.now()}`);
  const made = await page.request.post('/api/projects', { data: { name: 'Module 2', parent_id: film.id } });
  expect(made.ok(), await made.text()).toBe(true);
  const two = (await made.json()) as { id: number; ref: string };

  // Assets opens with its agent beside the groups: it makes assets only
  await page.goto(`/project/${film.ref}/assets`);
  const agent = page.getByRole('complementary', { name: 'Assets agent' });
  await expect(agent.getByText('Makes assets only.')).toBeVisible({ timeout: 15_000 });
  const place = (
    (await (await page.request.get(`/api/projects/${film.id}/assets`)).json()) as { place: { id: number } }
  ).place;

  // the agent is asked for a character; what it makes lands in Assets, in Characters
  await answerWith(page, { reply: 'Made Asha, the lead: a mustard raincoat, short black hair.' });
  await agent.getByRole('textbox', { name: 'Message' }).fill('Make Asha, the lead: mustard raincoat, short black hair');
  await agent.getByRole('textbox', { name: 'Message' }).press('Enter');
  await expect(agent.getByText('Made Asha, the lead')).toBeVisible();
  const landed = await page.request.post('/api/kit', {
    multipart: {
      file: { name: 'Asha.png', mimeType: 'image/png', buffer: PNG },
      name: 'Asha',
      type: 'character',
      project_id: String(place.id),
    },
  });
  expect(landed.ok(), await landed.text()).toBe(true);
  const asha = (await landed.json()) as { id: number };
  await page.request.put(`/api/kit/${asha.id}`, { data: { about: 'Lead. Rust raincoat, short hair.' } });
  await page.reload();
  await expect(page.getByRole('region', { name: 'Characters' }).getByRole('button', { name: /Asha/ })).toBeVisible();

  // a video asked of it: it says videos are made in a module, and offers the links
  const film1 = `/canvas/${film.ref}`;
  await answerWith(page, {
    reply: `Videos are made in a module. Asha is ready for it.\n\n[[module:${film.id}]] [[module:new]]`,
    chips: {
      [`module:${film.id}`]: { name: 'Open Module 1', kind: 'module', link: film1 },
      'module:new': {
        name: 'New module',
        kind: 'module-new',
        link: `/project/${film.ref}`,
        project: film.id,
        count: 2,
      },
    },
  });
  await agent.getByRole('textbox', { name: 'Message' }).fill('Now make a 15 s teaser of Asha on the rooftop');
  await agent.getByRole('textbox', { name: 'Message' }).press('Enter');
  await expect(agent.getByRole('link', { name: 'Open Module 1' })).toHaveAttribute('href', film1);
  await expect(agent.getByRole('button', { name: 'New module' })).toBeVisible();
  await page.unroute('**/api/agent/plan');

  // used in Modules 1 and 2
  await takeInto(page, film1, 'Module 1');
  await takeInto(page, `/canvas/${film.ref}/module/${two.ref}`, 'Module 2');

  // changed in Assets: a newer version, which no module takes by itself
  await page.goto(`/project/${film.ref}/assets`);
  await page.getByRole('button', { name: /^Asha/ }).click();
  const card = page.getByRole('dialog', { name: 'Asha' });
  await card.getByLabel('Note').fill('Lead. Mustard raincoat, short black hair.');
  await card.getByRole('button', { name: 'Save' }).click();
  await expect(card).toBeHidden();

  // Module 2 is offered the newer version, and updates
  const panel = await memoryOf(page, `/canvas/${film.ref}/module/${two.ref}`);
  const notice = panel.getByRole('status', { name: 'Newer version of Asha in project assets' });
  await expect(notice.getByText('Newer version in project assets')).toBeVisible();
  await expect(notice.getByText('Asha has v3 there. This module still uses v2.')).toBeVisible();
  await notice.getByRole('button', { name: 'Update' }).click();
  await expect(notice).toBeHidden();
  await expect(panel.getByText('Project asset · v3')).toBeVisible();
  await expect(panel.getByText('Lead. Mustard raincoat, short black hair.')).toBeVisible();

  // Module 1 still has its own, and is still offered it
  const one = await memoryOf(page, film1);
  await expect(one.getByText('Lead. Rust raincoat, short hair.')).toBeVisible();
  await expect(one.getByRole('status', { name: 'Newer version of Asha in project assets' })).toBeVisible();

  // the asset says which version each module has
  await page.goto(`/project/${film.ref}/assets`);
  await page.getByRole('button', { name: /^Asha/ }).click();
  const opened = page.getByRole('dialog', { name: 'Asha' });
  await expect(opened.getByRole('link', { name: /Module 1 · has v2, Update offered/ })).toBeVisible();
  await expect(opened.getByRole('link', { name: /Module 2 · has v3/ })).toBeVisible();
  expect(problems).toEqual([]);
});
