// Signing in through the form, the shell around every page, and signing out, in the React studio.

import { expect, test, type Locator } from '@playwright/test';
import { shownCredits } from '../../src/common/format';
import { ACCOUNTS } from './accounts';
import { axe } from './axe';
import { runSql } from './db';
import { project } from './seed';
import { signIn } from './signin';
import { watch } from './watch';

const PNG = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==',
  'base64',
);

async function box(l: Locator) {
  const b = await l.boundingBox();
  expect(b).not.toBeNull();
  return b!;
}

test('sign in, see the shell, sign out', async ({ page }) => {
  const problems = watch(page);
  await page.goto('/library'); // any page of the studio asks someone signed out to sign in
  await expect(page.getByRole('heading', { name: 'Welcome back' })).toBeVisible();
  // Changed on purpose in Task 24: a real still from the landing's takes, no longer a drawn scene
  await expect(page.getByTestId('scene')).toBeVisible();
  await expect
    .poll(() =>
      page.getByTestId('scene').evaluate((still: HTMLImageElement) => (still.complete ? still.naturalWidth : 0)),
    )
    .toBeGreaterThan(0);
  await expect(page.getByTestId('timecode')).not.toHaveText('01:00:00:00'); // and its timecode runs

  await page.getByPlaceholder('you@company.com').fill(ACCOUNTS.user.email);
  await page.getByPlaceholder('Your password').fill(ACCOUNTS.user.password);
  await page.getByRole('region', { name: 'Sign-in form' }).getByRole('button', { name: 'Sign in' }).click();

  // Changed on purpose in Task 25 (I1): signing in lands on Home, not All projects
  await expect(page).toHaveURL(/\/home$/);
  const sidebar = page.getByRole('complementary', { name: 'Scene.ai' });
  await expect(sidebar.getByRole('link', { name: 'Home', exact: true })).toHaveClass(/on/);
  // Changed on purpose in Task 5 (8-organization-credits-only.md): nobody has credits of their own any more; the top bar
  // shows the balance of the organization shown (the first one in a new browser), never a personal one.
  const { orgs } = (await (await page.request.get('/api/orgs')).json()) as { orgs: { ref: string; name: string }[] };
  const badge = page.getByTitle(`Credits of ${orgs[0].name}`);
  await expect(badge).toBeVisible();
  // other tests may spend from the same organization meanwhile: the badge shows its balance as the studio has it now
  await expect
    .poll(async () => {
      const now = await page.request.get(`/api/orgs/${orgs[0].ref}/credits`);
      const { balance } = (await now.json()) as { balance: number };
      return (await badge.textContent())?.includes(shownCredits(balance)); // Task 8: in credits, 10 units each
    })
    .toBe(true);
  await expect(page).toHaveTitle('Home · Scene.ai');

  // Changed on purpose in Task 23: every page in the menu has the sidebar, the settings pages too (they were a page
  // without it). A narrow window has the pages in the dropdown of the bar across the top instead.
  await page.goto('/settings');
  await expect(page.locator('[data-layout]')).toHaveAttribute('data-layout', 'railed');
  await expect(sidebar.getByRole('link', { name: 'Guide' })).toBeVisible();
  await page.setViewportSize({ width: 800, height: 720 });
  await expect(page.locator('[data-layout]')).toHaveAttribute('data-layout', 'compact');
  await page.getByRole('button', { name: 'Open the menu' }).click();
  await expect(page.getByRole('menu', { name: 'Pages' })).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('menu', { name: 'Pages' })).toBeHidden();

  await page.getByRole('button', { name: 'Your account' }).click();
  await page.getByRole('menuitem', { name: 'Sign out' }).click();
  await expect(page).toHaveURL(/\/$/); // signed out: the landing page
  await expect(page.getByRole('heading', { name: 'Direct your scene.' })).toBeVisible();
  expect(problems).toEqual([]);
});

test('a wrong password is said so on the form', async ({ page }) => {
  await page.goto('/signin');
  await page.getByPlaceholder('you@company.com').fill(ACCOUNTS.user.email);
  await page.getByPlaceholder('Your password').fill('not the password');
  await page.getByRole('region', { name: 'Sign-in form' }).getByRole('button', { name: 'Sign in' }).click();
  await expect(page.locator('.notice')).toHaveText('Wrong email or password.');
});

test("Task 8's notice about credits is shown once to an account made before go-live, and stays closed", async ({
  page,
}) => {
  await signIn(page, 'admin');
  // no go-live mark on this test studio: nobody is told
  await page.goto('/projects');
  await expect(page.getByRole('link', { name: 'All projects' }).first()).toBeVisible();
  await expect(page.getByTestId('credit-notice')).toHaveCount(0);
  // go-live now (close_personal_credits.py --apply writes the mark): the admin's account was made before it
  runSql("INSERT INTO settings (key, value) VALUES ('personal_credits_closed', %s)", [String(Date.now() / 1000)]);
  try {
    await page.reload();
    const notice = page.getByTestId('credit-notice');
    await expect(notice).toHaveText(
      /Credits now belong to organizations, and 1 credit = ₹1\. Old personal credits have ended\./,
    );
    await notice.getByRole('button', { name: 'Close the notice about credits' }).click();
    await expect(notice).toHaveCount(0);
    await page.reload(); // closed on the server: not again, here or on another computer
    await expect(page.getByRole('link', { name: 'All projects' }).first()).toBeVisible();
    await expect(page.getByTestId('credit-notice')).toHaveCount(0);
  } finally {
    runSql("DELETE FROM settings WHERE key = 'personal_credits_closed'"); // the other tests' studio: not live yet
  }
});

test('Task 23: the canvas has one quiet bar, every control 34px; the balance in the bar, the organization in the account menu', async ({
  page,
}) => {
  const problems = watch(page);
  await signIn(page);
  const name = `Quiet bar ${Date.now()}`;
  const film = await project(page, name);
  await page.goto(`/canvas/${film.ref}`);
  const bar = page.getByRole('banner');
  // Changed on purpose in Task 29 (Fix 1): on the left the logo, the menu's button, then Project › Module, whose
  // button switches between the modules
  await expect(bar.getByRole('link', { name })).toBeVisible({ timeout: 15_000 });
  await expect(bar.getByRole('button', { name: /^Switch module/ })).toContainText('Module 1');
  expect((await box(bar)).height).toBe(46);
  for (const control of [
    bar.getByRole('button', { name: 'Open the menu' }),
    bar.getByRole('link', { name }),
    bar.getByRole('button', { name: /^Switch module/ }),
    bar.getByRole('button', { name: 'Only you are here' }),
    bar.getByRole('button', { name: 'Share', exact: true }),
    bar.getByRole('button', { name: 'Panel', exact: true }),
    bar.getByTestId('credit-badge'),
    bar.getByRole('button', { name: 'Your account' }),
  ])
    expect((await box(control)).height).toBe(34);
  // Changed on purpose in Task 29 (Fix 5): no sidebar here; the balance is in the bar again, just before the account's
  // button, and only there; the organization is in the account menu
  await expect(page.getByRole('complementary', { name: 'Scene.ai' })).toHaveCount(0);
  await expect(page.getByTestId('credit-badge')).toHaveCount(1);
  const badge = bar.getByTestId('credit-badge');
  await expect(badge).toBeVisible();
  const account = await box(bar.getByRole('button', { name: 'Your account' }));
  const b = await box(badge);
  expect(b.x + b.width).toBeLessThanOrEqual(account.x);
  expect(account.x - (b.x + b.width)).toBeLessThanOrEqual(12);
  await bar.getByRole('button', { name: 'Your account' }).click();
  const menu = page.getByRole('menu', { name: 'Account' });
  await expect(menu.getByTestId('credit-badge')).toHaveCount(0);
  await expect(menu.getByRole('menuitem', { name: /^[\d,.]+ credits? of/ })).toHaveCount(0); // no Credits row
  const { orgs } = (await (await page.request.get('/api/orgs')).json()) as { orgs: { name: string }[] };
  await expect(menu.getByTestId('org-chip')).toHaveText(new RegExp(orgs[0].name));
  // every entry the account menu had is still there (Task 15's among them)
  // (Task 29, Fix 10: Usage is no longer one; it stays a part of Organization settings)
  await expect(menu.getByRole('menuitem', { name: 'Usage' })).toHaveCount(0);
  for (const entry of ['Organization settings', 'Manage team', 'Plan and credits', 'Settings', 'Sign out'])
    await expect(menu.getByRole('menuitem', { name: entry, exact: true })).toBeVisible();
  // the balance opens its panel: the organization's name, Your limits and the bars in it, and the badge says it is open
  await page.keyboard.press('Escape');
  await expect(badge).toHaveAttribute('aria-expanded', 'false');
  await badge.click();
  await expect(menu).toBeHidden();
  await expect(badge).toHaveAttribute('aria-expanded', 'true');
  await expect(page.getByText('Your limits')).toBeVisible();
  await expect(page.getByText(orgs[0].name, { exact: true }).last()).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(badge).toHaveAttribute('aria-expanded', 'false');
  await expect(page.getByText('Your limits')).toBeHidden();
  expect(problems).toEqual([]);
});

test('Task 23: the first-time tip sits beside the tools, clear of them, the map and the zoom, on a 768px window', async ({
  page,
}) => {
  const problems = watch(page);
  await page.setViewportSize({ width: 1366, height: 768 });
  const account = { email: `tip-${Date.now()}@local.test`, name: 'Tip person', password: 'Tip-person-2026-pass' };
  const made = await page.request.post('/api/auth/register', { data: account });
  expect(made.ok(), await made.text()).toBe(true);
  const film = await project(page, 'Tip room'); // in an organization of its own
  for (const name of ['One', 'Two']) {
    const up = await page.request.post('/api/library/upload', {
      multipart: { file: { name: `${name}.png`, mimeType: 'image/png', buffer: PNG }, project_id: String(film.id) },
    });
    expect(up.ok(), await up.text()).toBe(true);
  }
  await page.goto(`/canvas/${film.ref}`);
  const tip = page.getByRole('complementary', { name: 'Tip' });
  await expect(tip).toBeVisible({ timeout: 15_000 });
  const map = page.locator('[class*="minimap"]').first(); // on by default, with two frames or more
  await expect(map).toBeVisible();
  const t = await box(tip);
  for (const other of [
    page.getByRole('toolbar', { name: 'Canvas tools' }),
    page.getByRole('toolbar', { name: 'Zoom' }),
    map,
  ]) {
    const o = await box(other);
    const meets = t.x < o.x + o.width && o.x < t.x + t.width && t.y < o.y + o.height && o.y < t.y + t.height;
    expect(meets, `the tip ${JSON.stringify(t)} meets ${JSON.stringify(o)}`).toBe(false);
  }
  expect(t.x).toBeGreaterThanOrEqual((await box(page.getByRole('toolbar', { name: 'Canvas tools' }))).x + 40); // beside it
  expect(problems).toEqual([]);
});

// Task 29, Fix 1: the logo is the menu's button on every page with the bar; the sidebar button is gone; the module's
// name opens only the modules.
test.describe('Task 29: the menu opens from the logo', () => {
  let film: { id: number; ref: string };
  let mod: { ref: string };
  const name = `Logo menu ${Date.now()}`;
  test.beforeAll(async ({ browser }) => {
    const page = await browser.newPage();
    await signIn(page);
    film = await project(page, name);
    const made = await page.request.post('/api/projects', { data: { name: 'Logo part 2', parent_id: film.id } });
    expect(made.ok(), await made.text()).toBe(true);
    mod = (await made.json()) as { ref: string };
    await page.context().close();
  });

  /** The bar's first control is the logo button, named "Open the menu", and no button or link is the old sidebar. */
  async function logoFirst(page: import('@playwright/test').Page) {
    const bar = page.getByRole('banner');
    const logo = bar.getByRole('button', { name: 'Open the menu' });
    await expect(logo).toBeVisible({ timeout: 15_000 });
    await expect(logo).toHaveAttribute('aria-haspopup', 'menu');
    await expect(logo).toHaveAttribute('aria-expanded', 'false');
    expect(await logo.locator('img').count()).toBe(1);
    const left = (await box(logo)).x;
    expect(left).toBeLessThanOrEqual(12);
    await expect(bar.getByRole('link', { name: 'Home' })).toHaveCount(0);
    expect(await bar.locator('img').count()).toBe(1); // one logo, no second picture beside a button
    return logo;
  }

  test('on a canvas: mouse, keyboard; Home first; the module name shows only the modules', async ({ page }) => {
    const problems = watch(page);
    await page.setViewportSize({ width: 1280, height: 720 });
    await signIn(page);
    await page.goto(`/canvas/${film.ref}`);
    const logo = await logoFirst(page);
    await expect(page.getByRole('banner').getByRole('link', { name })).toBeVisible();
    await logo.click();
    const menu = page.getByRole('menu', { name: 'Project' });
    await expect(menu).toBeVisible();
    await expect(logo).toHaveAttribute('aria-expanded', 'true');
    await expect(menu.getByRole('menuitem').first()).toHaveText('Home');
    // under the logo
    const m = await box(menu);
    const l = await box(logo);
    expect(m.y).toBeGreaterThanOrEqual(l.y + l.height);
    expect(Math.abs(m.x - l.x)).toBeLessThanOrEqual(12);
    await page.keyboard.press('Escape');
    await expect(menu).toBeHidden();
    await expect(logo).toBeFocused();
    // the keyboard alone
    await page.keyboard.press('Enter');
    await expect(menu).toBeVisible();
    await expect(menu.getByRole('menuitem', { name: 'Home', exact: true })).toBeFocused();
    await page.keyboard.press('Escape');
    await expect(logo).toBeFocused();

    // the module's name: only the modules, the open one ticked, and New module
    const switcher = page.getByRole('banner').getByRole('button', { name: /^Switch module/ });
    await switcher.click();
    // named apart from the logo menu's Modules list (Task 29 review)
    const list = page.getByRole('menu', { name: 'Switch module', exact: true });
    await expect(list).toBeVisible();
    await expect(page.getByRole('menu', { name: 'Project' })).toBeHidden();
    await expect(list.getByRole('menuitemradio')).toHaveText(['Module 1', 'Logo part 2']);
    await expect(list.getByRole('menuitemradio', { name: 'Module 1' })).toHaveAttribute('aria-checked', 'true');
    await expect(list.getByRole('menuitem', { name: 'New module' })).toBeVisible();
    for (const other of ['Home', 'Project home', 'Module analytics', 'Shortcuts'])
      await expect(list.getByRole('menuitem', { name: other })).toHaveCount(0);
    const s = await box(switcher);
    expect((await box(list)).x).toBeGreaterThanOrEqual(s.x - 4);
    await page.keyboard.press('Escape');
    await expect(list).toBeHidden();
    await expect(switcher).toBeFocused();
    await switcher.click();
    await list.getByRole('menuitemradio', { name: 'Logo part 2' }).click();
    await expect(page).toHaveURL(new RegExp(`/canvas/${film.ref}/module/${mod.ref}$`));
    await expect(page.getByRole('banner').getByRole('button', { name: /^Switch module/ })).toContainText('Logo part 2');
    expect(problems).toEqual([]);
  });

  test("on a project's page, its analytics, and 860px and narrower, the logo opens the pages", async ({ page }) => {
    const problems = watch(page);
    await signIn(page);
    for (const [width, where] of [
      [1280, `/project/${film.ref}`],
      [1280, `/analytics/${film.ref}`],
      [860, '/projects'],
      [390, '/library'],
      [390, `/canvas/${film.ref}`],
    ] as const) {
      await page.setViewportSize({ width, height: 800 });
      await page.goto(where);
      const logo = await logoFirst(page);
      await logo.click();
      const menu = page.getByRole('menu', { name: where.startsWith('/canvas') ? 'Project' : 'Pages' });
      await expect(menu, `${where} at ${width}px`).toBeVisible();
      await expect(menu.getByRole('menuitem', { name: 'Home' }).first()).toBeVisible();
      const m = await box(menu);
      expect(m.x).toBeGreaterThanOrEqual(0);
      expect(m.x + m.width).toBeLessThanOrEqual(width);
      await page.keyboard.press('Escape');
      await expect(menu).toBeHidden();
    }
    expect(problems).toEqual([]);
  });

  test('touch: a tap on the logo opens the menu', async ({ browser }) => {
    const context = await browser.newContext({ hasTouch: true, isMobile: true, viewport: { width: 390, height: 844 } });
    const page = await context.newPage();
    await signIn(page);
    await page.goto(`/canvas/${film.ref}`);
    const logo = await logoFirst(page);
    await logo.tap();
    await expect(page.getByRole('menu', { name: 'Project' })).toBeVisible();
    await expect(logo).toHaveAttribute('aria-expanded', 'true');
    await context.close();
  });

  test('pages with the sidebar keep it, with no logo button', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await signIn(page);
    for (const where of ['/home', '/projects', '/library']) {
      await page.goto(where);
      await expect(page.getByRole('complementary', { name: 'Scene.ai' })).toBeVisible();
      await expect(page.getByRole('banner')).toHaveCount(0);
      await expect(page.getByRole('button', { name: 'Open the menu' })).toHaveCount(0);
    }
  });
});

// Task 29, Fix 5: the balance is on the bar again, in one place only, and the bar never overflows.
test.describe('Task 29: the balance on the bar', () => {
  test('exactly one balance on every page, both themes, wide and on a phone', async ({ page }) => {
    const problems = watch(page);
    await signIn(page);
    const film = await project(page, `One balance ${Date.now()}`);
    for (const theme of ['dark', 'light'] as const)
      for (const [width, height] of [
        [1280, 800],
        [390, 844],
      ])
        for (const where of [
          `/canvas/${film.ref}`,
          `/project/${film.ref}`,
          `/analytics/${film.ref}`,
          '/home',
          '/projects',
          '/library',
          '/settings',
        ]) {
          await page.setViewportSize({ width, height });
          await page.emulateMedia({ colorScheme: theme });
          await page.goto(where);
          const badge = page.getByTestId('credit-badge');
          await expect(badge, `${where} at ${width}px`).toHaveCount(1, { timeout: 15_000 });
          await expect(badge).toBeVisible();
          const b = await box(badge);
          expect(b.x).toBeGreaterThanOrEqual(0);
          expect(b.x + b.width, `${where} at ${width}px`).toBeLessThanOrEqual(width);
          // the account menu holds no second one
          const railed = (await page.locator('[data-layout]').getAttribute('data-layout')) === 'railed';
          if (!railed) {
            await page.getByRole('button', { name: 'Your account' }).click();
            await expect(page.getByRole('menu', { name: 'Account' })).toBeVisible();
            await expect(badge).toHaveCount(1);
            await page.keyboard.press('Escape');
          }
        }
    expect(problems).toEqual([]);
  });

  test('a large balance and several people on the canvas: the bar never overflows; the project name gives way', async ({
    browser,
  }) => {
    const ADDRESS = { 'cf-connecting-ip': `198.51.100.${1 + Math.floor(Math.random() * 250)}` };
    const people: { page: import('@playwright/test').Page; id: number }[] = [];
    for (const name of ['Asha Rao', 'Kiran Das', 'Meera Iyer', 'Ravi Shah']) {
      const page = await (await browser.newContext({ extraHTTPHeaders: ADDRESS })).newPage();
      const made = await page.request.post('/api/auth/register', {
        data: {
          email: `bar-${name.split(' ')[0].toLowerCase()}-${Date.now()}@local.test`,
          name,
          password: 'Bar-person-2026-pass',
        },
      });
      expect(made.ok(), await made.text()).toBe(true);
      people.push({ page, id: ((await made.json()) as { id: number }).id });
    }
    const owner = people[0].page;
    const org = (await (await owner.request.post('/api/orgs', { data: { name: 'Big Balance Films' } })).json()) as {
      ref: string;
    };
    const film = (await (
      await owner.request.post('/api/projects', {
        data: { name: 'A very long project name that goes on and on to fill the bar', org: org.ref },
      })
    ).json()) as { id: number; ref: string };
    for (const other of people.slice(1))
      runSql(
        "INSERT INTO organization_members (org_id, user_id, role, joined) SELECT id, %s, 'member', now() FROM organizations WHERE ref = %s",
        [other.id, org.ref],
      );
    runSql("UPDATE projects SET org_open = 'creator' WHERE id = %s", [film.id]);
    runSql('UPDATE organizations SET credits = 12345675 WHERE ref = %s', [org.ref]); // 1,234,567.5 credits
    for (const other of people.slice(1)) await other.page.goto(`/canvas/${film.ref}`);
    await owner.goto(`/canvas/${film.ref}`);
    const bar = owner.getByRole('banner');
    const badge = bar.getByTestId('credit-badge');
    await expect(badge).toHaveAccessibleName(/^1,234,567\.5 credits/, { timeout: 15_000 });
    for (const width of [1280, 860, 390]) {
      await owner.setViewportSize({ width, height: 800 });
      await expect(badge).toBeVisible();
      const fit = await bar.evaluate((el) => ({ scroll: el.scrollWidth, client: el.clientWidth }));
      expect(fit.scroll, `the bar at ${width}px`).toBeLessThanOrEqual(fit.client);
      for (const control of [
        bar.getByRole('button', { name: 'Open the menu' }),
        bar.getByRole('button', { name: /^Switch module/ }),
        badge,
        bar.getByRole('button', { name: 'Your account' }),
      ]) {
        const c = await box(control);
        expect(c.x, `at ${width}px`).toBeGreaterThanOrEqual(0);
        expect(c.x + c.width, `at ${width}px`).toBeLessThanOrEqual(width);
      }
      const text = (await badge.innerText()).replace(/\s+/g, ' ');
      if (width === 390)
        expect(text).toContain('1.2M'); // short on a phone; the whole number is in its name
      else expect(text).toContain('1,234,567.5');
      // the project's name gives way first: it is cut, never the balance
      const name = bar.getByRole('link', { name: /A very long project name/ });
      if (await name.isVisible())
        expect(await name.evaluate((el) => el.scrollWidth > el.clientWidth || el.clientWidth < 400)).toBe(true);
    }
    await badge.click();
    await expect(owner.getByRole('dialog', { name: /^Credits of/ }).getByText('1,234,567.5')).toBeVisible();
    for (const other of people) await other.page.context().close();
  });
});

// Task 29, Fix 9: the credit panel shows my own limits as bars, changes live while open, fits a phone and a low window,
// and the balance's dot and name say when I can't spend.
test('Task 29: my limits in the credit panel, live, on a phone and in a low window, both themes', async ({
  browser,
}) => {
  const ADDRESS = { 'cf-connecting-ip': `198.51.100.${1 + Math.floor(Math.random() * 250)}` };
  const make = async (name: string) => {
    const page = await (await browser.newContext({ extraHTTPHeaders: ADDRESS })).newPage();
    const made = await page.request.post('/api/auth/register', {
      data: {
        email: `panel-${name.split(' ')[0].toLowerCase()}-${Date.now()}@local.test`,
        name,
        password: 'Panel-person-2026-pass',
      },
    });
    expect(made.ok(), await made.text()).toBe(true);
    return { page, id: ((await made.json()) as { id: number }).id };
  };
  const owner = await make('Asha Rao');
  const member = await make('Meera Iyer');
  const page = member.page;
  const problems = watch(page);
  const org = (await (await owner.page.request.post('/api/orgs', { data: { name: 'Panel Films' } })).json()) as {
    ref: string;
  };
  const film = (await (
    await owner.page.request.post('/api/projects', { data: { name: 'Panel teaser', org: org.ref } })
  ).json()) as { id: number };
  runSql(
    "INSERT INTO organization_members (org_id, user_id, role, joined) SELECT id, %s, 'member', now() FROM organizations WHERE ref = %s",
    [member.id, org.ref],
  );
  runSql("UPDATE projects SET org_open = 'creator' WHERE id = %s", [film.id]);
  runSql('UPDATE organizations SET credits = 50000 WHERE ref = %s', [org.ref]);
  const TITLE = { template: 'title_card', values: { title: 'Panel night' } };
  const price = (
    (await (await page.request.post('/api/motion/estimate', { data: { ...TITLE, project_id: film.id } })).json()) as {
      credits: number;
    }
  ).credits;
  const limits = await owner.page.request.put(`/api/orgs/${org.ref}/limits`, {
    data: { member_day: 2 * price, member_month: 10 * price },
  });
  expect(limits.ok(), await limits.text()).toBe(true);

  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto('/home');
  const badge = page.getByTestId('credit-badge');
  await badge.click();
  const today = page.getByTestId('my-limit-day');
  await expect(today).toContainText(`0 of ${shownCredits(2 * price)} used`);
  await expect(today.getByRole('meter', { name: 'Today, your limit' })).toHaveAttribute('aria-valuenow', '0');
  await expect(page.getByTestId('my-limit-month')).toContainText('Starts again on');
  // a render while the panel is open: the panel changes without a reload
  expect((await page.request.post('/api/motion/render', { data: { ...TITLE, project_id: film.id } })).ok()).toBe(true);
  await expect(today).toContainText(`${shownCredits(price)} of ${shownCredits(2 * price)} used`);
  await expect(today).toContainText(`${shownCredits(price)} left`);
  await expect(badge).not.toHaveAccessibleName(/limit reached/);
  // the second one reaches the daily limit: the bar says so, one notice with Ask for more, and the balance's dot
  expect((await page.request.post('/api/motion/render', { data: { ...TITLE, project_id: film.id } })).ok()).toBe(true);
  await expect(today).toHaveAttribute('data-state', 'reached');
  await expect(today).toContainText('Limit reached');
  await expect(page.getByText(/You've reached your daily limit\. The organization still has credits\./)).toBeVisible();
  await expect(page.getByTestId('ask-for-more')).toBeVisible();
  await expect(badge).toHaveAccessibleName(/daily limit reached/);
  // Task 29 review: a dialog with a name (not a menu), its bars exposed with a name and a value, and axe finds nothing
  const dialog = page.getByRole('dialog', { name: 'Credits of Panel Films' });
  await expect(dialog).toBeVisible();
  await expect(page.getByRole('menu')).toHaveCount(0);
  await expect(dialog.getByRole('meter', { name: 'Today, your limit' })).toHaveAttribute(
    'aria-valuenow',
    String(2 * price),
  );
  await expect(dialog.getByRole('meter', { name: 'This month, your limit' })).toHaveAttribute(
    'aria-valuetext',
    `${shownCredits(2 * price)} of ${shownCredits(10 * price)} used`,
  );
  // one live region only, the panel itself: nothing inside it is one of its own
  const live = dialog.locator('[aria-live], [role="status"], [role="alert"]');
  await expect(live).toHaveCount(1);
  await expect(live).toContainText('Your limits');
  expect(await axe(page, 'credit panel', ['main'])).toEqual([]);
  // asking, declined, then allowed, while the panel stays open: it follows each answer without a reload
  const asked = await page.request.post(`/api/orgs/${org.ref}/requests`, { data: { period: 'day', amount: price } });
  expect(asked.ok(), await asked.text()).toBe(true);
  const id = ((await asked.json()) as { mine: { id: number } }).mine.id;
  await expect(dialog.getByText('Request sent')).toBeVisible();
  await expect(page.getByTestId('ask-for-more')).toHaveCount(0);
  const declined = await owner.page.request.post(`/api/orgs/${org.ref}/requests/${id}`, {
    data: { choice: 'decline' },
  });
  expect(declined.ok(), await declined.text()).toBe(true);
  await expect(page.getByTestId('ask-for-more')).toBeVisible();
  await expect(dialog.getByText('Request sent')).toHaveCount(0);
  const again = await page.request.post(`/api/orgs/${org.ref}/requests`, { data: { period: 'day', amount: price } });
  expect(again.ok(), await again.text()).toBe(true);
  await expect(dialog.getByText('Request sent')).toBeVisible();
  const allowed = await owner.page.request.post(
    `/api/orgs/${org.ref}/requests/${((await again.json()) as { mine: { id: number } }).mine.id}`,
    { data: { choice: 'allow', amount: price } },
  );
  expect(allowed.ok(), await allowed.text()).toBe(true);
  await expect(dialog.getByText(/You've reached your daily limit/)).toHaveCount(0);
  await expect(today).toContainText(`Includes ${shownCredits(price)} allowed for today`);
  await page.keyboard.press('Escape');

  for (const theme of ['dark', 'light'] as const)
    for (const [width, height] of [
      [390, 844],
      [1280, 500],
    ]) {
      await page.setViewportSize({ width, height });
      await page.emulateMedia({ colorScheme: theme });
      await page.goto('/home');
      await badge.click();
      const panel = page.getByRole('dialog', { name: /^Credits of/ });
      await expect(panel).toBeVisible();
      const b = await box(panel);
      expect(b.x, `${width}x${height}`).toBeGreaterThanOrEqual(0);
      expect(b.x + b.width).toBeLessThanOrEqual(width);
      expect(b.y).toBeGreaterThanOrEqual(0);
      expect(b.y + b.height).toBeLessThanOrEqual(height);
      expect(await panel.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true);
      // the link at its end can be reached (it scrolls inside a low window)
      const plan = panel.getByRole('link', { name: 'Plan and credits' });
      await plan.scrollIntoViewIfNeeded();
      await expect(plan).toBeInViewport();
      await page.keyboard.press('Escape');
    }
  expect(problems).toEqual([]);
  await owner.page.context().close();
  await page.context().close();
});

// Task 29, Fix 10: no Usage row in the account menu, for an Owner, an Admin and a Member, on Home and on a canvas; the
// usage part of Organization settings and the settings side menu are unchanged.
test('Task 29: no Usage in the account menu; Organization settings still shows usage; the side menu is the same', async ({
  browser,
}) => {
  const ADDRESS = { 'cf-connecting-ip': `198.51.100.${1 + Math.floor(Math.random() * 250)}` };
  const make = async (name: string) => {
    const page = await (await browser.newContext({ extraHTTPHeaders: ADDRESS })).newPage();
    const made = await page.request.post('/api/auth/register', {
      data: {
        email: `usage-${name.split(' ')[0].toLowerCase()}-${Date.now()}@local.test`,
        name,
        password: 'Usage-person-2026-pass',
      },
    });
    expect(made.ok(), await made.text()).toBe(true);
    return { page, id: ((await made.json()) as { id: number }).id };
  };
  const owner = await make('Asha Rao');
  const admin = await make('Kiran Das');
  const member = await make('Meera Iyer');
  const org = (await (await owner.page.request.post('/api/orgs', { data: { name: 'Usage Films' } })).json()) as {
    ref: string;
  };
  const film = (await (
    await owner.page.request.post('/api/projects', { data: { name: 'Usage reel', org: org.ref } })
  ).json()) as { id: number; ref: string };
  for (const [who, role] of [
    [admin, 'admin'],
    [member, 'member'],
  ] as const)
    runSql(
      'INSERT INTO organization_members (org_id, user_id, role, joined) SELECT id, %s, %s, now() FROM organizations WHERE ref = %s',
      [who.id, role, org.ref],
    );
  runSql("UPDATE projects SET org_open = 'creator' WHERE id = %s", [film.id]);
  for (const who of [owner, admin, member]) {
    const page = who.page;
    await page.setViewportSize({ width: 1280, height: 800 });
    for (const where of ['/home', `/canvas/${film.ref}`]) {
      await page.goto(where);
      await page.getByRole('button', { name: 'Your account' }).click();
      const menu = page.getByRole('menu', { name: 'Account' });
      // Changed on purpose in Task 35 (fix 18): Organization settings is the Owner's; Plan and credits is everyone's
      await expect(menu.getByRole('menuitem', { name: 'Plan and credits' })).toBeVisible({ timeout: 15_000 });
      await expect(menu.getByRole('menuitem', { name: 'Organization settings' })).toHaveCount(who === owner ? 1 : 0);
      await expect(menu.getByRole('menuitem', { name: 'Usage' })).toHaveCount(0);
      await expect(menu.getByText('Usage', { exact: true })).toHaveCount(0);
      await page.keyboard.press('Escape');
    }
  }
  // Changed on purpose in Task 35 (fix 3): usage by project is the Owner's Analytics page; its old address opens it
  await owner.page.goto('/settings/organization#usage');
  await expect(owner.page).toHaveURL(/\/settings\/analytics$/);
  await expect(owner.page.getByTestId('org-analytics').getByRole('heading', { name: 'Spend' })).toBeVisible();
  // the settings side menu: the Owner's four pages (Task 35)
  const side = owner.page.getByRole('navigation', { name: 'Settings' });
  await expect(side.getByRole('group', { name: 'Organization' }).getByRole('link')).toHaveText([
    'Organization settings',
    'Manage team',
    'Analytics',
    'Plan and credits',
  ]);
  for (const who of [owner, admin, member]) await who.page.context().close();
});

test('Task 29 Fix 8: "Admin console" and "Studio accounts" are for a Studio admin only', async ({ page }) => {
  const problems = watch(page);
  const menuOf = async () => {
    await page.goto('/settings');
    await page.locator('[aria-haspopup="menu"]').filter({ hasText: 'your account' }).click();
    const menu = page.getByRole('menu', { name: 'Account' });
    await expect(menu.getByRole('menuitem', { name: 'Settings', exact: true })).toBeVisible();
    return menu;
  };
  // the Studio admin: Admin console, Administration in Settings, and /admin goes to the console. Changed on purpose in
  // Task 35 (fix 17): Studio accounts left Studio for the console's Users, for everyone
  await signIn(page, 'admin');
  let menu = await menuOf();
  await expect(menu.getByRole('menuitem', { name: 'Admin console' })).toBeVisible();
  await expect(menu.getByRole('menuitem', { name: 'Studio accounts' })).toHaveCount(0);
  await page.keyboard.press('Escape');
  await expect(page.getByRole('link', { name: 'Open admin console' })).toBeVisible();

  // a plain user (who owns an organization), and each staff role: neither link, no Administration, /admin goes home
  try {
    for (const role of ['user', 'support', 'finance', 'moderator', 'insider']) {
      runSql('UPDATE users SET role = %s WHERE email = %s', [role, ACCOUNTS.user.email]);
      await signIn(page, 'user');
      menu = await menuOf();
      await expect(menu.getByRole('menuitem', { name: 'Admin console' }), role).toHaveCount(0);
      await expect(menu.getByRole('menuitem', { name: 'Studio accounts' }), role).toHaveCount(0);
      await page.keyboard.press('Escape');
      await expect(page.getByRole('link', { name: 'Open admin console' }), role).toHaveCount(0);
      await page.goto('/admin');
      await expect(page).not.toHaveURL(/\/admin$/);
    }
    // a stale answer naming the console for an Insider never shows the links: the page checks the role too
    await page.route('**/api/auth/me', async (route) => {
      const answer = await route.fetch();
      await route.fulfill({ response: answer, json: { ...(await answer.json()), console: { url: '', port: 1 } } });
    });
    menu = await menuOf();
    await expect(menu.getByRole('menuitem', { name: 'Admin console' })).toHaveCount(0);
    await page.keyboard.press('Escape');
    await expect(page.getByRole('link', { name: 'Open admin console' })).toHaveCount(0);
    await page.unroute('**/api/auth/me');
  } finally {
    runSql('UPDATE users SET role = %s WHERE email = %s', ['user', ACCOUNTS.user.email]);
  }
  expect(problems).toEqual([]);
});
