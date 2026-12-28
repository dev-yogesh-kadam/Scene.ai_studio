// Report a bug: from the canvas's toolbar and from the account menu, a picture attached, the report's number shown;
// a send that fails keeps everything typed. The test studio has no Slack set up (its own config, no SCENE_* settings),
// so reports only wait there: nothing ever reaches a real Slack. Made-up people only (maya@example.com).
// BUG_SHOTS=<folder> also saves the screenshots the work's report shows.

import { expect, test, type Page } from '@playwright/test';
import { CONSOLE } from '../../playwright.config';
import { ACCOUNTS } from './accounts';
import { project } from './seed';

const MAYA = { email: 'maya@example.com', name: 'Maya', password: 'Maya-test-2026-pass' };
const SHOTS = process.env.BUG_SHOTS;

async function asMaya(page: Page) {
  const made = await page.request.post('/api/auth/register', { data: MAYA });
  if (!made.ok()) {
    const signed = await page.request.post('/api/auth/login', { data: { email: MAYA.email, password: MAYA.password } });
    expect(signed.ok(), await signed.text()).toBe(true);
  }
}

async function canvas(page: Page) {
  // in an organization of Maya's (since 0039 a project is made only in one): seed.project makes it when she has none
  const made = await project(page, 'Cafe Reel');
  await page.goto(`/canvas/${made.ref}`);
  const tools = page.getByRole('toolbar', { name: 'Canvas tools' });
  await expect(tools).toBeVisible();
  return tools;
}

async function fill(page: Page) {
  const form = page.getByRole('dialog', { name: 'Report a bug' });
  await form.getByLabel('Title').fill('Video stops at 90%');
  await form.getByLabel('Type').selectOption('Video generation');
  await form.getByLabel('Description').fill('The clip reaches 90% and then fails. I tried three times.');
  return form;
}

test('a report sent from the canvas, with a picture, is answered with its number', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await asMaya(page);
  const tools = await canvas(page);
  const button = tools.getByRole('button', { name: 'Report bug' });
  await expect(button).toBeVisible();
  if (SHOTS) {
    await button.hover();
    await page.waitForTimeout(300);
    await tools.screenshot({ path: `${SHOTS}/toolbar.png` });
    await page.screenshot({ path: `${SHOTS}/canvas-toolbar.png`, clip: { x: 0, y: 250, width: 360, height: 400 } });
  }
  const picture = await page.screenshot(); // the canvas itself: a real picture to attach
  await button.click();
  const form = page.getByRole('dialog', { name: 'Report a bug' });
  await expect(form.getByRole('heading', { name: 'Report a bug' })).toBeVisible();
  const send = form.getByRole('button', { name: 'Send' });
  await expect(send).toBeDisabled(); // until the three fields are filled
  await fill(page);
  await expect(send).toBeEnabled();
  await form
    .getByLabel('Attach images or videos')
    .setInputFiles({ name: 'canvas.png', mimeType: 'image/png', buffer: picture });
  const files = form.getByRole('list', { name: 'Attached files' });
  await expect(files.getByText('canvas.png')).toBeVisible();
  await expect(files.getByRole('button', { name: 'Remove canvas.png' })).toBeVisible();
  await expect(form.getByText('We also send your name, email, this page')).toBeVisible();
  if (SHOTS) await form.screenshot({ path: `${SHOTS}/form.png` });
  await send.click();
  await expect(form.getByRole('heading', { name: 'Thanks. Your report was sent.' })).toBeVisible();
  await expect(form.getByText(/^BUG-\d+$/)).toBeVisible();
  if (SHOTS) await form.screenshot({ path: `${SHOTS}/sent.png` });
  await form.getByRole('button', { name: 'Done' }).click();
  await expect(form).toBeHidden();
});

test('the form opens from the account menu on any page, and Escape asks before throwing away what was typed', async ({
  page,
}) => {
  await asMaya(page);
  await page.goto('/projects');
  await page.getByRole('button', { name: 'Your account' }).click();
  await page.getByRole('menuitem', { name: 'Report a bug' }).click();
  const form = page.getByRole('dialog', { name: 'Report a bug' });
  await expect(form).toBeVisible();
  await form.getByLabel('Title').fill('Something');
  await page.keyboard.press('Escape');
  const asked = page.getByRole('dialog', { name: 'Discard this report?' });
  await expect(asked).toBeVisible();
  await asked.getByRole('button', { name: 'Keep editing' }).click();
  await expect(form.getByLabel('Title')).toHaveValue('Something');
  await form.getByRole('button', { name: 'Cancel' }).click();
  await page.getByRole('dialog', { name: 'Discard this report?' }).getByRole('button', { name: 'Discard' }).click();
  await expect(form).toBeHidden();
});

test('a send that fails says why and keeps everything typed', async ({ page }) => {
  await asMaya(page);
  await page.goto('/projects');
  await page.route('**/api/bug-reports', (route) =>
    route.request().method() === 'POST'
      ? route.fulfill({ status: 503, json: { detail: 'The studio is restarting. Try again in a minute.' } })
      : route.continue(),
  );
  await page.getByRole('button', { name: 'Your account' }).click();
  await page.getByRole('menuitem', { name: 'Report a bug' }).click();
  const form = await fill(page);
  await form.getByRole('button', { name: 'Send' }).click();
  await expect(form.getByRole('alert')).toHaveText('The studio is restarting. Try again in a minute.');
  await expect(form.getByLabel('Title')).toHaveValue('Video stops at 90%');
  await expect(form.getByLabel('Type')).toHaveValue('Video generation');
  await expect(form.getByLabel('Description')).toHaveValue(/I tried three times/);
  await expect(form.getByRole('button', { name: 'Send' })).toBeEnabled();
  await page.unroute('**/api/bug-reports');
  await form.getByRole('button', { name: 'Send' }).click();
  await expect(form.getByRole('heading', { name: 'Thanks. Your report was sent.' })).toBeVisible();
});

test('the console lists the reports in its System section', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto(`${CONSOLE}/signin`);
  await page.getByPlaceholder('you@company.com').fill(ACCOUNTS.admin.email);
  await page.getByPlaceholder('Your password').fill(ACCOUNTS.admin.password);
  await page.getByRole('region', { name: 'Sign-in form' }).getByRole('button', { name: 'Sign in' }).click();
  await expect(page).not.toHaveURL(/\/signin$/);
  await page.goto(`${CONSOLE}/system`);
  const card = page
    .locator('div')
    .filter({ has: page.getByRole('heading', { name: 'Bug reports', exact: true }) })
    .filter({ has: page.getByRole('table') })
    .last();
  await expect(card.getByText('Slack is not connected').first()).toBeVisible();
  await expect(card.getByText('Video stops at 90%').first()).toBeVisible();
  if (SHOTS) await card.screenshot({ path: `${SHOTS}/console-card.png` });
  await card.getByText('Video stops at 90%').last().click(); // the first test's, the one with a picture
  const one = page.getByRole('dialog', { name: /^BUG-\d+$/ });
  await expect(one.getByText('The clip reaches 90% and then fails.')).toBeVisible();
  await expect(one.getByRole('img', { name: 'canvas.png' })).toBeVisible();
  if (SHOTS) await one.screenshot({ path: `${SHOTS}/console-report.png` });
});
