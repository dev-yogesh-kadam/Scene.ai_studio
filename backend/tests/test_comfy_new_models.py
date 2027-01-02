"""The ComfyUI models added on 23 December 2026 (MiniMax H3 Image, Ideogram 4.6, RelayVSR): each presets file checked
against its graph, the settings a user has, the graph a job sends, the provider's progress and time limit, RelayVSR's
20-second cap, and who is offered Ideogram (migration 0027). SCENE_COMFYUI_LIVE=1 also makes one MiniMax H3 Image
picture on the real server (SCENE_COMFYUI_URL), end to end."""

import asyncio
import importlib.util
import json
import os
import time
from pathlib import Path

import httpx
import pytest

from scene.comfy import workflows
from scene.providers import comfyui
from scene.providers import workflows as provider_workflows
from scene.providers.comfyui import ComfyUI

FOLDER = Path(__file__).resolve().parents[1] / "comfy_workflows"
URL = "http://comfy.test:8188"
NEW = {
    # model id: (folder, capability, the name users see)
    "image_minimax_h3_image_t2i": ("image", "image", "MiniMax H3 Image"),
    "image_ideogram_4_6_text_to_image": ("image", "image", "Ideogram 4.6"),
    "utility_relayvsr_video_upscale": ("upscaler", "upscale_video", "RelayVSR"),
}
# What each model lets a user set: its controls (prompt, seed, aspect), options and reference files. Nothing else.
EXPOSED = {
    "image_minimax_h3_image_t2i": ({"23:24:value", "23:7:seed", "14:aspect_ratio"}, {"size", "steps"}, set()),
    "image_ideogram_4_6_text_to_image": ({"5:value", "11:noise_seed", "16:aspect_ratio"}, {"steps"}, set()),
    "utility_relayvsr_video_upscale": (set(), {"scale"}, {"1:file"}),
}


def built(model_id):
    folder, capability, _ = NEW[model_id]
    return provider_workflows.build({"model_id": model_id, "capability": capability, "name": "", "limits": {},
                                     "input_schema": {"type": "object", "x-comfy": model_id}})


def names(profile):
    """Every node (or node:input) the presets file names, in each of the places it can."""
    found = set(profile.get("labels", {})) | set(profile.get("defaults", {})) | set(profile.get("hide", []))
    found |= set(profile.get("required_refs", [])) | set(profile.get("patch_nodes", {}))
    found |= {str(c["node"]) for c in profile.get("controls", [])} | {str(o) for o in profile.get("outputs", [])}
    found |= {k.split(".", 1)[0] for rule in profile.get("rules", []) for k in rule.get("set", {})}
    if profile.get("output_name"):
        found.add(profile["output_name"].split(".", 1)[0])
    return found


def in_graph(name, nodes):
    """A node id ("23:17": a node inside a subgraph) or a node and its input ("23:7:steps")."""
    if name in nodes:
        return True
    nid, _, field = name.rpartition(":")
    return nid in nodes and field in nodes[nid]["inputs"]


@pytest.mark.parametrize("model_id", sorted(NEW))
def test_the_presets_name_only_nodes_of_the_graph(model_id):
    folder, capability, title = NEW[model_id]
    graph = json.loads((FOLDER / folder / (model_id + ".json")).read_text(encoding="utf-8"))
    profile = json.loads((FOLDER / folder / (model_id + ".studio.json")).read_text(encoding="utf-8"))
    nodes = graph["nodes"]
    for name in names(profile):
        assert in_graph(name, nodes), "{}.studio.json names {}, which is not in the graph".format(model_id, name)
    for rule in profile.get("rules", []):   # each input a rule writes is one the node has
        for key in rule.get("set", {}):
            nid, name = key.split(".", 1)
            assert name in nodes[nid]["inputs"], (model_id, key)
    for control in profile.get("controls", []):
        assert control["input"] in nodes[str(control["node"])]["inputs"], (model_id, control)
    assert profile["title"] == title and profile["capability"] == capability
    assert profile["license"] == "unverified"   # nobody has checked these licenses yet
    assert "workflow" not in (profile["title"] + profile["description"]).lower()   # a model, never a workflow


@pytest.mark.parametrize("model_id", sorted(NEW))
def test_users_see_only_prompt_seed_size_steps_and_files(model_id):
    schema = workflows.describe(built(model_id))
    controls, options, refs = EXPOSED[model_id]
    assert schema["title"] == NEW[model_id][2]
    assert {c["id"] for c in schema["controls"]} == controls
    assert {o["id"] for o in schema["options"]} == options
    assert {r["id"] for r in schema["refs"]} == refs
    assert schema["seeded"]


def test_ideogram_4_6_steps_seed_and_files_fixed():
    wf = built("image_ideogram_4_6_text_to_image")
    graph, _ = workflows.build_prompt(wf, {"values": {"5:value": 'a poster that says "HI"'}, "options": {"steps": "20"}})
    assert graph["15"]["inputs"]["steps"] == 20
    assert graph["11"]["inputs"]["noise_seed"] != 42   # a random seed, never the saved one
    assert graph["1"]["inputs"]["unet_name"] == "ideogram_4.6_int8_convrot.safetensors"
    assert graph["9"]["inputs"]["text"] == ["5", 0] and graph["5"]["inputs"]["value"] == 'a poster that says "HI"'   # Task 63: no magic prompt
    assert graph["16"]["inputs"]["aspect_ratio"] == "1:1 (Square)"
    with pytest.raises(workflows.WorkflowError):
        workflows.build_prompt(wf, {"values": {"5:value": "x"}, "options": {"steps": "50"}})   # only the safe choices


def test_minimax_h3_image_size_and_steps():
    wf = built("image_minimax_h3_image_t2i")
    graph, _ = workflows.build_prompt(wf, {"values": {"23:24:value": "a red fox"}, "options": {"size": "4", "steps": "10"}})
    assert graph["14"]["inputs"]["megapixels"] == 4 and graph["23:7"]["inputs"]["steps"] == 10
    assert graph["23:7"]["inputs"]["cfg"] == 1 and graph["23:24"]["inputs"]["value"] == "a red fox"
    graph, _ = workflows.build_prompt(wf, {"values": {"23:24:value": "a red fox"}})
    assert graph["14"]["inputs"]["megapixels"] == 16 and graph["23:7"]["inputs"]["steps"] == 6


@pytest.mark.parametrize("scale, unet, vae", [
    ("2x", "relayvsr_x2_lightx2v_int8_convrot.safetensors", "relayvsr_flash_vae_x2_fp32.safetensors"),
    ("4x", "relayvsr_x4_int8_convrot.safetensors", "relayvsr_flash_vae_x4_fp32.safetensors"),
])
def test_relayvsr_scale_swaps_its_model_pair_and_trims_to_20_seconds(scale, unet, vae):
    wf = built("utility_relayvsr_video_upscale")
    graph, _ = workflows.build_prompt(wf, {"refs": {"1:file": {"comfy_name": "scene/clip.mp4"}}, "options": {"scale": scale}})
    assert graph["108:4"]["inputs"]["unet_name"] == unet and graph["108:7"]["inputs"]["vae_name"] == vae
    assert graph["1"]["inputs"]["file"] == "scene/clip.mp4"
    # The video passes through the trim (at most 20 s) on its way to the upscaler.
    assert graph["202"]["inputs"] == {"video": ["1", 0], "start_time": 0, "duration": 20, "strict_duration": False}
    assert graph["108:2"]["inputs"]["video"] == ["202", 0]
    with pytest.raises(workflows.WorkflowError):
        workflows.build_prompt(wf, {"options": {"scale": scale}})   # no video given


def test_a_video_over_20_seconds_is_refused_before_it_is_charged():
    wf = built("utility_relayvsr_video_upscale")
    wf["profile"]["provider"]["limits"] = {"max_source_seconds": 20}
    schema = workflows.describe(wf)
    said = provider_workflows.limits_problem(wf, schema, {"source_seconds": 34.2})
    assert said == "RelayVSR takes videos up to 20 seconds; this one is 34.2 s. Trim it to 20 s or less, or upscale it in parts."
    assert provider_workflows.limits_problem(wf, schema, {"source_seconds": 20.0}) == ""
    assert provider_workflows.limits_problem(wf, schema, {}) == ""


def test_time_limits_come_from_the_measured_times():
    assert comfyui.time_limit({"typical_seconds": 20}) == 300 + 600          # at least 5 min, and 10 min for a model switch
    assert comfyui.time_limit({"typical_seconds": 360}) == 3 * 360 + 600
    assert comfyui.time_limit({"typical_seconds": 360, "timeout_seconds": 900}) == 900
    assert comfyui.time_limit({}) is None and comfyui.time_limit({"typical_seconds": True}) is None
    for model_id in ("image_ideogram_4_6_text_to_image", "utility_relayvsr_video_upscale"):
        assert comfyui.time_limit(comfyui.load(model_id)["profile"]), model_id   # timed on Zoro


def test_a_missing_file_a_rule_puts_in_hides_the_model():
    wf = comfyui.load("utility_relayvsr_video_upscale")
    info = {"UNETLoader": {"input": {"required": {"unet_name": [["relayvsr_x2_lightx2v_int8_convrot.safetensors"], {}]}}},
            "VAELoader": {"input": {"required": {"vae_name": [["relayvsr_flash_vae_x2_fp32.safetensors",
                                                              "relayvsr_flash_vae_x4_fp32.safetensors"], {}]}}}}
    assert comfyui.rule_problems(wf, info) == ["relayvsr_x4_int8_convrot.safetensors is not on the server"]


def _fake(monkeypatch, answer):
    real = httpx.AsyncClient
    monkeypatch.setattr(comfyui.httpx, "AsyncClient", lambda **kwargs: real(transport=httpx.MockTransport(answer), **kwargs))
    comfyui._object_info.clear()


def test_progress_is_the_running_node_and_its_step(monkeypatch):
    monkeypatch.setattr(comfyui.ComfyUI, "_watch", lambda self, pid: comfyui._watching.__setitem__(pid, self.base_url))
    _fake(monkeypatch, lambda request: httpx.Response(200, json={"queue_running": [[1, "p9", {}]], "queue_pending": []})
          if request.url.path == "/queue" else httpx.Response(200, json={}))
    adapter = ComfyUI(URL)
    comfyui._titles["p9"] = {"23:7": "KSampler"}
    comfyui._watching["p9"] = URL
    try:
        comfyui.heard(json.dumps({"type": "progress", "data": {"prompt_id": "p9", "node": "23:7", "value": 3, "max": 6}}))
        comfyui.heard(json.dumps({"type": "progress", "data": {"prompt_id": "other", "node": "1", "value": 1, "max": 2}}))
        comfyui.heard("not json")
        said = asyncio.run(adapter.status("", "p9"))
        assert said == {"status": "running", "message": "Rendering on ComfyUI: KSampler (step 3 of 6)", "progress": 0.5}
        assert "other" not in comfyui._progress
        comfyui._titles["p9"]["7"] = "Ideogram 4.6 Magic Prompt"   # a prompt rewrite counts tokens: no step shown
        comfyui.heard(json.dumps({"type": "progress", "data": {"prompt_id": "p9", "node": "7", "value": 250, "max": 8192}}))
        said = asyncio.run(adapter.status("", "p9"))
        assert said == {"status": "running", "message": "Rendering on ComfyUI: Ideogram 4.6 Magic Prompt"}
    finally:
        comfyui._forget("p9")


def test_a_job_rendering_past_its_limit_is_stopped(monkeypatch):
    asked = []
    monkeypatch.setattr(comfyui.ComfyUI, "_watch", lambda self, pid: comfyui._watching.__setitem__(pid, self.base_url))

    def answer(request):
        asked.append(request.url.path)
        if request.url.path == "/queue" and request.method == "GET":
            return httpx.Response(200, json={"queue_running": [[1, "p8", {}]], "queue_pending": []})
        return httpx.Response(200, json={})

    _fake(monkeypatch, answer)
    comfyui._watching["p8"] = URL
    comfyui._limits["p8"] = 900
    comfyui._running_since["p8"] = time.time() - 901   # rendering, not waiting, for longer than its limit
    said = asyncio.run(ComfyUI(URL).status("", "p8"))
    assert said["status"] == "failed" and "more than 15 minutes" in said["error"]["message"]
    assert "/interrupt" in asked and "p8" not in comfyui._limits


def test_ideogram_4_6_is_for_admins_and_ideogram_4_for_nobody(database):
    from scene import versions
    from scene.credits import Credits
    path = Path(__file__).resolve().parents[1] / "migrations" / "versions" / "0027_ideogram_46_admins_only.py"
    spec = importlib.util.spec_from_file_location("migration_0027", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    said = []
    migration.sql = said.append
    migration.upgrade()
    for statement in said:
        database.run(statement)
    credits = Credits(database, {})
    new, old = "image/@image_ideogram_4_6_text_to_image", "image/@image_ideogram4_t2i_int8"
    assert versions.audience(credits.pricing(new)) == "admins" and versions.audience(credits.pricing(old)) == "off"
    assert credits.enabled(new, {"role": "admin"}) and not credits.enabled(new, {"role": "user"})
    assert not credits.enabled(old, {"role": "admin"})
    assert credits.cost(new) == 40   # the standard rate of a picture


@pytest.mark.skipif(os.environ.get("SCENE_COMFYUI_LIVE") != "1", reason="SCENE_COMFYUI_LIVE=1 renders on the real ComfyUI server")
def test_the_real_server_makes_a_minimax_h3_image(tmp_path):
    """One MiniMax H3 Image picture (4 MP, 4 steps) on the real server: offered, sent, followed and fetched."""
    adapter = ComfyUI(os.environ.get("SCENE_COMFYUI_URL") or comfyui.DEFAULT_URL)

    async def run():
        offered = {m["id"] for m in await adapter.models("")}
        assert "image_minimax_h3_image_t2i" in offered, comfyui._hidden.get(adapter.base_url, {}).get("image_minimax_h3_image_t2i")
        graph, _ = workflows.build_prompt(built("image_minimax_h3_image_t2i"), {
            "values": {"23:24:value": "A red fox sitting in fresh snow at sunrise, soft warm light, photograph"},
            "options": {"size": "4", "steps": "4"}, "name": "live_test"})
        started = await adapter.start("", "image_minimax_h3_image_t2i", {"graph": graph}, {}, "live-" + str(time.time()))
        seen = []
        answer = await adapter.follow("", started["id"], seen.append, None, comfyui.time_limit({"typical_seconds": 300}))
        assert answer["status"] == "succeeded", answer
        out = await adapter.fetch_output("", started["id"], 0, tmp_path / "fox.png", answer["outputs"])
        return out, seen

    out, seen = asyncio.run(run())
    assert out["type"] == "image" and (tmp_path / "fox.png").stat().st_size > 10_000
    print("progress seen:", [s.get("message") for s in seen if s.get("status") == "running"][-3:])
