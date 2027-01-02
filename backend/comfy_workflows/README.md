# ComfyUI workflows

The workflows the studio runs on its ComfyUI provider (kind `comfyui`, `scene/providers/comfyui.py`).

**One workflow per model.** Users see only the model: its `.studio.json` `title` is the model's name ("MiniMax H3",
"FLUX.2 dev", "SeedVR2"), and its `description` and `pick_when` describe the model, never the graph ("in one workflow").
The file name is the id (`h3_all_in_one` → `video/@h3_all_in_one`) and **stays as it is** when the name changes: job
history, pricing, who a model is offered to and saved chat pins use the id. Renaming a model is a change of `title` only.

- `<kind>/<name>.json`: the graph ComfyUI runs, made from the workflow saved in ComfyUI by
  `node scripts/comfy_import.mjs` (ComfyUI's own page converts it, as its "Export (API)" does). Don't edit these by
  hand: change the workflow in ComfyUI, save it, and import again.
- `<kind>/<name>.studio.json`: its presets, written by hand (the controls, options, rules, reference slots and words the
  studio shows; `comfy/workflows.describe` reads them). Extra keys for ComfyUI: `capability`, `outputs` (the Save
  nodes whose files are the job's), `patch_nodes` (a node run in another form), `seconds`, `typical_seconds`.

A workflow is offered as `<folder>/@<name>` while the server can run it: every node installed and every model file it
names present. The console's Providers page lists what keeps the others back.

To add a workflow saved in ComfyUI: add its line to `WHERE` in `scripts/comfy_import.mjs`, run
`node scripts/comfy_import.mjs --only <name>`, and write its `.studio.json` (node ids are the ones in the `.json`;
a node inside a subgraph is `<subgraph node>:<node>`).

Retired on 22 December 2026, when every video workflow on Zoro but MiniMax H3 was deleted with its model files
(MAGI-2, LTX, Wan, LatentSync): `magi2_image_to_video_1080p`, `magi2_text_to_video`, `model_router`,
`talking_head_narration`, `video_lipsync`, `video_ltx2_5_t2v`, `video_v2v_ltx23_iclora`, `video_v2v_wan22_fun_control`,
`video_v2v_wan_vace`, `video_v2v_wan_vace_v2`, `video_wan_animate2`. Both files of each are in
`C:/Scene/Data/retired_comfy_workflows/` and their lines are out of `WHERE`, so they are not imported again. Two are kept
as test graphs in `backend/tests/fixtures/comfy_workflows/`. A chat pinned to one of them, or a default set to one, falls
back to the agent choosing.

Added on 23 December 2026 (timed on Zoro's RTX 5090; their `"license"` is `"unverified"` until someone checks it):

- `image/image_minimax_h3_image_t2i`: **MiniMax H3 Image**. Size 4 or 16 MP, steps 4/6/10.
- `image/image_ideogram_4_6_text_to_image`: **Ideogram 4.6**, about 20 s a picture. It replaces Ideogram 4, which is
  offered to nobody now (migration 0027; its files stay). It's offered to **admins only** until the gated model's
  license is confirmed for commercial use. Its image edit (`image_ideogram_4_6_image_edit`) is not imported yet.
- `upscaler/utility_relayvsr_video_upscale`: **RelayVSR**, imported from the x2 save. Its Scale option (2x/4x) swaps
  in the x4 model and VAE, so `utility_relayvsr_video_x4_upscale` is not imported. Its Trim Video node, saved
  unconnected, is wired in by `patch_nodes` at 20 s, and a longer video is refused when it is queued
  (`limits.max_source_seconds`). For a 480p source: 2x takes 20 s for 5 s of video and 75 s for 20 s; 4x takes 1.5 min
  and 6 min.

Added on 24 December 2026, beside MiniMax H3 (both under the MiniMax H3 Community License, see their `license_note`):

- `video/video_fasth3_i2v`: **FastH3**, from the save `video_fastvideo_fasth3_i2v`. FastVideo's 8-step H3 for quick
  drafts. Its first frame is required: the graph takes the video's size from it (so the video has the picture's shape).
  Resolution 480p/720p sets the picture's megapixels (node 142). Always with sound: the graph has no switch for it.
- `video/video_pika_h3_flex`: **Pika H3 Flex**, from the save `video_pika_h3_flex_t2v`. Pika's adapter on H3's
  first-and-last-frame model, 6 steps. The save has no image loaders, so `patch_nodes` adds FIRST FRAME (201) and LAST
  FRAME (202) and links them to node 140:131's `first_frame`/`last_frame`; each is left out when empty. Shape and
  Resolution set its Resolution Selector (115). Always with sound.

A model's `typical_seconds` sets how long a job may **render** (not wait in the queue): 3 times that, at least 5
min, plus 10 min for loading a model after a switch; `timeout_seconds` sets it outright. While a job renders, the
studio reads ComfyUI's websocket and shows the node at work and its step.

Changed by hand on 2 January 2027 (Task 63, "every job has one final prompt"): the prompt rewriters inside
`image_t2i_flux3_klein` (BFL's upsampler), `image_minimax_h3_image_t2i` (its caption expander), `image_t2i_krea2_turbo`
(its prompt enhancer) and `image_ideogram_4_6_text_to_image` (its magic prompt) were taken out, and the prompt node
wired straight to the encoder. Their caption rules are prompt guides now (`scene/prompters/`). A new import of these
saves brings the rewriters back: take them out again (`tests/test_task63_workflows.py` fails until then). Only
`video/h3_all_in_one` keeps its own words (realism trigger, reference describer): the user chose to keep the
describer on 2 January 2027 after an on/off test (the same likeness, 99-100%); the agent's card says both.

Left out on purpose: `tools/llm_qwen3vl_text_gen` (makes text only), `video_other/FreeVideo-All-in-One` (its nodes are
not installed), and the `old_downloads/` copies of MiniMax Music 3 and the SeedVR2 upscaler.
Offered once their models are on the server: Ideogram 4, SDXL, Z-Image Turbo.
