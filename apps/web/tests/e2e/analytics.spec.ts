// A project's analytics (Task 29, Fix 13): a clear 16px between the chart's sentence and the chart (its top number
// too), for small and very large values; no words on the page lie on other words; the project's credit limit is one
// group beside its button, level with the period choice and Export CSV; a module row's limit on its numbers' line;
// "Choose all" and "Sort" level with their controls; Contributors counts the agent's use, with "Owner: ..." under it.
// The spend is written straight in the test studio's database (the agent's messages): no model is asked.

import { expect, test, type Browser, type Locator, type Page } from '@playwright/test';
import { ACCOUNTS } from './accounts';
import { addGuest, joinOrgOf, runSql } from './db';
import { project } from './seed';
import { signIn } from './signin';

type Place = { id: number; ref: string };
const places: { credits: number; place: Place }[] = [];

/** What the agent spent in a module of the project, an hour ago (1 credit is 10 units). */
function spent(userId: number, projectId: number, credits: number) {
  runSql(
    "INSERT INTO credit_events (user_id, amount, reason, note, created, project_id) VALUES (%s, %s, 'agent', '', to_timestamp(%s), %s)",
    [userId, -Math.round(credits * 10), Date.now() / 1000 - 3600, projectId],
  );
}

test.beforeAll(async ({ browser }) => {
  const page = await browser.newPage();
  await signIn(page);
  const me = (await (await page.request.get('/api/auth/me')).json()) as { id: number };
  for (const credits of [0.5, 100, 125_000]) {
    const top = await project(page, `Analytics ${credits} ${Date.now()}`);
    const parts = [top.id];
    for (let i = 1; i <= 3; i++) {
      const made = await page.request.post('/api/projects', { data: { name: `Part ${i}`, parent_id: top.id } });
      parts.push(((await made.json()) as { id: number }).id);
    }
    // all of it on the main canvas when it is small; spread over the modules otherwise
    if (credits < 1) spent(me.id, top.id, credits);
    else parts.forEach((part, i) => spent(me.id, part, (credits * [0.5, 0.25, 0.15, 0.1][i]) as number));
    places.push({ credits, place: top });
  }
  await page.close();
});

/** Every block of words on the page that lies on another (not inside it): their text's own boxes, as drawn. */
const overlaps = (page: Page) =>
  page.locator('main').evaluate((main) => {
    const boxes: { el: Element; r: DOMRect; text: string }[] = [];
    const walker = document.createTreeWalker(main, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      const text = (node.textContent || '').trim();
      const el = node.parentElement!;
      if (!text || el.closest('[class*="hidden"], [aria-hidden="true"], .sr-only')) continue;
      const style = getComputedStyle(el);
      if (style.visibility === 'hidden' || style.display === 'none') continue;
      const range = document.createRange();
      range.selectNodeContents(node);
      for (const r of range.getClientRects()) if (r.width > 1 && r.height > 1) boxes.push({ el, r, text });
    }
    const found: string[] = [];
    for (let i = 0; i < boxes.length; i++)
      for (let j = i + 1; j < boxes.length; j++) {
        const a = boxes[i];
        const b = boxes[j];
        if (a.el === b.el) continue;
        const w = Math.min(a.r.right, b.r.right) - Math.max(a.r.left, b.r.left);
        const h = Math.min(a.r.bottom, b.r.bottom) - Math.max(a.r.top, b.r.top);
        if (w > 1 && h > 1) found.push(`"${a.text.slice(0, 30)}" on "${b.text.slice(0, 30)}"`);
      }
    return found;
  });

const middle = async (target: Locator) => {
  const box = (await target.boundingBox())!;
  return box.y + box.height / 2;
};

async function open(page: Page, place: Place) {
  await page.goto(`/analytics/${place.ref}`);
  await expect(page.getByRole('heading', { name: 'Daily spend' })).toBeVisible({ timeout: 20_000 });
  await expect(page.getByTestId('module-row').first()).toBeVisible();
}

for (const theme of ['dark', 'light'] as const) {
  test(`${theme}: the chart below its sentence, and no words on other words, at every width and value`, async ({
    page,
  }) => {
    test.setTimeout(180_000);
    await signIn(page);
    await page.emulateMedia({ colorScheme: theme });
    for (const { credits, place } of places)
      for (const [width, height] of [
        [1920, 1080],
        [1280, 800],
        [860, 900],
        [390, 844],
      ] as const) {
        await page.setViewportSize({ width, height });
        await open(page, place);
        const sentence = page.getByText('Credits spent across this project, by the kind of thing made.');
        const space = await sentence.evaluate((p) => {
          const below = p.getBoundingClientRect().bottom;
          const chart = p.nextElementSibling!;
          const tops = [...chart.querySelectorAll('*')]
            .map((el) => el.getBoundingClientRect())
            .filter((r) => r.width && r.height)
            .map((r) => r.top);
          return Math.min(...tops) - below;
        });
        expect(space, `${credits} credits at ${width}px`).toBeGreaterThanOrEqual(15.5);
        expect(await overlaps(page), `${credits} credits at ${width}px`).toEqual([]);
      }
  });
}

test('the limit group, the module rows, Choose all and Sort are level; Contributors counts the agent', async ({
  page,
}) => {
  await signIn(page);
  const { place } = places[1];
  for (const [width, height] of [
    [1920, 1080],
    [1280, 800],
  ] as const) {
    await page.setViewportSize({ width, height });
    await open(page, place);
    // the project's limit: its words, then its button beside them, level with the period choice and Export CSV
    const words = page.getByText('Project credit limit', { exact: true });
    const button = page.getByRole('button', { name: 'Credit limits' });
    const exportCsv = page.getByRole('link', { name: 'Export CSV' });
    const group = words.locator('xpath=../..');
    expect((await button.boundingBox())!.x).toBeGreaterThan((await words.boundingBox())!.x + 100);
    expect(Math.abs((await middle(button)) - (await middle(group)))).toBeLessThanOrEqual(3);
    expect(Math.abs((await middle(group)) - (await middle(exportCsv)))).toBeLessThanOrEqual(4);
    // each module row: "No limit" on the line of the numbers, each number under its label
    for (const row of await page.getByTestId('module-row').all()) {
      const credits = row.locator('span', { hasText: /^Credits/ }).locator('b');
      const limit = row.getByText('No limit', { exact: true });
      expect(Math.abs((await middle(limit)) - (await middle(credits)))).toBeLessThanOrEqual(2);
      const label = row.getByText('Credits', { exact: true });
      expect((await label.boundingBox())!.y).toBeLessThan((await credits.boundingBox())!.y);
    }
    // Choose all and its checkbox, Sort and its menu: level
    const choose = page.getByText(/^Choose all \d+$/);
    const box = page.getByRole('group', { name: 'Choose modules' }).getByRole('checkbox');
    expect(Math.abs((await middle(choose)) - (await middle(box)))).toBeLessThanOrEqual(2);
    const sort = page.getByText('Sort', { exact: true });
    const menu = page.getByRole('combobox', { name: 'Sort modules' });
    expect(Math.abs((await middle(sort)) - (await middle(menu)))).toBeLessThanOrEqual(2);
    expect((await menu.boundingBox())!.x).toBeGreaterThan((await sort.boundingBox())!.x);
  }
  // Contributors: the agent's use counts; the email under it is the owner's, and says so
  const tile = page.getByText('Contributors', { exact: true }).locator('..');
  await expect(tile).toContainText('1 person');
  await expect(tile).toContainText(`Owner: ${ACCOUNTS.user.email}`);
});

/** A new made-up person, signed in, in a browser of their own. */
async function person(browser: Browser, name: string) {
  const page = await (await browser.newContext()).newPage();
  const email = `${name.toLowerCase()}-${Date.now()}-${Math.random().toString(36).slice(2, 6)}@local.test`;
  const made = await page.request.post('/api/auth/register', {
    data: { email, name, password: 'Analytics-person-2026-pass' },
  });
  expect(made.ok(), await made.text()).toBe(true);
  return { email, page };
}

const contributorsTile = (page: Page) => page.getByText('Contributors', { exact: true }).locator('..');

test("another member sees the maker's email, never their own; once the maker has left, the organization's name", async ({
  browser,
}) => {
  test.setTimeout(120_000);
  // Mo (a member of the e2e user's organization) makes the project; Una, another member, and Vic, a guest, open it
  const mo = await person(browser, 'Mo');
  const una = await person(browser, 'Una');
  const vic = await person(browser, 'Vic');
  joinOrgOf(ACCOUNTS.user.email, mo.email);
  joinOrgOf(ACCOUNTS.user.email, una.email);
  const org = ((await (await mo.page.request.get('/api/orgs')).json()) as { orgs: { ref: string; name: string }[] })
    .orgs[0];
  const made = await mo.page.request.post('/api/projects', { data: { name: `Mo's film ${Date.now()}`, org: org.ref } });
  expect(made.ok(), await made.text()).toBe(true);
  const film = (await made.json()) as Place;
  const added = await mo.page.request.post(`/api/projects/${film.id}/members`, {
    data: {
      people: [{ email: una.email, role: 'creator' }],
    },
  });
  expect(((await added.json()) as { problems: unknown[] }).problems).toEqual([]);
  // added from outside before Task 33 (part 4): a guest keeps the place; a project's Add now takes only its organization's people
  addGuest(film.id, vic.email, 'viewer');
  for (const who of [una, vic]) {
    await open(who.page, film);
    await expect(contributorsTile(who.page)).toContainText(`Owner: ${mo.email}`);
    await expect(contributorsTile(who.page)).not.toContainText(who.email);
  }
  // Mo leaves the organization: the members list no longer shows Mo, so neither does this page
  runSql(
    'DELETE FROM organization_members WHERE user_id = (SELECT id FROM users WHERE email = %s) AND org_id = ' +
      '(SELECT id FROM organizations WHERE ref = %s)',
    [mo.email, org.ref],
  );
  await open(vic.page, film);
  await expect(contributorsTile(vic.page)).toContainText(`Organization: ${org.name}`);
  await expect(vic.page.getByText(mo.email)).toHaveCount(0);
});
