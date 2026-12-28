// Whether Chrome finds a WebGPU device on the graphics card here, launched as HyperFrames launches it for a WebGPU item
// (--browser-gpu: ANGLE on D3D11, WebGPU on). Run by motion.gpu_ready with HyperFrames' own pinned Chrome; the page is
// served from 127.0.0.1 (WebGPU exists only in a secure context) and reaches nothing else.
// usage: node gpu_probe.mjs <motion/package.json> <chrome>   prints {"ok", "adapter"?, "said"?}
import { createRequire } from 'node:module';
import http from 'node:http';

const [packageJson, chrome] = process.argv.slice(2);
const puppeteer = createRequire(packageJson)('puppeteer-core');
const server = http.createServer((q, r) => {
  r.setHeader('content-type', 'text/html');
  r.end('<p>probe</p>');
});
await new Promise((ok) => server.listen(0, '127.0.0.1', ok));
let browser;
try {
  browser = await puppeteer.launch({
    executablePath: chrome,
    headless: 'shell',
    args: ['--no-sandbox', '--use-gl=angle', '--use-angle=d3d11', '--enable-gpu-rasterization', '--ignore-gpu-blocklist',
      '--enable-unsafe-webgpu', '--disable-dawn-features=use_dxc'],
  });
  const page = await browser.newPage();
  await page.goto('http://127.0.0.1:' + server.address().port + '/');
  const found = await page.evaluate(async () => {
    if (!navigator.gpu) return { ok: false, said: 'no navigator.gpu' };
    const adapter = await navigator.gpu.requestAdapter({ powerPreference: 'high-performance' });
    if (!adapter) return { ok: false, said: 'no WebGPU adapter' };
    const info = adapter.info || {};
    return { ok: true, adapter: [info.vendor, info.architecture].filter(Boolean).join(' ') };
  });
  console.log(JSON.stringify(found));
} catch (error) {
  console.log(JSON.stringify({ ok: false, said: String(error && error.message ? error.message : error).slice(0, 200) }));
} finally {
  if (browser) await browser.close();
  server.close();
}
