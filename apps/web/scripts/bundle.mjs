// The size of the build: what a page loads before it can run (its first-load JavaScript and styles: the entry script
// and every file its page names, as the browser fetches them) and the files loaded later, when needed (the canvas,
// the agent). The landing is part of the studio's first load: its styles' order in the one stylesheet decides
// which rule wins, and a file of its own would load them after the rest. With --check it fails when a size kept in
// bundle-budget.json has grown more than 10% past it: the studio's first-load JavaScript (minified bytes) and, since
// Task 45, the console's first-load JavaScript, the canvas page and the agent (gzip, as sent); a size with no number
// kept is only shown, and a size kept whose file this build does not have fails. With --save it keeps the sizes of
// this build there.
//
//   node scripts/bundle.mjs [--check] [--save] [--budget=file] [dist folder]      (after npm run build; the build runs --check itself)
import { existsSync, readFileSync, readdirSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { gzipSync } from 'node:zlib';

const here = dirname(fileURLToPath(import.meta.url));
const args = process.argv.slice(2);
const dist = args.find((a) => !a.startsWith('--')) || join(here, '..', 'dist');
// --budget=<file>: another budget file (the script's own test); bundle-budget.json beside the package otherwise
const BUDGET = args.find((a) => a.startsWith('--budget='))?.slice(9) || join(here, '..', 'bundle-budget.json');
const GROWTH = 1.1; // how much the first-load JavaScript may grow past the size kept

const sizeOf = (file) => {
  const data = readFileSync(file);
  return { bytes: data.length, gzip: gzipSync(data, { level: 9 }).length };
};
const sum = (rows) =>
  rows.reduce((t, r) => ({ bytes: t.bytes + r.bytes, gzip: t.gzip + r.gzip }), { bytes: 0, gzip: 0 });

/** What the site's page makes the browser fetch before it runs: its module script, the modules it preloads, the styles. */
function firstLoad(site, page) {
  const html = readFileSync(join(dist, site, page), 'utf8');
  const files = (pattern) => [...html.matchAll(pattern)].map((m) => join(dist, site, m[1]));
  const js = [
    ...files(/<script type="module"[^>]*src="([^"]+)"/g),
    ...files(/<link rel="modulepreload"[^>]*href="([^"]+)"/g),
  ];
  const css = files(/<link rel="stylesheet"[^>]*href="([^"]+)"/g);
  return { js: sum(js.map(sizeOf)), css: sum(css.map(sizeOf)), files: js.length + css.length };
}

/** The landing's real takes and stills (src/common/landing/takes): loaded as the page shows them, never compressed. */
function takes(site) {
  const folder = join(dist, site, '_app');
  const found = readdirSync(folder).filter((f) => /.(mp4|webp)$/.test(f));
  const bytes = found.reduce((n, f) => n + readFileSync(join(folder, f)).length, 0);
  return { bytes, gzip: bytes };
}

/** A file loaded when needed, found by the start of its name (Vite names a chunk after its module). */
function chunk(site, start) {
  const folder = join(dist, site, '_app');
  const found = readdirSync(folder).filter((f) => f.startsWith(start + '-') && f.endsWith('.js'));
  return found.length ? sum(found.map((f) => sizeOf(join(folder, f)))) : null;
}

const kb = (n) => (n / 1024).toFixed(1) + ' kB';
const report = {
  'studio: first load, JavaScript': firstLoad('studio', 'studio.html').js,
  'studio: first load, styles': firstLoad('studio', 'studio.html').css,
  'console: first load, JavaScript': existsSync(join(dist, 'console')) ? firstLoad('console', 'console.html').js : null,
  'canvas page': chunk('studio', 'CanvasPage'),
  'agent (with the canvas)': chunk('studio', 'AgentTabs'),
  'landing takes (videos, posters, stills)': takes('studio'),
};
console.log('Bundle sizes (minified; gzip as sent)');
for (const [name, size] of Object.entries(report))
  console.log(
    `  ${name.padEnd(44)} ${size ? `${kb(size.bytes).padStart(10)}  ${kb(size.gzip).padStart(9)} gzip` : '—'}`,
  );

// The sizes kept in bundle-budget.json: its key, what it is, and this build's number (null when this build has none).
const BUDGETS = [
  ['studio_first_load_js', "The studio's first-load JavaScript", report['studio: first load, JavaScript'].bytes],
  [
    'console_first_load_js_gzip',
    "The console's first-load JavaScript (gzip, as sent)",
    report['console: first load, JavaScript']?.gzip ?? null,
  ],
  ['canvas_page_gzip', 'The canvas page (gzip, as sent)', report['canvas page']?.gzip ?? null],
  ['agent_gzip', 'The agent (gzip, as sent)', report['agent (with the canvas)']?.gzip ?? null],
];

if (args.includes('--save')) {
  const keep = Object.fromEntries(BUDGETS.filter(([, , size]) => size != null).map(([key, , size]) => [key, size]));
  writeFileSync(BUDGET, JSON.stringify(keep, null, 2) + '\n');
  for (const [key, what, size] of BUDGETS) if (size != null) console.log(`Kept ${kb(size)} as ${key} (${what}).`);
}
if (args.includes('--check')) {
  const kept = JSON.parse(readFileSync(BUDGET, 'utf8'));
  let over = false;
  for (const [key, what, size] of BUDGETS) {
    if (kept[key] == null) continue; // nothing kept for it yet: only shown
    if (size == null) {
      // a size is kept for it, and this build has no such file: renamed or gone, never let through unmeasured
      over = true;
      console.error(`${what} has a budget (${key} in bundle-budget.json) but this build has no file for it.`);
      continue;
    }
    const most = Math.round(kept[key] * GROWTH);
    if (size > most) {
      over = true;
      console.error(
        `${what} is ${kb(size)}, more than ${kb(most)} (${kb(kept[key])} kept in bundle-budget.json as ${key}, ` +
          '+ 10%). Load the new code when it is needed (a lazy import), or, if the growth is meant, keep the new ' +
          'sizes: node scripts/bundle.mjs --save',
      );
    } else console.log(`${what} within its budget: ${kb(size)} of at most ${kb(most)}.`);
  }
  if (over) process.exit(1);
}
