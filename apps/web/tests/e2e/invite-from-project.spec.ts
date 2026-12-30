// Adding someone who isn't in the organization from a project (Task 33, part 4). In the project's share window: someone
// in the organization is added at once; someone outside is not added silently ("{email} is not in {organization}...")
// and gets one button: Add to organization for the Owner and a Manager (into the organization and the project in one
// click), Make invite link for an email with no account, Ask to invite for a Creator (the Owner is told live and Add
// people opens filled in). Someone added from outside before is marked, with the same button. A refused role sent
// straight to the server changes nothing. Made-up people only; no models.

import { expect, test, type Browser, type Page } from '@playwright/test';
import { addGuest } from './db';

const ADDRESS = { 'cf-connecting-ip': `198.51.100.${1 + Math.floor(Math.random() * 250)}` };
test.use({ extraHTTPHeaders: ADDRESS });
test.describe.configure({ mode: 'serial' });

type Person = { email: string; name: string; password: string; page: Page };
type Place = { id: number; ref: string; name: string };

async function person(browser: Browser, name: string): Promise<Person> {
  const page = await (await browser.newContext({ extraHTTPHeaders: ADDRESS })).newPage();
  await page.setViewportSize({ width: 1440, height: 900 });
  const account = {
    email: `${name.toLowerCase().replace(/\W+/g, '-')}-${Date.now()}-${Math.random().toString(36).slice(2, 6)}@local.test`,
    name,
    password: 'Invite-person-2026-pass',
  };
  const made = await page.request.post('/api/auth/register', { data: account });
  expect(made.ok(), await made.text()).toBe(true);
  return { ...account, page };
}

let owner: Person;
let manager: Person;
let creator: Person;
let viewer: Person;
let org: { ref: string; name: string };
let film: Place; // the Owner's
let creators: Place; // made by the Creator

async function projectOf(who: Person, name: string): Promise<Place> {
  const made = await who.page.request.post('/api/projects', { data: { name, org: org.ref } });
  expect(made.ok(), await made.text()).toBe(true);
  return { ...((await made.json()) as { id: number; ref: string }), name };
}

/** The project's share window, opened from its page. */
async function shareWindow(page: Page, place: Place) {
  await page.goto(`/project/${place.ref}`);
  await page.getByTitle('Add people to this project').click();
  const dialog = page.getByRole('dialog', { name: 'People in ' + place.name });
  await expect(dialog).toBeVisible();
  return dialog;
}

async function typeEmails(page: Page, dialog: ReturnType<Page['getByRole']>, ...emails: string[]) {
  const box = dialog.getByLabel('Email addresses');
  await box.fill(emails.join(' '));
  await box.press('Enter');
}

test.beforeAll(async ({ browser }) => {
  owner = await person(browser, 'Ola Owner');
  manager = await person(browser, 'Mae Manager');
  creator = await person(browser, 'Cal Creator');
  viewer = await person(browser, 'Val Viewer');
  const made = await owner.page.request.post('/api/orgs', { data: { name: `Harbor Films ${Date.now()}` } });
  expect(made.ok()).toBe(true);
  org = (await made.json()) as { ref: string; name: string };
  const added = await owner.page.request.post(`/api/orgs/${org.ref}/people`, {
    data: {
      people: [
        { email: manager.email, role: 'manager' },
        { email: creator.email, role: 'member' },
        { email: viewer.email, role: 'viewer' },
      ],
    },
  });
  expect(added.ok(), await added.text()).toBe(true);
  film = await projectOf(owner, 'Harbor night');
  creators = await projectOf(creator, 'Cal reel');
});

test('the Owner: a member is added at once, an outsider is told about and added to the organization in one click', async ({
  browser,
}) => {
  const outsider = await person(browser, 'Otto Outside');
  const nobody = `nobody-${Date.now()}@local.test`;
  const page = owner.page;
  const dialog = await shareWindow(page, film);
  await typeEmails(page, dialog, creator.email, outsider.email, nobody);
  await dialog.getByRole('button', { name: 'Add 3 people' }).click();
  const outside = dialog.getByTestId('not-in-org');
  await expect(outside).toContainText(
    `${outsider.email} is not in ${org.name}. Add them to the organization first, then they can open this project.`,
  );
  await expect(outside).toContainText(`${nobody} is not in ${org.name}.`);
  // the member was added at once, the outsider is not in the list
  const people = dialog.locator('[class*="share-people"]');
  await expect(people).toContainText('Cal Creator');
  await expect(people).not.toContainText('Otto Outside');
  // Add to organization: in the organization and in this project
  const row = outside.locator('div', { hasText: `${outsider.email} is not in` }).first();
  await row.getByLabel(`Role in ${org.name} for ${outsider.email}`).selectOption('member');
  await row.getByRole('button', { name: 'Add to organization' }).click();
  await expect(row).toContainText(`Added to ${org.name} as Creator, and to this project.`);
  await expect(people).toContainText('Otto Outside');
  const them = (await (await outsider.page.request.get('/api/projects')).json()) as { projects: { id: number }[] };
  expect(them.projects.map((p) => p.id)).toContain(film.id);
  // no account: Make invite link, carrying this project
  const second = outside.locator('div', { hasText: `${nobody} is not in` }).first();
  await second.getByRole('button', { name: 'Make invite link' }).click();
  await expect(second).toContainText('Invite made: send this link.');
  await expect(second.getByRole('button', { name: 'Copy link' })).toBeVisible();
  await page.keyboard.press('Escape');
});

test('the Manager: Add to organization offers Creator and Viewer only', async ({ browser }) => {
  const outsider = await person(browser, 'Ivy Outside');
  // the Manager adds people where they are added
  await owner.page.request.post(`/api/projects/${film.id}/members`, {
    data: { people: [{ email: manager.email, role: 'viewer' }] },
  });
  const page = manager.page;
  const dialog = await shareWindow(page, film);
  await typeEmails(page, dialog, outsider.email);
  await dialog.getByRole('button', { name: 'Add', exact: true }).click();
  const outside = dialog.getByTestId('not-in-org');
  await expect(outside).toContainText(`${outsider.email} is not in ${org.name}.`);
  const select = outside.getByLabel(`Role in ${org.name} for ${outsider.email}`);
  await expect(select.locator('option')).toHaveText(['Creator', 'Viewer']);
  await outside.getByRole('button', { name: 'Add to organization' }).click();
  await expect(outside).toContainText('and to this project.');
  // a Manager given a Manager's role is refused, sent straight to the server
  const refused = await page.request.post(`/api/orgs/${org.ref}/people`, {
    data: { people: [{ email: `boss-${Date.now()}@local.test`, role: 'manager' }], project_id: film.id },
  });
  const result = ((await refused.json()) as { results: { result: string }[] }).results[0];
  expect(result.result).toBe('problem');
});

test('the Creator asks to invite; the Owner is told, opens Add people filled in, and the person is in the project', async ({
  browser,
}) => {
  const outsider = await person(browser, 'Ari Asked');
  await owner.page.goto('/home'); // a page open to be told on
  const page = creator.page;
  const dialog = await shareWindow(page, creators);
  await typeEmails(page, dialog, outsider.email);
  await dialog.getByRole('button', { name: 'Add', exact: true }).click();
  const outside = dialog.getByTestId('not-in-org');
  await expect(outside).toContainText(`${outsider.email} is not in ${org.name}.`);
  await expect(outside.getByRole('button', { name: 'Add to organization' })).toHaveCount(0);
  await outside.getByRole('button', { name: 'Ask to invite' }).click();
  await expect(outside).toContainText(`Asked: the Owner and Managers of ${org.name} see your request.`);
  // a Creator can't add to the organization, sent straight to the server
  const refused = await page.request.post(`/api/orgs/${org.ref}/people`, {
    data: { people: [{ email: outsider.email, role: 'member' }], project_id: creators.id, project_role: 'creator' },
  });
  expect(refused.status()).toBe(403);
  // the Owner is told at once, quietly: a notice in the corner, no window over the page
  const told = owner.page.getByTestId('invite-ask-notice');
  await expect(told).toBeVisible({ timeout: 15_000 });
  await expect(owner.page.getByRole('dialog')).toHaveCount(0);
  await expect(told).toContainText(`Cal Creator asks you to invite ${outsider.email}`);
  await told.getByRole('button', { name: 'Open Add people' }).click();
  const add = owner.page.getByRole('dialog', { name: 'Add people to ' + org.name });
  await expect(add).toBeVisible();
  await expect(add.getByLabel('Role of ' + outsider.email)).toHaveValue('member');
  await expect(add.locator('select').nth(1)).toHaveValue(String(creators.id));
  await add.getByRole('button', { name: 'Add', exact: true }).click();
  await expect(add.getByTestId('add-results')).toContainText('Added as Creator');
  const them = (await (await outsider.page.request.get('/api/projects')).json()) as { projects: { id: number }[] };
  expect(them.projects.map((p) => p.id)).toContain(creators.id);
  // the request is answered: it no longer waits on the organization's page
  const asks = (await (await owner.page.request.get(`/api/orgs/${org.ref}/invite-asks`)).json()) as {
    asks: unknown[];
  };
  expect(asks.asks).toEqual([]);
});

test('someone added from outside before is marked, with the same button', async ({ browser }) => {
  const old = await person(browser, 'Gil Guest');
  addGuest(film.id, old.email, 'creator');
  const dialog = await shareWindow(owner.page, film);
  const row = dialog.locator('[class*="share-row"]', { hasText: 'Gil Guest' });
  await expect(row.getByTestId('guest-mark')).toHaveText(
    `Not in ${org.name}: they can't see this project in their Studio`,
  );
  await row.getByRole('button', { name: 'Add to organization' }).click();
  await expect(dialog.getByTestId('guest-mark')).toHaveCount(0); // in the organization now: no longer marked
  // as a Creator in the organization now, the stored Creator role works
  const members = (await (await owner.page.request.get(`/api/projects/${film.id}/members`)).json()) as {
    members: { email: string; role: string; guest?: boolean }[];
  };
  const gil = members.members.find((m) => m.email === old.email);
  expect(gil?.role).toBe('creator');
  expect(gil?.guest).toBeUndefined();
});

test('a Viewer and someone outside are refused, sent straight to the server', async ({ browser }) => {
  const outsider = await person(browser, 'Nia Nobody');
  for (const who of [viewer, outsider]) {
    const asked = await who.page.request.post(`/api/projects/${creators.id}/invite-asks`, {
      data: { email: `x-${Date.now()}@local.test`, role: 'viewer' },
    });
    expect([403, 404]).toContain(asked.status());
    const added = await who.page.request.post(`/api/orgs/${org.ref}/people`, {
      data: { people: [{ email: `y-${Date.now()}@local.test`, role: 'viewer' }] },
    });
    expect([403, 404]).toContain(added.status());
  }
  // the old way (a role in the organization sent with a project's Add) adds no one to it
  const old = await owner.page.request.post(`/api/projects/${film.id}/members`, {
    data: { people: [{ email: outsider.email, role: 'viewer', org_role: 'member' }] },
  });
  const body = (await old.json()) as { added: unknown[]; problems: { not_in_org?: boolean }[] };
  expect(body.added).toEqual([]);
  expect(body.problems[0].not_in_org).toBe(true);
});
