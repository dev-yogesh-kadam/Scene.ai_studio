# Workflows

The studio no longer reads this folder. It ran ComfyUI workflow files from here until 2026-11-18 (migration 0019); the
generation server's `generation_*` workflows (Studio_automation) went with them, and the Scene providers themselves on
2026-12-19 (migration 0022). What is left is kept as it came:

```
archive/comfyui_2026-11-18/   the ComfyUI workflows and the generation server's workflows as they last ran (in git)
archive/v3_handover_*/        earlier handovers (kept on this machine only, not in git): never read
reports/                      the ComfyUI agent's reports and model lists: never read
```

A file here is `<kind>/<name>.json` (an API export from ComfyUI, or ComfyUI's normal save), with its settings for the
studio beside it in `<name>.studio.json` and, beside an API export, the normal save as `<name>.ui.json`.
