// Starts a studio of its own (React build, new database) before the tests, makes the accounts they sign in as, and
// stops it after. Its models are the tests' fake model provider's (backend/tests/fake_studio.py, Task 44): a test that
// makes a job (makeImage, seedCanvas) has it made in a second, charged as a paid model is.

import { mkdirSync, writeFileSync } from 'node:fs';
import { client, startStudio } from '../support/studio.mjs';
import { PORT_BASE } from '../../playwright.config';
import { ACCOUNTS } from './accounts';

export default async function globalSetup() {
  const studio = await startStudio({ port: PORT_BASE + 181, consolePort: PORT_BASE + 190, fake: { seconds: 1 } });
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
    // A new organization starts on ComfyUI models only (Task 34); the fake provider's models are paid API models, so
    // the accounts' own organizations may use every model (a test about the choice makes an organization of its own).
    const models = await desk.call(`/api/admin/organizations/${ref}/models`, { method: 'PUT', json: { source: 'both' } });
    if (models.status !== 200) throw new Error(`Could not open every model to ${ref}: ${JSON.stringify(models.data)}`);
  }
  return async () => {
    // What the studio printed (its tracebacks among it), for a test that failed: test-results/studio.log.
    mkdirSync('test-results', { recursive: true });
    writeFileSync('test-results/studio.log', studio.log());
    studio.stop();
  };
}
