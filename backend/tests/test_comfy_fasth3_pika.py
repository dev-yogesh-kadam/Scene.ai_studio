"""The two MiniMax H3 video models added on 24 December 2026, beside MiniMax H3: FastH3 (FastVideo's 8-step H3, from a
first frame) and Pika H3 Flex (Pika's adapter on H3's first-and-last-frame model). Each presets file checked against its
graph, the settings a user has, the graph a job sends (through comfyui.prepare, against Zoro's /object_info of 24
December 2026), why the console would say one is not offered, and that MiniMax H3 stays as it was."""

import copy
import json
from pathlib import Path

import pytest

from scene.comfy import workflows
from scene.providers import comfyui
from scene.providers import workflows as provider_workflows

FOLDER = Path(__file__).resolve().parents[1] / "comfy_workflows"
INFO = json.loads((Path(__file__).parent / "fixtures" / "comfy_object_info_fasth3_pika.json").read_text(encoding="utf-8"))
NEW = {"video_fasth3_i2v": "FastH3", "video_pika_h3_flex": "Pika H3 Flex"}
# What each lets a user set: controls, options and reference files. Nothing else (no steps, sampler or model files).
EXPOSED = {
    "video_fasth3_i2v": ({"105:104:prompt", "105:111:value", "105:15:noise_seed"}, {"resolution"}, {"136:image"}),
    "video_pika_h3_flex": ({"140:131:prompt", "140:133:value", "140:129:noise_seed"}, {"shape", "resolution"},
                           {"201:image", "202:image"}),
}


def built(model_id):
    return provider_workflows.build({"model_id": model_id, "capability": "text_to_video", "name": "", "limits": {},
                                     "input_schema": {"type": "object", "x-comfy": model_id}})


def sent(model_id, settings):
    graph, ctx = workflows.build_prompt(built(model_id), settings)
    graph, left_out = comfyui.prepare(graph, INFO, video=True)
    return graph, ctx, left_out


def profile_of(model_id):
    return json.loads((FOLDER / "video" / (model_id + ".studio.json")).read_text(encoding="utf-8"))


@pytest.mark.parametrize("model_id", sorted(NEW))
def test_the_presets_name_only_nodes_of_the_graph(model_id):
    nodes = dict(json.loads((FOLDER / "video" / (model_id + ".json")).read_text(encoding="utf-8"))["nodes"])
    profile = profile_of(model_id)
    nodes.update(profile.get("patch_nodes", {}))
    named = set(profile.get("labels", {})) | set(profile.get("defaults", {})) | set(profile.get("hide", []))
    named |= set(profile.get("required_refs", [])) | set(profile.get("optional_refs", []))
    for name in named:
        nid, _, field = name.rpartition(":")
        assert name in nodes or (nid in nodes and field in nodes[nid]["inputs"]), (model_id, name)
    for rule in profile["rules"]:
        for key in rule["set"]:
            nid, field = key.split(".", 1)
            assert field in nodes[nid]["inputs"], (model_id, key)
    assert profile["output_name"].split(".")[0] in nodes and all(o in nodes for o in profile["outputs"])
    assert profile["title"] == NEW[model_id]
    assert "workflow" not in (profile["title"] + profile["description"] + profile["pick_when"]).lower()
    assert profile["license"] == "MiniMax H3 Community License" and "MiniMax H3" in profile["license_note"]


@pytest.mark.parametrize("model_id", sorted(NEW))
def test_users_see_only_prompt_length_seed_size_and_frames(model_id):
    schema = workflows.describe(built(model_id))
    controls, options, refs = EXPOSED[model_id]
    assert schema["title"] == NEW[model_id]
    assert {c["id"] for c in schema["controls"]} == controls
    assert {c["role"] for c in schema["controls"]} == {"prompt", "duration", "seed"}
    assert {o["id"] for o in schema["options"]} == options
    assert {r["id"] for r in schema["refs"]} == refs
    assert schema["seeded"] and schema["resolutions"] == [480, 720]
    assert schema["resolution_option"] == {"id": "resolution", "by": {480: "480p", 720: "720p"}}


@pytest.mark.parametrize("model_id", sorted(NEW))
def test_the_live_server_can_run_it(model_id):
    wf = comfyui.load(model_id)
    assert comfyui.problems(wf["nodes"], INFO) == [] and comfyui.rule_problems(wf, INFO) == []


@pytest.mark.parametrize("model_id, missing, said", [
    ("video_fasth3_i2v", ("UNETLoader", "unet_name", "fastvideo_fasth3_8step_v2_pruned_int8_convrot.safetensors"),
     "fastvideo_fasth3_8step_v2_pruned_int8_convrot.safetensors"),
    ("video_pika_h3_flex", ("LoraLoaderModelOnly", "lora_name", "pika_h3_flex_fl2va_v1_bf16.safetensors"),
     "pika_h3_flex_fl2va_v1_bf16.safetensors"),
    ("video_pika_h3_flex", ("ResolutionSelector", None, None), "ResolutionSelector"),
])
def test_a_missing_file_or_node_is_said_on_the_providers_page(model_id, missing, said):
    info = copy.deepcopy(INFO)
    cls, field, name = missing
    if field is None:
        del info[cls]
    else:
        info[cls]["input"]["required"][field][0].remove(name)
    found = comfyui.problems(comfyui.load(model_id)["nodes"], info)
    assert found and any(said in f for f in found), found


def test_fasth3_needs_its_first_frame_and_keeps_8_steps():
    graph, ctx, left_out = sent("video_fasth3_i2v", {"values": {"105:104:prompt": "the cat looks up"},
                                                    "refs": {"136:image": {"comfy_name": "scene/cat.png"}}})
    assert graph["136"]["inputs"]["image"] == "scene/cat.png" and graph["105:104"]["inputs"]["first_frame"] == ["136", 0]
    assert graph["105:9"]["inputs"]["steps"] == 8 and graph["105:6"]["inputs"]["unet_name"].startswith("fastvideo_fasth3_8step")
    assert graph["105:104"]["inputs"]["prompt"] == "the cat looks up"
    assert graph["142"]["inputs"]["megapixels"] == 0.4 and ctx["resolution"] == "480p"   # 480p is its default
    assert graph["105:15"]["inputs"]["noise_seed"] == ctx["seed"] != 793369680225544   # a new seed, never the saved one
    assert graph["105:91"]["inputs"]["audio"] == ["105:23", 0] and left_out == []      # always with sound
    graph, _, _ = sent("video_fasth3_i2v", {"values": {"105:104:prompt": "x"}, "options": {"resolution": "720p"},
                                            "refs": {"136:image": {"comfy_name": "scene/cat.png"}}})
    assert graph["142"]["inputs"]["megapixels"] == 0.92
    with pytest.raises(workflows.WorkflowError, match="First frame"):   # its size comes from the first frame
        workflows.build_prompt(built("video_fasth3_i2v"), {"values": {"105:104:prompt": "x"}})


def test_pika_goes_from_the_first_frame_to_the_last():
    graph, ctx, _ = sent("video_pika_h3_flex", {
        "values": {"140:131:prompt": "the bud opens into a flower"}, "options": {"shape": "portrait", "resolution": "480p"},
        "refs": {"201:image": {"comfy_name": "scene/bud.png"}, "202:image": {"comfy_name": "scene/flower.png"}}})
    cond = graph["140:131"]["inputs"]
    assert cond["first_frame"] == ["201", 0] and cond["last_frame"] == ["202", 0]
    assert graph["201"]["inputs"]["image"] == "scene/bud.png" and graph["202"]["inputs"]["image"] == "scene/flower.png"
    assert cond["prompt"] == "the bud opens into a flower" and cond["width"] == ["140:148", 1]
    assert graph["115"]["inputs"]["aspect_ratio"] == "9:16 (Portrait Widescreen)" and graph["115"]["inputs"]["megapixels"] == 0.41
    assert graph["140:134"]["inputs"]["lora_name"] == "pika_h3_flex_fl2va_v1_bf16.safetensors"
    assert graph["140:127"]["inputs"]["unet_name"] == "minimax_h3_fl2va_pruned_int8_convrot.safetensors"
    assert graph["140:129"]["inputs"]["noise_seed"] == ctx["seed"]


@pytest.mark.parametrize("refs, frames", [({}, set()), ({"201:image": {"comfy_name": "scene/a.png"}}, {"first_frame"})])
def test_pika_runs_without_the_frames_not_given(refs, frames):
    graph, ctx, _ = sent("video_pika_h3_flex", {"values": {"140:131:prompt": "x"}, "refs": refs})
    assert {k for k in graph["140:131"]["inputs"] if k.endswith("_frame")} == frames
    assert "202" not in graph and ("201" in graph) == bool(frames)
    assert graph["115"]["inputs"]["aspect_ratio"] == "16:9 (Widescreen)" and graph["115"]["inputs"]["megapixels"] == 0.98


def test_lengths_outside_what_was_tested_are_refused_before_charge():
    wf = built("video_pika_h3_flex")
    wf["profile"]["provider"]["limits"] = {"seconds": profile_of("video_pika_h3_flex")["seconds"]}
    schema = workflows.describe(wf)
    said = provider_workflows.limits_problem(wf, schema, {"values": {"140:133:value": 15}})
    assert said.startswith("Pika H3 Flex makes clips of")
    assert provider_workflows.limits_problem(wf, schema, {"values": {"140:133:value": 5}}) == ""


def test_minimax_h3_stays_as_it_was_and_the_default():
    profile = comfyui.load("h3_all_in_one")["profile"]
    assert profile["title"] == "MiniMax H3" and profile["pick_when"].startswith("The default video model")
    assert [o["id"] for o in profile["options"]] == ["engine", "quality", "shape", "sound", "keyframes", "upscale",
                                                     "sharpen", "best_upscale", "smooth"]
    for model_id in NEW:   # the new ones point back to MiniMax H3 for everything they are not for
        assert "MiniMax H3" in profile_of(model_id)["pick_when"]
