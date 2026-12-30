// Starts a studio of its own for the smoke and end-to-end tests: this working tree's backend, with a throwaway
// PostgreSQL database of its own (scripts/testdb.py makes it beside SCENE_TEST_DATABASE_URL's; stop() drops it), a
// folder of its own and ports of its own. Never a real provider, never anyone's real data.
//
// `fake` (Task 44): the studio is started by backend/tests/fake_studio.py instead of `python -m scene`: the same
// studio, with the tests' fake model provider (backend/tests/fake_models.py, studio_models.py's models: pictures,
// videos, sounds) added in-process. It refuses any database scripts/testdb.py did not make. `fake` is the fake's
// control (seconds, fail_share, silent, lose_share, prices: see fake_studio.py); `studio.control({...})` changes it
// while the studio runs. Without `fake` the studio has no model provider.

import { spawn, spawnSync } from 'node:child_process';
import { cpSync, mkdirSync, mkdtempSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

export const REPO = resolve(dirname(fileURLToPath(import.meta.url)), '../../../..');

const PYTHON =
  process.platform === 'win32' ? join(REPO, '.venv', 'Scripts', 'python.exe') : join(REPO, '.venv', 'bin', 'python');

// Test studios' ports start at SCENE_TEST_PORT_BASE (default 8100), so runs side by side (one per worktree) each get
// their own: the smoke test uses base+81 (studio), +90 (console); Playwright +181, +190.
export const PORT_BASE = Number(process.env.SCENE_TEST_PORT_BASE || 8100);

/**
 * Start the studio. Resolves when it answers. `stop()` ends it.
 * @param {{port?: number, consolePort?: number, dir?: string, config?: object, fake?: object | boolean}} options
 *   `config`: settings of this test's own on top (a short idle_minutes, idle-signout.spec.ts). `fake`: start it with
 *   the tests' fake model provider (true, or its control values).
 */
export async function startStudio({
  port = PORT_BASE + 81,
  consolePort = PORT_BASE + 90,
  dir,
  config: extra = {},
  fake = false,
} = {}) {
  const home = dir || mkdtempSync(join(tmpdir(), 'scene-smoke-'));
  const database = testDatabase('create');
  mkdirSync(home, { recursive: true });
  // A copy of the studio's skills of its own: a skill published in a test is written there, never into the real folder.
  const skillsDir = join(home, 'skills');
  cpSync(join(REPO, 'backend', 'scene', 'skills'), skillsDir, { recursive: true });
  const config = join(home, 'config.json');
  writeFileSync(
    config,
    JSON.stringify(
      {
        host: '127.0.0.1',
        port,
        console_host: '127.0.0.1',
        console_port: consolePort,
        storage_dir: join(home, 'storage'),
        secret_key_file: join(home, 'secret.key'),
        skills_dir: skillsDir,
        database_url: database,
        database_owner_url: '',
        backup_keep: 0,
        signups_per_day: 0,
        // Sign-up is closed on a fresh installation; the tests make several accounts. No account gets credits (Task 5):
        // the tests' organizations are given credits by the admin, in the console (global-setup.ts, the smoke test).
        allow_signup: true,
        // Claude by an API key (none): a studio open to several users. Claude on this PC, the default, is a personal
        // subscription (sign-up closed, the agent for admins), and would reach the real `claude` of this PC.
        claude_connection: 'api_key',
        // The agent's models as Task 17 (26 Dec 2026) set them, so the modes Lite, Pro and Ultra are offered here
        // whatever this tree's config.py default is: full ids, no Fable, Pro's model first.
        claude_models:
          'claude-opus-5-5, claude-opus-5-6, claude-sonnet-5-5, haiku, claude-haiku-4-5, claude-sonnet-5, claude-opus-5, claude-opus-4-8, claude-opus-4-7, claude-opus-4-6',
        agent_model: 'claude-opus-5-5',
        // a build of its own (E2E_WEB_DIST), so a test run never builds into the folder the live studio serves
        ...(process.env.E2E_WEB_DIST ? { web_dist_dir: process.env.E2E_WEB_DIST } : {}),
        ...extra,
      },
      null,
      2,
    ),
  );
  // Only this config: none of the SCENE_* settings of whoever runs the tests.
  const env = Object.fromEntries(Object.entries(process.env).filter(([k]) => !k.startsWith('SCENE_')));
  env.SCENE_CONFIG = config;
  env.PYTHONUNBUFFERED = '1';
  const controlFile = join(home, 'fake-control.json');
  const control = (values) => writeFileSync(controlFile, JSON.stringify(values || {}));
  if (fake) control(fake === true ? {} : fake);
  const args = fake ? [join('tests', 'fake_studio.py'), '--control', controlFile] : ['-m', 'scene'];
  const server = spawn(PYTHON, args, { cwd: join(REPO, 'backend'), env, stdio: ['ignore', 'pipe', 'pipe'] });
  let log = '';
  server.stdout.on('data', (d) => (log += d));
  server.stderr.on('data', (d) => (log += d));
  const stop = () => {
    stopProcess(server);
    testDatabase('drop', database);
  };

  const base = `http://127.0.0.1:${port}`;
  const started = Date.now();
  for (;;) {
    if (server.exitCode !== null) {
      testDatabase('drop', database);
      throw new Error(`The studio stopped while starting:\n${log}`);
    }
    try {
      const answer = await fetch(`${base}/api/auth/state`);
      if (answer.ok) break;
    } catch {
      // not listening yet
    }
    if (Date.now() - started > 90_000) {
      stop();
      throw new Error(`The studio did not answer within 90 s:\n${log}`);
    }
    await new Promise((r) => setTimeout(r, 500));
  }
  return {
    base,
    console: `http://127.0.0.1:${consolePort}`,
    home,
    database,
    log: () => log,
    stop,
    /** The fake provider's control, replaced whole (fake studios only). */
    control,
  };
}

/** Make (`create`: returns its address) or drop a throwaway database, with scripts/testdb.py. */
function testDatabase(command, address) {
  const done = spawnSync(PYTHON, [join(REPO, 'scripts', 'testdb.py'), command, ...(address ? [address] : [])], {
    encoding: 'utf8',
  });
  if (done.status !== 0) throw new Error(`scripts/testdb.py ${command} failed:\n${done.stderr || done.stdout}`);
  return done.stdout.trim();
}

function stopProcess(child) {
  if (child.exitCode !== null) return;
  if (process.platform === 'win32') spawnSync('taskkill', ['/PID', String(child.pid), '/T', '/F'], { stdio: 'ignore' });
  else child.kill('SIGTERM');
}

/** A tiny browser: keeps the session cookie, sends JSON, and says it is the same site, as the studio's pages do. */
export function client(base) {
  const cookies = new Map();
  async function call(path, { method = 'GET', json, body, headers = {} } = {}) {
    const sent = { ...headers, 'Sec-Fetch-Site': 'same-origin' };
    if (cookies.size) sent.Cookie = [...cookies].map(([k, v]) => `${k}=${v}`).join('; ');
    if (json !== undefined) {
      sent['Content-Type'] = 'application/json';
      body = JSON.stringify(json);
    }
    const response = await fetch(base + path, { method, body, headers: sent, redirect: 'manual' });
    for (const line of response.headers.getSetCookie()) {
      const [pair] = line.split(';');
      const cut = pair.indexOf('=');
      const name = pair.slice(0, cut).trim();
      const value = pair.slice(cut + 1).trim();
      if (value && !/max-age=0|expires=thu, 01 jan 1970/i.test(line)) cookies.set(name, value);
      else cookies.delete(name);
    }
    const type = response.headers.get('content-type') || '';
    const data = type.includes('json') ? await response.json() : await response.text();
    return { status: response.status, data, headers: response.headers };
  }
  return { call, cookies };
}
