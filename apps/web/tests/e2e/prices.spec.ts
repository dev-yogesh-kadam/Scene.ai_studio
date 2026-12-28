// Task 9: prices that cover their real cost, in the console. The previews are opened and cancelled: nothing is
// repriced here, so the other specs keep the prices they expect (the server side is backend/tests/test_task9_prices.py).

import { expect, test, type Page } from '@playwright/test';
import { CONSOLE } from '../../playwright.config';
import { ACCOUNTS } from './accounts';

async function open(page: Page, section: string) {
  const { email, password } = ACCOUNTS.admin;
  const answer = await page.request.post(CONSOLE + '/api/console/login', { data: { email, password } });
  expect(answer.ok()).toBe(true);
  await page.goto(`${CONSOLE}/${section}`);
}

const main = (page: Page) => page.getByRole('main');

test('Pricing: the landed dollar, the markups, and both previews change nothing until confirmed', async ({ page }) => {
  await open(page, 'pricing');
  await expect(main(page).getByText('before GST', { exact: true })).toBeVisible();
  await expect(main(page).getByText('Landed dollar: rupees per US dollar (₹)')).toBeVisible();
  for (const label of [
    'Markup for paid models (×)',
    "Markup for the agent's tokens (×)",
    'Least markup a paid model may have (×)',
  ])
    await expect(main(page).getByText(label, { exact: true })).toBeVisible();

  const reprice = page.getByTestId('reprice-card');
  await reprice.getByRole('button', { name: 'Reprice paid models' }).click();
  await expect(reprice.getByRole('columnheader', { name: 'Our cost' })).toBeVisible();
  await expect(reprice.getByRole('checkbox', { name: 'Reprice Seedance 2.6', exact: true })).toBeVisible();
  await expect(reprice.getByRole('button', { name: /^Confirm the new prices of \d+ models$/ })).toBeVisible();
  await reprice.getByRole('button', { name: 'Cancel' }).click();
  await expect(reprice.getByRole('columnheader', { name: 'Our cost' })).toBeHidden();

  const h3 = page.getByTestId('h3-card');
  await h3.getByRole('button', { name: 'Apply suggested H3 prices' }).click();
  await expect(h3.getByRole('row', { name: /720p high 10 s/ })).toContainText('60 cr');
  await h3.getByRole('button', { name: 'Cancel' }).click();
  await expect(h3.getByRole('button', { name: 'Apply suggested H3 prices' })).toBeVisible();
});

test('Economics: profit after every real cost, and old credits as history', async ({ page }) => {
  await open(page, 'economics');
  await expect(main(page).getByText('Profit', { exact: true }).first()).toBeVisible();
  await expect(main(page).getByText('Paid providers and tokens')).toBeVisible();
  await expect(page.getByTestId('old-credits')).toContainText('Old personal (welcome) credits spent');
});
