// Starts a studio of its own (React build, new database) before the tests, makes the accounts they sign in as, and
// stops it after. No model provider is set up (Studio_automation was removed on 2026-12-19): a test that makes a job
// waits for a fake of the next model provider.

import { mkdirSync, writeFileSync } from 'node:fs';
import { client, startStudio } from '../support/studio.mjs';
import { PORT_BASE } from '../../playwright.config';
import { ACCOUNTS } from './accounts';

export default async function globalSetup() {
  const studio = await startStudio({ port: PORT_BASE + 181, consolePort: PORT_BASE + 190 });
  // The throwaway database's address, for a test that must set up a row no route makes (db.ts); never printed.
  process.env.E2E_DATABASE_URL = studio.database;
  const teams: string[] = [];
  for (const account of [ACCOUNTS.admin, ACCOUNTS.user]) {
    const browser = client(studio.base);
    const made = await browser.call('/api/auth/register', { method: 'POST', json: account });
    if (made.status !== 200) throw new Error(`Could not make ${account.email}: ${JSON.stringify(made.data)}`);
    // Since organizations (migration 0039) projects and paid work are made only in one: each account has its own.
    const team = await browser.call('/api/orgs', { method: 'POST', json: { name: `${account.name}'s team` } });
    if (team.status !== 200) throw new Error(`Could not make the organization of ${account.email}`);
    teams.push((team.data as { ref: string }).ref);
  }
  // Since Task 5 credits belong to organizations and a new one starts at 0: the admin adds them in the console.
  const desk = client(studio.console);
  const signedIn = await desk.call('/api/console/login', {
    method: 'POST',
    json: { email: ACCOUNTS.admin.email, password: ACCOUNTS.admin.password },
  });
  if (signedIn.status !== 200) throw new Error(`Could not sign in to the console: ${JSON.stringify(signedIn.data)}`);
  for (const ref of teams) {
    const added = await desk.call(`/api/admin/organizations/${ref}/credits`, {
      method: 'POST',
      json: { amount: 100000, note: 'Tests' },
    });
    if (added.status !== 200) throw new Error(`Could not add credits to ${ref}: ${JSON.stringify(added.data)}`);
  }
  return async () => {
    // What the studio printed (its tracebacks among it), for a test that failed: test-results/studio.log.
    mkdirSync('test-results', { recursive: true });
    writeFileSync('test-results/studio.log', studio.log());
    studio.stop();
  };
}
