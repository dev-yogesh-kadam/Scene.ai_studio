// The smoke test run at every stop of the React migration, over HTTP only, against a studio of its own
// (support/studio.mjs): sign in, Home, Canvas, the model list, and the admin console on its own port with none of its
// files on the studio's. (No model provider: no job is made.)
//
//   node apps/web/tests/smoke/smoke.mjs                 the web app's build (build apps/web first)
//
// The accounts are made in the throwaway database: smoke-admin@local.test (the first account is the admin) and
// smoke-test@local.test (a user, which the test signs in as).

import { client, startStudio } from '../support/studio.mjs';

const PASSWORD = 'Smoke-test-2026-pass';

const results = [];
function check(name, ok, detail = '') {
  results.push({ name, ok: !!ok, detail });
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${detail ? `  (${detail})` : ''}`);
}

let studio = null;
try {
  studio = await startStudio();
  console.log(`studio ${studio.base}, console ${studio.console}, data in ${studio.home}`);
  await run(studio);
} catch (error) {
  check('the smoke test ran to the end', false, error.stack || String(error));
  if (studio) console.log(studio.log().slice(-4000));
} finally {
  studio?.stop();
}
const failed = results.filter((r) => !r.ok);
console.log(`\n${results.length - failed.length} passed, ${failed.length} failed`);
process.exit(failed.length ? 1 : 0);

async function run(studio) {
  const admin = client(studio.base);
  const made = await admin.call('/api/auth/register', {
    method: 'POST',
    json: { email: 'smoke-admin@local.test', name: 'Smoke admin', password: PASSWORD },
  });
  check(
    'the first account (the admin) is made',
    made.status === 200 && made.data.role === 'admin',
    `status ${made.status}`,
  );
  await admin.call('/api/auth/logout', { method: 'POST' });

  const anyone = client(studio.base);
  const user = await anyone.call('/api/auth/register', {
    method: 'POST',
    json: { email: 'smoke-test@local.test', name: 'Smoke test', password: PASSWORD },
  });
  check(
    'smoke-test@local.test is made as a user, not an admin',
    user.status === 200 && user.data.role === 'user',
    `role ${user.data.role}`,
  );
  await anyone.call('/api/auth/logout', { method: 'POST' });

  // Sign in
  const me = client(studio.base);
  const signinPage = await me.call('/signin');
  check('the sign-in page loads', signinPage.status === 200 && pageScript(signinPage.data), scriptOf(signinPage.data));
  const login = await me.call('/api/auth/login', {
    method: 'POST',
    json: { email: 'smoke-test@local.test', password: PASSWORD },
  });
  check('signs in', login.status === 200 && login.data.email === 'smoke-test@local.test', `status ${login.status}`);
  const who = await me.call('/api/auth/me');
  check('the session is kept', who.status === 200 && who.data.email === 'smoke-test@local.test');

  // The page's own scripts load (the build's, named by their content)
  const script = scriptOf(signinPage.data);
  if (script) {
    const file = await me.call(script);
    check("the page's script loads", file.status === 200, script);
  }

  // Home
  const home = await me.call('/home');
  check('Home loads', home.status === 200 && pageScript(home.data));
  for (const path of ['/api/library', '/api/projects', '/api/showcase', '/api/status']) {
    const answer = await me.call(path);
    check(`Home's data: ${path}`, answer.status === 200, `status ${answer.status}`);
  }

  // An organization (since 0039 projects are made only in one), then the canvas of a new project in it
  const org = await me.call('/api/orgs', { method: 'POST', json: { name: 'Smoke test team' } });
  check('an organization is made', org.status === 200 && org.data.ref, `status ${org.status}`);
  const project = await me.call('/api/projects', {
    method: 'POST',
    json: { name: 'Smoke test project', org: org.data.ref },
  });
  check('a project is made', project.status === 200 && project.data.id, `status ${project.status}`);
  const id = project.data.id;
  const ref = project.data.ref;
  const canvas = await me.call(ref ? `/canvas/${ref}` : '/canvas');
  check('Canvas loads', canvas.status === 200 && pageScript(canvas.data), ref ? `/canvas/${ref}` : '/canvas');
  for (const path of [
    `/api/library?all=1&project=${id}`,
    `/api/kit?project=${id}`,
    `/api/boards/canvas?project=${id}`,
    `/api/library/placement?project=${id}`,
  ]) {
    const answer = await me.call(path);
    check(`Canvas's data: ${path.split('?')[0]}`, answer.status === 200, `status ${answer.status}`);
  }

  // The model list answers. No model provider is set up in this studio (Studio_automation was removed on 2026-12-19),
  // so no job is made here: the image job comes back with a fake of the next model provider.
  const listed = await me.call('/api/workflows');
  check('the model list answers', listed.status === 200, `status ${listed.status}`);

  // The admin console: its sign-in page on its own port, none of its files on the studio's
  const outside = client(studio.console);
  const consolePage = await outside.call('/signin');
  check(
    'the console sign-in page loads on its own port',
    consolePage.status === 200 && pageScript(consolePage.data),
    scriptOf(consolePage.data),
  );
  const consoleScript = scriptOf(consolePage.data);
  if (consoleScript) {
    const file = await outside.call(consoleScript);
    check("the console's script loads on its port", file.status === 200, consoleScript);
  }
  const studioSide = client(studio.base);
  const probes = [
    '/console.html',
    '/assets/js/console/main.js',
    '/v/1/assets/js/console/main.js',
    '/ASSETS/JS/CONSOLE/main.js',
    '/assets/js//console/main.js',
  ];
  for (const path of [...probes, ...consoleFiles(consolePage.data)]) {
    const answer = await studioSide.call(path);
    check(`console file is 404 on the studio's port: ${path}`, answer.status === 404, `status ${answer.status}`);
  }
}

// The page's own script: /_app/studio-<hash>.js.
function scriptOf(html) {
  if (typeof html !== 'string') return '';
  const found = html.match(/<script type="module"[^>]*src="([^"]+)"/);
  return found ? found[1] : '';
}

function pageScript(html) {
  return !!scriptOf(html);
}

// The files the console's page names (its script and stylesheet), which the studio's port must not serve.
function consoleFiles(html) {
  if (typeof html !== 'string') return [];
  return [...html.matchAll(/(?:src|href)="(\/[^"]+)"/g)]
    .map((m) => m[1])
    .filter((path) => path.startsWith('/_app/') || path.includes('/console'));
}
