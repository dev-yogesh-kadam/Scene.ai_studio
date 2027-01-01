// Task 62: what a rendered motion page shows at some moments, measured in HyperFrames' own Chrome. Run by
// motion_check.measure on the staged project after its render (free, no model). The project is served from 127.0.0.1
// with HyperFrames' runtime put in its index.html (as HyperFrames does when it renders), seeked to each moment, and
// for each moment it writes two pictures (as drawn, and with every letter made see-through: the ground under the
// words) and gives back each visible line of words (its box, its size, how see-through it is) and each picture, clip
// or file that did not load. It reaches nothing but its own server.
// usage: node motion_probe.mjs <motion/package.json> <chrome> <project dir> <runtime.js> <out dir> <width> <height> <times,...>
// prints {"ok", "times": [{"at", "lines": [...], "shot", "ground"}], "media": [...], "said"?}
import { createRequire } from 'node:module';
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';

const [packageJson, chrome, dir, runtime, out, w, h, timesText] = process.argv.slice(2);
const width = Number(w);
const height = Number(h);
const times = String(timesText || '0').split(',').map(Number).filter((t) => Number.isFinite(t) && t >= 0);
const puppeteer = createRequire(packageJson)('puppeteer-core');
const RUNTIME = '/__scene_probe_runtime.js';
const missing = new Set();
const root = path.resolve(dir);

const server = http.createServer((q, r) => {
  let asked;
  try {
    asked = decodeURIComponent(String(q.url || '/').split('?')[0].split('#')[0]);
  } catch {
    r.statusCode = 400;
    r.end();
    return;
  }
  if (asked === RUNTIME) {
    r.setHeader('content-type', 'text/javascript');
    r.end(fs.readFileSync(runtime));
    return;
  }
  const file = path.resolve(root, '.' + (asked === '/' ? '/index.html' : asked));
  if (!file.startsWith(root + path.sep) && file !== root) {
    r.statusCode = 403;
    r.end();
    return;
  }
  let body;
  try {
    body = fs.readFileSync(file);
  } catch {
    if (!/favicon\.ico$/i.test(asked)) missing.add(asked.replace(/^\//, ''));
    r.statusCode = 404;
    r.end();
    return;
  }
  const ext = path.extname(file).toLowerCase();
  const types = { '.html': 'text/html', '.js': 'text/javascript', '.mjs': 'text/javascript', '.css': 'text/css',
    '.svg': 'image/svg+xml', '.json': 'application/json', '.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg',
    '.webp': 'image/webp', '.gif': 'image/gif', '.mp4': 'video/mp4', '.webm': 'video/webm', '.woff2': 'font/woff2',
    '.woff': 'font/woff', '.ttf': 'font/ttf', '.otf': 'font/otf', '.mp3': 'audio/mpeg', '.wav': 'audio/wav', '.m4a': 'audio/mp4' };
  r.setHeader('content-type', types[ext] || 'application/octet-stream');
  if (ext === '.html' && path.relative(root, file) === 'index.html') {
    const text = body.toString('utf8');
    const tag = '<script src="' + RUNTIME + '"></script>';
    body = /<\/body>/i.test(text) ? text.replace(/<\/body>/i, tag + '</body>') : text + tag;
  }
  r.end(body);
});
await new Promise((ok) => server.listen(0, '127.0.0.1', ok));

let browser;
try {
  browser = await puppeteer.launch({ executablePath: chrome, headless: 'shell',
    args: ['--no-sandbox', '--mute-audio', '--autoplay-policy=no-user-gesture-required'] });
  const page = await browser.newPage();
  await page.setViewport({ width, height, deviceScaleFactor: 1 });
  const own = 'http://127.0.0.1:' + server.address().port + '/';
  await page.setRequestInterception(true);
  page.on('request', (request) => {   // nothing but its own server, nor a page that navigates elsewhere
    const url = request.url();
    if (url.startsWith(own) || url.startsWith('data:') || url.startsWith('blob:')) request.continue();
    else request.abort();
  });
  await page.goto(own, { waitUntil: 'load', timeout: 45000 });
  await page.waitForFunction(() => window.__playerReady && window.__player && typeof window.__player.seek === 'function', { timeout: 20000 });
  await page.evaluate(() => document.fonts && document.fonts.ready);
  const found = [];
  for (const at of times) {
    const seen = await page.evaluate(async (at) => {
      window.__player.seek(at);
      if (typeof window.__hfWaitForSeekCompletion === 'function') {
        try { await window.__hfWaitForSeekCompletion(); } catch { /* the seek's own wait is best effort */ }
      }
      await new Promise((ok) => requestAnimationFrame(() => requestAnimationFrame(ok)));
      const stage = document.querySelector('[data-composition-id][data-root="true"]') || document.querySelector('[data-composition-id]') || document.body;
      const origin = stage.getBoundingClientRect();
      const lines = [];
      const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
      for (let node = walker.nextNode(); node; node = walker.nextNode()) {
        const text = node.textContent.replace(/\s+/g, ' ').trim();
        const el = node.parentElement;
        if (!text || !el || el.closest('script,style,noscript,template,title,defs')) continue;
        let opacity = 1;
        let hidden = false;
        for (let e = el; e; e = e.parentElement) {
          const s = getComputedStyle(e);
          if (s.display === 'none' || s.visibility === 'hidden') { hidden = true; break; }
          opacity *= Number(s.opacity);
        }
        if (hidden || opacity < 0.1) continue;
        const style = getComputedStyle(el);
        const box = el.getBoundingClientRect();
        const scale = el.offsetHeight > 0 ? box.height / el.offsetHeight : 1;
        const range = document.createRange();
        range.selectNodeContents(node);
        const rows = [];
        for (const r of range.getClientRects()) {
          if (r.width < 1 || r.height < 1) continue;
          const row = rows.find((x) => Math.abs(x.top - r.top) < 2);
          if (row) {
            row.left = Math.min(row.left, r.left); row.right = Math.max(row.right, r.right);
            row.bottom = Math.max(row.bottom, r.bottom);
          } else rows.push({ left: r.left, right: r.right, top: r.top, bottom: r.bottom });
        }
        for (const r of rows) {
          lines.push({ text: text.slice(0, 80), x: r.left - origin.left, y: r.top - origin.top, w: r.right - r.left,
            h: r.bottom - r.top, size: parseFloat(style.fontSize) * (scale || 1), opacity: Math.round(opacity * 100) / 100 });
        }
      }
      const media = [];
      for (const img of document.querySelectorAll('img')) {
        if (img.getAttribute('src') && (!img.complete || img.naturalWidth === 0)) media.push(img.getAttribute('src'));
      }
      for (const v of document.querySelectorAll('video,audio')) {
        if ((v.getAttribute('src') || v.querySelector('source')) && (v.error || v.networkState === 3)) {
          media.push(v.getAttribute('src') || (v.querySelector('source') || {}).src || v.tagName.toLowerCase());
        }
      }
      return { lines, media, x: origin.left, y: origin.top };
    }, at);
    const name = 'at-' + at.toFixed(3);
    const clip = { x: Math.max(0, seen.x), y: Math.max(0, seen.y), width, height };
    const shot = path.join(out, name + '.png');
    await page.screenshot({ path: shot, clip });
    const hide = await page.addStyleTag({ content: '*{color:transparent!important;-webkit-text-fill-color:transparent!important;' +
      'text-shadow:none!important;-webkit-text-stroke:0!important;caret-color:transparent!important}' });
    const ground = path.join(out, name + '-ground.png');
    await page.screenshot({ path: ground, clip });
    await hide.evaluate((el) => el.remove());
    found.push({ at, lines: seen.lines, media: seen.media, shot, ground });
  }
  const media = [...new Set([...found.flatMap((f) => f.media), ...missing])];
  console.log(JSON.stringify({ ok: true, times: found.map(({ media: _m, ...rest }) => rest), media }));
} catch (error) {
  console.log(JSON.stringify({ ok: false, said: String(error && error.message ? error.message : error).slice(0, 300) }));
} finally {
  if (browser) await browser.close();
  server.close();
}
