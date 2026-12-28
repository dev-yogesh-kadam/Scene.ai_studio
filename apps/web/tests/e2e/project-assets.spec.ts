// A project's Assets (Task 30 Release A): a place of its own, apart from the modules. Its section on the project page
// opens it (never Module 1's canvas); a character added there is taken into Modules 1 and 2 from their NeuralCore's
// "From project assets", as a copy, and the same asset taken twice makes no second copy. No paid model runs: an upload
// and copies only (copies cost nothing).

import { expect, test, type Page } from '@playwright/test';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { project } from './seed';
import { signIn } from './signin';
import { watch } from './watch';

// a real picture (a made-up 4:3 one), so its poster is made as for any upload
const PNG = readFileSync(join(dirname(fileURLToPath(import.meta.url)), 'fixtures', 'shape-4x3.png'));

const rail = (page: Page) => page.getByRole('toolbar', { name: 'Panel' });

async function takeInto(page: Page, path: string, moduleName: string) {
  await page.goto(path);
  const panel = page.getByRole('complementary', { name: 'Make something' });
  await expect(panel).toBeVisible({ timeout: 15_000 });
  if ((await rail(page).locator('button[aria-pressed="true"]').getAttribute('aria-label')) !== 'NeuralCore')
    await rail(page).getByRole('button', { name: 'NeuralCore' }).click();
  await panel.getByRole('button', { name: 'Add', exact: true }).click();
  await page.getByRole('menuitem', { name: /From project assets/ }).click();
  const dialog = page.getByRole('dialog', { name: 'From project assets' });
  await expect(dialog.getByText(`Pick what ${moduleName} should use`)).toBeVisible();
  await dialog.getByRole('button', { name: /Asha/ }).click();
  await dialog.getByRole('button', { name: 'Add 1 asset' }).click();
  await expect(dialog).toBeHidden();
  await expect(panel.getByRole('textbox', { name: 'Name' }).first()).toHaveValue('Asha');
}

test('a character added in Assets is used in Modules 1 and 2, copied once each', async ({ page }) => {
  const problems = watch(page);
  await signIn(page);
  const film = await project(page, `Assets flow ${Date.now()}`);
  const made = await page.request.post('/api/projects', { data: { name: 'Module 2', parent_id: film.id } });
  expect(made.ok(), await made.text()).toBe(true);
  const two = (await made.json()) as { id: number; ref: string };

  // the project page: an Assets section of its own; it opens Assets, not Module 1's canvas
  await page.goto(`/project/${film.ref}`);
  const section = page.getByRole('region', { name: 'Assets' });
  await expect(section.getByText('Characters, places, props and sounds that every module can use.')).toBeVisible();
  await section.getByRole('link', { name: 'Open Assets' }).first().click();
  await expect(page).toHaveURL(new RegExp(`/project/${film.ref}/assets$`));
  await expect(page.getByRole('heading', { name: 'No assets yet' })).toBeVisible();
  await expect(page.getByRole('complementary', { name: 'Make something' })).toHaveCount(0); // no canvas, no panel

  // add a character: upload, then its type
  const chooser = page.waitForEvent('filechooser');
  await page.getByRole('button', { name: 'Add assets' }).click();
  await page.getByRole('menuitem', { name: /Upload/ }).click();
  await (await chooser).setFiles({ name: 'Asha.png', mimeType: 'image/png', buffer: PNG });
  await page.getByRole('button', { name: /^Asha/ }).click();
  const card = page.getByRole('dialog', { name: 'Asha' });
  await card.getByLabel('Type').selectOption('character');
  await card.getByLabel('Note').fill('Lead. Mustard raincoat, short hair.');
  await card.getByRole('button', { name: 'Save' }).click();
  await expect(page.getByRole('region', { name: 'Characters' }).getByRole('button', { name: /Asha/ })).toBeVisible();

  // Module 1 shows nothing of it until it is taken there
  const empty = (await (await page.request.get(`/api/kit?project=${film.id}`)).json()) as { entries: unknown[] };
  expect(empty.entries).toHaveLength(0);

  await takeInto(page, `/canvas/${film.ref}`, 'Module 1');
  await takeInto(page, `/canvas/${film.ref}/module/${two.ref}`, 'Module 2');

  // taken again: already there, no second copy
  await page
    .getByRole('complementary', { name: 'Make something' })
    .getByRole('button', { name: 'Add', exact: true })
    .click();
  await page.getByRole('menuitem', { name: /From project assets/ }).click();
  const again = page.getByRole('dialog', { name: 'From project assets' });
  await expect(again.getByText('Already in this module')).toBeVisible();
  await again.getByRole('button', { name: 'Cancel' }).click();
  for (const id of [film.id, two.id]) {
    const kit = (await (await page.request.get(`/api/kit?project=${id}`)).json()) as {
      entries: { name: string; source: number | null }[];
    };
    expect(kit.entries.map((e) => e.name)).toEqual(['Asha']);
    expect(kit.entries[0].source).toBeTruthy();
  }

  // the project page counts it and says where it is used; the Modules list is unchanged
  await page.goto(`/project/${film.ref}`);
  await expect(section.getByText('1 character')).toBeVisible();
  await expect(section.getByText('Used in Module 1 and Module 2')).toBeVisible();
  await expect(page.getByRole('button', { name: /^Open (Module 1|Module 2)$/ })).toHaveCount(2);
  // an asset used in modules opens with where it is used (its dialog is drawn outside the page's router)
  await page.goto(`/project/${film.ref}/assets`);
  await page.getByRole('button', { name: /^Asha/ }).click();
  const opened = page.getByRole('dialog', { name: 'Asha' });
  await expect(opened.getByText('Used in Module 1 and Module 2')).toBeVisible();
  await expect(opened.getByRole('link', { name: /Module 2/ })).toHaveAttribute(
    'href',
    `/canvas/${film.ref}/module/${two.ref}`,
  );
  expect(problems).toEqual([]);
});
