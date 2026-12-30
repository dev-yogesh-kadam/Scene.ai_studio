// The build's budgets (bundle.mjs --check), on made-up builds: within, over, and a budget whose file the build lacks.
//   node --test scripts/bundle.test.mjs
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

const script = join(dirname(fileURLToPath(import.meta.url)), 'bundle.mjs');

/** A build with a studio, a console of `consoleBytes` and, unless `noAgent`, the agent's file. */
function build(consoleBytes, noAgent = false) {
  const dist = mkdtempSync(join(tmpdir(), 'bundle-'));
  for (const site of ['studio', 'console']) mkdirSync(join(dist, site, '_app'), { recursive: true });
  writeFileSync(join(dist, 'studio', 'studio.html'), '<script type="module" src="_app/s.js"></script>');
  writeFileSync(join(dist, 'console', 'console.html'), '<script type="module" src="_app/c.js"></script>');
  writeFileSync(join(dist, 'studio', '_app', 's.js'), 'x');
  // not compressible: its gzip size is about its size
  let text = '';
  for (let n = 0; text.length < consoleBytes; n++) text += Math.random().toString(36).slice(2);
  writeFileSync(join(dist, 'console', '_app', 'c.js'), text);
  writeFileSync(join(dist, 'studio', '_app', 'CanvasPage-a.js'), 'y');
  if (!noAgent) writeFileSync(join(dist, 'studio', '_app', 'AgentTabs-a.js'), 'z');
  const budget = join(dist, 'budget.json');
  writeFileSync(
    budget,
    JSON.stringify({
      studio_first_load_js: 1000,
      console_first_load_js_gzip: 20000,
      canvas_page_gzip: 1000,
      agent_gzip: 1000,
    }),
  );
  return { dist, budget };
}

const check = ({ dist, budget }) =>
  spawnSync(process.execPath, [script, '--check', '--budget=' + budget, dist], { encoding: 'utf8' });

test('a build within every budget passes', () => {
  const made = build(1000);
  const done = check(made);
  rmSync(made.dist, { recursive: true, force: true });
  assert.equal(done.status, 0, done.stderr);
});

test("a console over its budget's 10 % fails", () => {
  const made = build(40000);
  const done = check(made);
  rmSync(made.dist, { recursive: true, force: true });
  assert.equal(done.status, 1);
  assert.match(done.stderr, /console's first-load JavaScript/);
});

test('a budget whose file this build does not have fails, never skipped', () => {
  const made = build(1000, true);
  const done = check(made);
  rmSync(made.dist, { recursive: true, force: true });
  assert.equal(done.status, 1);
  assert.match(done.stderr, /agent_gzip .* has no file/);
});
