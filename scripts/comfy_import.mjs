// Import the workflows saved in ComfyUI (its user data, workflows/) into backend/comfy_workflows/, in the graph form
// ComfyUI runs (its "Export (API)"), made by ComfyUI's own page so subgraphs, widgets and links come out exactly as
// ComfyUI sends them.
//
//   node scripts/comfy_import.mjs [address] [--only word ...]
//   node scripts/comfy_import.mjs http://192.168.1.38:8188
//   node scripts/comfy_import.mjs --only flux2 h3_all
//
// The address is SCENE_COMFYUI_URL, else http://192.168.1.38:8188. Each workflow is written as
// backend/comfy_workflows/<kind>/<name>.json: {"source", "imported", "nodes", "info"}. A node saved bypassed (a
// reference picture's loader, switched on when the job gives a file) is kept with its mode in "info", as
// comfy/workflows.finalize reads it. Its presets (<name>.studio.json beside it) are written by hand, never here.
// Workflows not in WHERE are skipped and listed: add a line for a new one.
import { chromium } from 'playwright';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const OUT = path.join(ROOT, 'backend', 'comfy_workflows');

// The saved workflow (its path in ComfyUI's workflows/) -> where the studio keeps it (<kind>/<name>).
// Left out: tools/llm_qwen3vl_text_gen (it makes text only), video_other/FreeVideo-All-in-One (its nodes are not
// installed), and the old_downloads copies of audio_minimax_music_3 and utility_seedvr2_3b_int8_upscale_video.
// One workflow per model. The video workflows deleted on Zoro on 22 December 2026 (MAGI-2, LTX, Wan, LatentSync, the
// model router, talking head) are not listed, so they are never imported again; their last copies are in
// C:/Scene/Data/retired_comfy_workflows.
const WHERE = {
  'audio/audio_minimax_music_3.json': 'audio/audio_minimax_music_3',
  'audio/audio_separate_voice.json': 'audio/audio_separate_voice',
  'audio/audio_transcribe.json': 'audio/audio_transcribe',
  'image_text_to_image/image_t2i_flux2_dev.json': 'image/image_t2i_flux2_dev',
  'image_text_to_image/image_t2i_flux2_klein_9b.json': 'image/image_t2i_flux2_klein_9b',
  'image_text_to_image/image_t2i_flux3_klein.json': 'image/image_t2i_flux3_klein',
  'image_text_to_image/image_t2i_hunyuan_image_21.json': 'image/image_t2i_hunyuan_image_21',
  'image_text_to_image/image_t2i_krea2_turbo.json': 'image/image_t2i_krea2_turbo',
  'image_text_to_image/image_t2i_qwen_image_21.json': 'image/image_t2i_qwen_image_21',
  'old_downloads/image_ideogram4_t2i_int8.json': 'image/image_ideogram4_t2i_int8',
  'old_downloads/image_sdxl_simple.json': 'image/image_sdxl_simple',
  'old_downloads/image_z_image_turbo.json': 'image/image_z_image_turbo',
  'video_minimax_h3/h3_all_in_one.json': 'video/h3_all_in_one',
  'upscale/utility_seedvr2_3b_int8_upscale_video.json': 'upscaler/utility_seedvr2_3b_int8_upscale_video',
  // Added 23 December 2026. RelayVSR is one model: the x2 graph is imported, and its 4x choice swaps the subgraph's
  // model and VAE files to the x4 pair (its presets' rules). The x4 save and the Ideogram 4.6 image edit are not
  // imported (the edit comes later, as a mode of Ideogram 4.6).
  'image_minimax_h3_image_t2i.json': 'image/image_minimax_h3_image_t2i',
  'image_ideogram_4_6_text_to_image.json': 'image/image_ideogram_4_6_text_to_image',
  'utility_relayvsr_video_x2_upscale.json': 'upscaler/utility_relayvsr_video_upscale',
  // Added 24 December 2026: FastH3 (FastVideo's 8-step H3), saved on Zoro as video_fastvideo_fasth3_i2v.
  'video_fastvideo_fasth3_i2v.json': 'video/video_fasth3_i2v',
  // Added 24 December 2026: Pika H3 Flex (Pika's LoRA on H3's first-last-frame model), saved as video_pika_h3_flex_t2v.
  'video_pika_h3_flex_t2v.json': 'video/video_pika_h3_flex',
};

const args = process.argv.slice(2);
const at = args.indexOf('--only');
const only = at >= 0 ? args.slice(at + 1) : [];
const base = ((at >= 0 ? args.slice(0, at) : args)[0] || process.env.SCENE_COMFYUI_URL || 'http://192.168.1.38:8188').replace(/\/+$/, '');

async function json(url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`${url}: ${r.status}`);
  return r.json();
}

const names = await json(`${base}/api/userdata?dir=workflows&recurse=true&split=false&full_info=false`);
// A saved workflow's links name their slots by number; a node whose inputs changed since it was saved (new ones put in
// the middle) has its inputs in the new order while its links keep the old numbers, and ComfyUI's page then connects
// them to the wrong inputs. Each link's numbers are set again from the input (and output) that holds it, by name.
function fixSlots(graph) {
  const nodes = new Map((graph.nodes || []).map((n) => [n.id, n]));
  const fixed = [];
  for (const link of graph.links || []) {
    const isArray = Array.isArray(link);
    const id = isArray ? link[0] : link.id;
    const origin = nodes.get(isArray ? link[1] : link.origin_id);
    const target = nodes.get(isArray ? link[3] : link.target_id);
    const inSlot = (target?.inputs || []).findIndex((i) => i.link === id);
    const outSlot = (origin?.outputs || []).findIndex((o) => (o.links || []).includes(id));
    const was = isArray ? [link[2], link[4]] : [link.origin_slot, link.target_slot];
    if (inSlot >= 0 && inSlot !== was[1]) {
      fixed.push(`${target.type} ${target.id}.${target.inputs[inSlot].name}`);
      if (isArray) link[4] = inSlot; else link.target_slot = inSlot;
    }
    if (outSlot >= 0 && outSlot !== was[0]) {
      if (isArray) link[2] = outSlot; else link.origin_slot = outSlot;
    }
  }
  return fixed;
}

const browser = await chromium.launch();
const page = await browser.newPage();
page.on('dialog', (d) => d.dismiss());
await page.goto(base, { waitUntil: 'domcontentloaded' });
await page.waitForFunction(() => window.app && window.app.graph && window.app.graphToPrompt, null, { timeout: 120000 });
await page.waitForTimeout(2000);

let written = 0;
for (const name of names.map((n) => n.replace(/\\/g, '/')).sort()) {
  const target = WHERE[name];
  if (!target) {
    console.log(`skip  ${name} (not in WHERE)`);
    continue;
  }
  if (only.length && !only.some((o) => name.includes(o) || target.includes(o))) continue;
  const saved = await json(`${base}/api/userdata/${encodeURIComponent(`workflows/${name}`)}`);
  const moved = [saved, ...((saved.definitions || {}).subgraphs || [])].flatMap(fixSlots);
  if (moved.length) console.log(`      ${name}: links put back on their inputs by name: ${moved.join(', ')}`);
  try {
    const made = await page.evaluate(async (wf) => {
      const app = window.app;
      await app.loadGraphData(wf, true, true, null);
      await new Promise((r) => setTimeout(r, 300));
      // ComfyUI's page does not always give a node the values it was saved with (it gave H3's newest math nodes other
      // nodes' formulas and its SeedVR2 loaders their defaults): every node's widgets are set again from the save and
      // checked. A node whose widgets changed in number since the save (a new one added) is left as the page made it
      // and named, for a person to check.
      const saved = new Map();
      for (const n of wf.nodes || []) saved.set(`/${n.id}`, n.widgets_values);
      for (const sg of (wf.definitions || {}).subgraphs || []) for (const n of sg.nodes || []) saved.set(`${sg.id}/${n.id}`, n.widgets_values);
      const graphs = [['', app.graph], ...[...(app.graph.subgraphs?.entries?.() || [])]];
      const reset = [], changed = [], wrong = [];
      for (const [gid, graph] of graphs) {
        for (const node of graph.nodes || []) {
          const was = saved.get(`${gid}/${node.id}`);
          if (!Array.isArray(was)) continue;
          // A seed saved with "randomize" (or increment, decrement) is drawn again on load, as it should be: the job sets
          // its own seed anyway, so it is no difference.
          const same = (a, b) => a.length === b.length && a.every((v, i) =>
            JSON.stringify(v) === JSON.stringify(b[i]) || (typeof v === 'number' && ['randomize', 'increment', 'decrement'].includes(b[i + 1])));
          const now = node.serialize().widgets_values || [];
          if (same(now, was)) continue;
          if (now.length !== was.length) { changed.push(`${node.type} ${node.id}`); continue; }
          const kept = (node.widgets || []).filter((w) => w.serialize !== false && w.options?.serialize !== false);
          kept.forEach((w, i) => { if (i < was.length) w.value = was[i]; });
          if (same(node.serialize().widgets_values || [], was)) reset.push(`${node.type} ${node.id}`);
          else wrong.push(`${node.type} ${node.id}`);
        }
      }
      if (wrong.length) throw new Error(`the saved values of ${wrong.join(', ')} could not be set again`);
      // Bypassed nodes (mode 4) are switched on for the export and kept with their mode: the studio leaves them out
      // again unless the job fills them (comfy/workflows.finalize passes links through them as ComfyUI does).
      const info = {};
      for (const node of app.graph.nodes) {
        if (node.mode !== 4) continue;
        info[String(node.id)] = {
          mode: 4,
          ins: (node.inputs || []).filter((i) => !i.widget || i.link != null).map((i) => [i.name, String(i.type)]),
          outs: (node.outputs || []).map((o) => String(o.type)),
        };
        node.mode = 0;
      }
      const { output } = await app.graphToPrompt();
      for (const id of Object.keys(info)) {
        if (!(id in output)) delete info[id];
      }
      return { nodes: output, info, reset, changed };
    }, saved);
    if (made.reset.length) console.log(`      ${name}: saved values set again on ${made.reset.join(', ')}`);
    if (made.changed.length) console.log(`      ${name}: CHECK these nodes, their widgets changed since the save: ${made.changed.join(', ')}`);
    delete made.reset;
    delete made.changed;
    const missing = Object.entries(made.nodes).filter(([, n]) => !n.class_type).map(([id]) => id);
    if (missing.length) throw new Error(`nodes ${missing.join(', ')} are not installed in ComfyUI`);
    const file = path.join(OUT, `${target}.json`);
    fs.mkdirSync(path.dirname(file), { recursive: true });
    const body = { source: `workflows/${name}`, imported: new Date().toISOString().slice(0, 10), ...made };
    fs.writeFileSync(file, JSON.stringify(body, null, 1) + '\n');
    written += 1;
    console.log(`ok    ${name} -> ${target} (${Object.keys(made.nodes).length} nodes)`);
  } catch (error) {
    console.log(`FAIL  ${name}: ${String(error.message || error).slice(0, 300)}`);
  }
}
await browser.close();
console.log(`${written} written to ${path.relative(ROOT, OUT)}`);
