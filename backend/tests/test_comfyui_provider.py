"""ComfyUI as a provider (providers/comfyui.py): its workflows (backend/comfy_workflows/), what a server can run, and the
adapter's answers, against a fake ComfyUI (httpx.MockTransport). SCENE_COMFYUI_LIVE=1 also asks the real server
(SCENE_COMFYUI_URL) which workflows it can run, without rendering anything."""

import asyncio
import json
import os
from pathlib import Path

import httpx
import pytest

from scene.comfy import workflows
from scene.providers import base, comfyui, registry
from scene.providers import workflows as provider_workflows
from scene.providers.comfyui import ComfyUI

URL = "http://comfy.test:8188"
SAVES = {"X": {"input": {}, "output": [], "output_node": True}}   # a server whose one node saves a file
# The video workflows deleted on Zoro on 22 December 2026 (moved to C:/Scene/Data/retired_comfy_workflows): one workflow
# per model now, and MiniMax H3 the only video model.
RETIRED = ("magi2_image_to_video_1080p", "magi2_text_to_video", "model_router", "talking_head_narration", "video_lipsync",
           "video_ltx2_5_t2v", "video_v2v_ltx23_iclora", "video_v2v_wan22_fun_control", "video_v2v_wan_vace",
           "video_v2v_wan_vace_v2", "video_wan_animate2")
# Two of them kept as test graphs: a node the presets patch (MAGI-2) and options written into a graph (the router).
FIXTURES = Path(__file__).parent / "fixtures" / "comfy_workflows"


@pytest.fixture
def test_graphs(monkeypatch):
    """The library read from tests/fixtures/comfy_workflows instead of backend/comfy_workflows."""
    monkeypatch.setattr(comfyui, "FOLDER", FIXTURES)
    yield
    comfyui._library["seen"] = None


def built(model_id):
    wf = comfyui.load(model_id)
    capability = comfyui.capability_of(wf["folder"], model_id, wf["profile"])
    return provider_workflows.build({"model_id": model_id, "capability": capability, "name": wf["profile"].get("title"),
                                     "input_schema": {"type": "object", "x-comfy": model_id}, "limits": {}})


def object_info_of(*graphs):
    """A node list that has every node of these graphs, each input free (no choices): what a server with all of it has."""
    info = {}
    for graph in graphs:
        for node in graph.values():
            info.setdefault(node["class_type"], {"input": {"required": {}}, "output": []})
    return info


def fake(monkeypatch, answer):
    real = httpx.AsyncClient
    monkeypatch.setattr(comfyui.httpx, "AsyncClient", lambda **kwargs: real(transport=httpx.MockTransport(answer), **kwargs))
    comfyui._object_info.clear()


def test_the_kind_is_a_model_provider_that_needs_an_address_and_no_key():
    assert base.KINDS["comfyui"] == "ComfyUI"
    assert "comfyui" in base.MODEL_KINDS and "comfyui" in base.SELF_HOSTED and "comfyui" in base.NO_SECRET


def test_every_workflow_builds_with_its_required_files():
    """Each workflow of comfy_workflows/ is offered as <folder>/@<name>, described, and built into a graph whose every
    link reaches a node, with the job's files in its loaders."""
    found = comfyui.library()
    assert len(found) == 19   # 3 video, 11 image, 3 audio, 2 upscaler
    for model_id in found:
        wf = built(model_id)
        assert wf["id"].endswith("/@" + model_id) and provider_workflows.is_comfy(wf)
        schema = workflows.describe(wf)
        assert not schema["chain"]   # a ComfyUI workflow is one clip: never chained
        refs = {r["id"]: {"comfy_name": "upload_{}_{}.bin".format(i, r["kind"])} for i, r in enumerate(schema["refs"]) if r.get("required")}
        values = {c["id"]: "a test" for c in schema["controls"] if c["role"] == "prompt"}
        graph, _ = workflows.build_prompt(wf, {"values": values, "refs": refs, "name": "t"})
        for node in graph.values():
            for value in node["inputs"].values():
                if isinstance(value, list) and len(value) == 2 and isinstance(value[1], int):
                    assert str(value[0]) in graph, (model_id, value)
        placed = {v for n in graph.values() for v in n["inputs"].values() if isinstance(v, str) and v.startswith("upload_")}
        assert placed == {r["comfy_name"] for r in refs.values()}, model_id


def test_a_reference_picture_is_loaded_and_linked_only_when_given():
    wf = built("image_t2i_flux2_dev")
    schema = workflows.describe(wf)
    assert len([r for r in schema["refs"] if r["kind"] == "image"]) == 16   # no duplicate of the 4 saved loaders
    graph, _ = workflows.build_prompt(wf, {"values": {"100:value": "a teapot"}, "name": "t"})
    assert not any(k.startswith("images.") for k in graph["210"]["inputs"])
    graph, _ = workflows.build_prompt(wf, {"values": {"100:value": "a teapot"}, "refs": {"ref_1": {"comfy_name": "upload_a.png"}}, "name": "t"})
    assert graph["210"]["inputs"]["images.image0"] == ["ref_1", 0] and graph["ref_1"]["inputs"]["image"] == "upload_a.png"


def test_a_node_the_profile_patches_is_run_in_its_new_form(test_graphs):
    """MAGI-2 image to video loads its first frame from a URL in ComfyUI; the studio gives it a picture loader."""
    wf = built("magi2_image_to_video_1080p")
    assert wf["nodes"]["9"]["class_type"] == "LoadImage"
    schema = workflows.describe(wf)
    assert [r["id"] for r in schema["refs"] if r.get("required")] == ["9:image"]
    with pytest.raises(workflows.WorkflowError):
        workflows.build_prompt(wf, {"values": {"5:prompt": "she sings"}, "name": "t"})


def test_options_write_into_the_graph(test_graphs):
    wf = built("model_router")
    graph, _ = workflows.build_prompt(wf, {"values": {"2008:value": "she turns"}, "options": {"engine": "wan", "shape": "portrait"},
                                           "refs": {"2009:image": {"comfy_name": "upload_s.png"}}, "name": "t"})
    assert graph["2007"]["inputs"]["choice"].startswith("Wan 2.2") and graph["2007"]["inputs"]["index"] == 2
    assert graph["2012"]["inputs"]["value"] is True


def test_the_retired_video_workflows_are_not_offered(monkeypatch):
    """Their files are gone from comfy_workflows/, so the library has none of them, the server is never offered them
    (even one with every node), and a provider_models row the console cached before is dropped, not built."""
    found = comfyui.library()
    assert not set(RETIRED) & set(found)
    assert [mid for mid, wf in found.items() if wf["folder"] == "video"] == ["h3_all_in_one", "video_fasth3_i2v",
                                                                                "video_pika_h3_flex"]
    info = object_info_of(*[wf["nodes"] for wf in found.values()])

    def answer(request):
        return httpx.Response(200, json=info) if request.url.path == "/object_info" else httpx.Response(404)

    fake(monkeypatch, answer)
    offered = {m["id"] for m in asyncio.run(ComfyUI(URL).models(""))}
    assert offered == set(found) and not offered & set(RETIRED)
    for mid in RETIRED:
        capability = "lip_sync" if mid == "video_lipsync" else "text_to_video"
        assert provider_workflows.build({"model_id": mid, "capability": capability, "name": mid,
                                         "input_schema": {"type": "object", "x-comfy": mid}, "limits": {}}) is None


def test_h3_is_listed_as_minimax_h3_a_model_not_a_workflow():
    profile = comfyui.load("h3_all_in_one")["profile"]
    assert profile["title"] == "MiniMax H3"
    assert built("h3_all_in_one")["profile"]["title"] == "MiniMax H3"
    words = (profile["description"] + " " + profile["pick_when"]).lower()
    assert "workflow" not in words and "chunk" not in words and "all in one" not in words


def test_models_are_named_as_models():
    names = {mid: wf["profile"].get("title") for mid, wf in comfyui.library().items()}
    assert not [t for mid, t in names.items() if str(t).startswith("Text to Image:")], names
    assert names["image_t2i_flux2_dev"] == "FLUX.2 dev" and names["image_t2i_flux2_klein_9b"] == "FLUX.2 Klein 9B"
    assert names["image_sdxl_simple"] == "SDXL" and names["utility_seedvr2_3b_int8_upscale_video"] == "SeedVR2"
    assert names["audio_minimax_music_3"] == "MiniMax Music 3"   # the audio ones are as they were
    # each image model whose licence limits its use still says so in its description
    for mid, licence in (("image_t2i_flux2_dev", "Non-Commercial"), ("image_t2i_flux3_klein", "$5M"),
                         ("image_t2i_hunyuan_image_21", "EU/UK"), ("image_t2i_krea2_turbo", "Community License"),
                         ("image_t2i_qwen_image_21", "no monetized use")):
        assert licence in comfyui.load(mid)["profile"]["description"], mid


def test_problems_name_missing_nodes_inputs_and_model_files():
    graph = {"1": {"class_type": "UNETLoader", "inputs": {"unet_name": "gone.safetensors"}},
             "2": {"class_type": "Nope", "inputs": {}},
             "3": {"class_type": "KSampler", "inputs": {"seed": 1}, "_meta": {"title": "Sampler"}},
             "4": {"class_type": "LoadImage", "inputs": {"image": "not_there.png"}}}
    info = {"UNETLoader": {"input": {"required": {"unet_name": [["there.safetensors"], {}]}}},
            "KSampler": {"input": {"required": {"seed": ["INT", {}], "model": ["MODEL"]}}},
            "LoadImage": {"input": {"required": {"image": [["a.png"], {}]}}}}
    assert comfyui.problems(graph, info) == ["Sampler (3) has no model", "gone.safetensors is not on the server",
                                             "the node Nope is not installed"]


def test_a_link_to_an_input_of_another_type_is_a_problem():
    """A saved workflow whose node gained inputs in the middle once had its links moved onto the wrong inputs (an AUDIO
    output on an IMAGE input): such a graph is never offered. Switches (COMFY_MATCHTYPE_V3) take any type."""
    graph = {"1": {"class_type": "LoadAudio", "inputs": {"audio": "a.wav"}},
             "2": {"class_type": "Director", "inputs": {"character": ["1", 0], "voice": ["1", 0]}, "_meta": {"title": "Ref"}},
             "3": {"class_type": "Switch", "inputs": {"on_true": ["1", 0]}}}
    info = {"LoadAudio": {"input": {"required": {"audio": [["a.wav"], {}]}}, "output": ["AUDIO"]},
            "Director": {"input": {"optional": {"character": ["IMAGE"], "voice": ["AUDIO"]}}, "output": []},
            "Switch": {"input": {"required": {"on_true": ["COMFY_MATCHTYPE_V3", {}]}}, "output": ["COMFY_MATCHTYPE_V3"]}}
    assert comfyui.problems(graph, info) == ["Ref (2).character gets AUDIO, not IMAGE"]


def test_the_imported_h3_links_its_inputs_by_name():
    nodes = comfyui.load("h3_all_in_one")["nodes"]["6"]["inputs"]
    assert nodes["motion_video"] == ["207", 0] and nodes["motion_video_audio"] == ["207", 1] and nodes["voice_sample"] == ["208", 0]
    assert nodes["character_4"] == ["528", 0] and nodes["prop_2"] == ["530", 0]


def test_whoami_and_models_offer_only_what_the_server_runs(monkeypatch):
    graphs = [wf["nodes"] for wf in comfyui.library().values()]
    info = object_info_of(*graphs)
    info["UNETLoader"] = {"input": {"required": {"unet_name": [["only_this.safetensors"], {}]}}}

    def answer(request):
        if request.url.path == "/system_stats":
            return httpx.Response(200, json={"system": {"comfyui_version": "0.48"}, "devices": [{"name": "cuda:0 RTX"}]})
        if request.url.path == "/object_info":
            return httpx.Response(200, json=info)
        return httpx.Response(404)

    fake(monkeypatch, answer)
    adapter = ComfyUI(URL)
    said = asyncio.run(adapter.whoami(""))
    assert said["key"]["max_concurrent"] == 1 and said["provider"]["version"] == "0.48"
    models = asyncio.run(adapter.models(""))
    uses_unet = {mid for mid, wf in comfyui.library().items() if any(n["class_type"] == "UNETLoader" for n in wf["nodes"].values())}
    assert {m["id"] for m in models} == set(comfyui.library()) - uses_unet
    assert len(said["alerts"]) == len(uses_unet)
    transcribe = next(m for m in models if m["id"] == "audio_transcribe")
    assert transcribe["capability"] == "transcribe" and transcribe["input_schema"] == {"type": "object", "x-comfy": "audio_transcribe"}


def test_a_job_is_sent_followed_and_its_files_fetched(monkeypatch, tmp_path):
    asked = []
    history = {"p1": {"prompt": [0, "p1", {"3": {"class_type": "SceneSaveAudioWav", "_meta": {"title": "VOICE STEM"}},
                                           "4": {"class_type": "PreviewImage", "_meta": {"title": "Preview"}}}],
                      "outputs": {"3": {"audio": [{"filename": "voice_00001_.wav", "subfolder": "scene_ai", "type": "output"}]},
                                  "4": {"images": [{"filename": "p.png", "subfolder": "", "type": "temp"}]}},
                      "status": {"status_str": "success", "completed": True, "messages": []}}}
    state = {"looks": 0}

    def answer(request):
        asked.append((request.method, request.url.path))
        if request.url.path == "/object_info":
            return httpx.Response(200, json=SAVES)
        if request.url.path == "/prompt":
            body = json.loads(request.content)
            assert body["prompt"] == {"1": {"class_type": "X", "inputs": {}}} and body["extra_data"] == {"scene": {"job": {"id": 7}}}
            return httpx.Response(200, json={"prompt_id": "p1", "number": 1})
        if request.url.path == "/history/p1":
            state["looks"] += 1
            return httpx.Response(200, json=history if state["looks"] > 1 else {})
        if request.url.path == "/queue":
            return httpx.Response(200, json={"queue_running": [[1, "p1", {}]], "queue_pending": []})
        if request.url.path == "/view":
            assert dict(request.url.params) == {"filename": "voice_00001_.wav", "subfolder": "scene_ai", "type": "output"}
            return httpx.Response(200, content=b"RIFF")
        return httpx.Response(404)

    fake(monkeypatch, answer)
    adapter = ComfyUI(URL)
    started = asyncio.run(adapter.start("", "nope", {"graph": {"1": {"class_type": "X", "inputs": {}}}}, {"scene": {"job": {"id": 7}}}, "k-1"))
    assert started["id"] == "p1"
    again = asyncio.run(adapter.start("", "nope", {"graph": {"1": {"class_type": "X", "inputs": {}}}}, {}, "k-1"))
    assert again["id"] == "p1" and [a for a in asked if a[1] == "/prompt"] == [("POST", "/prompt")]   # a retry never runs twice
    assert asyncio.run(adapter.status("", "p1")) == {"status": "running", "message": "Rendering on ComfyUI"}
    done = asyncio.run(adapter.status("", "p1"))
    assert done["status"] == "succeeded"
    assert done["outputs"] == [{"name": "voice_stem.wav", "type": "audio", "filename": "voice_00001_.wav", "subfolder": "scene_ai",
                                "folder_type": "output", "node": "3"}]
    asyncio.run(adapter.fetch_output("", "p1", 0, tmp_path / "out.wav", done["outputs"]))
    assert (tmp_path / "out.wav").read_bytes() == b"RIFF"


def test_a_refused_graph_failed_job_and_lost_job_say_why(monkeypatch):
    def answer(request):
        if request.url.path == "/object_info":
            return httpx.Response(200, json=SAVES)
        if request.url.path == "/prompt":
            return httpx.Response(400, json={"error": {"message": "Prompt outputs failed validation"},
                                             "node_errors": {"5": {"class_type": "KSampler", "errors": [{"details": "steps: 0 is below 1"}]}}})
        if request.url.path == "/history/bad":
            return httpx.Response(200, json={"bad": {"outputs": {}, "status": {"status_str": "error", "completed": False, "messages": [
                ["execution_error", {"node_type": "VAEDecode", "exception_message": "CUDA out of memory\nmore"}]]}}})
        if request.url.path == "/history/gone":
            return httpx.Response(200, json={})
        if request.url.path == "/queue":
            return httpx.Response(200, json={"queue_running": [], "queue_pending": []})
        return httpx.Response(404)

    fake(monkeypatch, answer)
    adapter = ComfyUI(URL)
    with pytest.raises(base.RequestProblem) as refused:
        asyncio.run(adapter.start("", "m", {"graph": {"1": {"class_type": "X", "inputs": {}}}}, {}, "k-2"))
    assert "KSampler (5): steps: 0 is below 1" in str(refused.value)
    failed = asyncio.run(adapter.status("", "bad"))
    assert failed == {"status": "failed", "error": {"code": "failed", "message": "ComfyUI stopped at VAEDecode: CUDA out of memory"}}
    lost = asyncio.run(adapter.status("", "gone"))
    assert lost["status"] == "failed" and lost["error"]["code"] == "provider_error"


def test_a_server_that_does_not_answer_is_a_provider_problem(monkeypatch):
    def answer(request):
        raise httpx.ConnectError("down")

    fake(monkeypatch, answer)
    with pytest.raises(base.ProviderProblem):
        asyncio.run(ComfyUI(URL).whoami(""))


def test_a_comfyui_provider_is_added_with_its_key_with_no_secret(database):
    provider_id = registry.add_provider(database, "comfyui", base_url="192.168.1.38:8188")
    assert registry.provider(database, provider_id)["base_url"] == "http://192.168.1.38:8188"
    keys = registry.keys(database, provider_id)
    assert [(k["label"], k["secret"], k["max_concurrent"]) for k in keys] == [("No key", "", 1)]
    with pytest.raises(ValueError):
        registry.add_provider(database, "comfyui")   # it needs its address


# ---------------------------------------------------------------- the H3 graph as it is sent (prepare)

H3_INFO = json.loads((Path(__file__).parent / "fixtures" / "comfy_object_info_h3.json").read_text(encoding="utf-8"))
H3_PROMPT = "GOAL: he walks toward the camera and says hello."
REFERENCE_SLOTS = ("character_1", "character_2", "character_3", "character_4", "character_5", "outfit", "background",
                   "prop", "prop_2", "extra", "motion_video")


def h3_sent(options, refs, values=None):
    """The H3 graph for these choices, as start() sends it: built, then prepare()d against Zoro's real node list
    (tests/fixtures/comfy_object_info_h3.json, saved from the server's /object_info)."""
    wf = built("h3_all_in_one")
    graph, ctx = workflows.build_prompt(wf, {"values": dict({"100:value": H3_PROMPT}, **(values or {})), "options": options,
                                             "refs": {k: {"comfy_name": v} for k, v in refs.items()}, "name": "t"})
    sent, _ = comfyui.prepare(graph, H3_INFO, video=True)
    return sent, ctx


def output_type(graph, link):
    return H3_INFO[graph[str(link[0])]["class_type"]]["output"][link[1]]


def assert_sound(graph, ctx):
    """Every link joins outputs and inputs of one type; no size over 1920 or off the 16 grid; the seed only in seeds."""
    for nid, node in graph.items():
        spec = H3_INFO[node["class_type"]]["input"]
        for name, value in node["inputs"].items():
            if isinstance(value, list) and len(value) == 2:
                want = ((spec.get("required") or {}).get(name) or (spec.get("optional") or {}).get(name) or [None])[0]
                have = output_type(graph, value)
                if isinstance(want, str) and not want.startswith("COMFY_") and not str(have).startswith("COMFY_") and "*" not in (want, have):
                    assert set(have.split(",")) & set(want.split(",")), (nid, name, have, want)
    for nid in ("6", "310"):
        size = {k: comfyui.number_of(graph, graph[nid]["inputs"][k]) for k in ("width", "height")}
        assert all(256 <= v <= 1920 and v % 16 == 0 for v in size.values()), (nid, size)
    assert graph["106"]["inputs"]["value"] == ctx["seed"] and graph["501"]["inputs"]["value"] in (480, 720, 1080)


def test_a_title_that_says_seedvr2_is_not_a_seed():
    """h3_all_in_one's RESOLUTION is titled "... 1080 = 720 render + SeedVR2 upscale": it was sent the job's seed, and
    ComfyUI tried to make a video billions of pixels wide."""
    wf = built("h3_all_in_one")
    assert ("501", "value") not in workflows.seed_targets(wf) and ("106", "value") in workflows.seed_targets(wf)
    roles = {c["id"]: c["role"] for c in workflows.describe(wf)["controls"]}
    assert roles["501:value"] == "resolution" and roles["106:value"] == "seed"


def test_h3_first_frame_alone():
    sent, ctx = h3_sent({"engine": "first_frame", "sound": "on"}, {"209:image": "scene/first.png"})
    assert_sound(sent, ctx)
    # The first frame is guided in by H3OptionalGuides (61) through the "uploaded / built" switch (440), as on Zoro.
    assert sent["209"]["inputs"]["image"] == "scene/first.png" and output_type(sent, ["209", 0]) == "IMAGE"
    assert sent["440"]["inputs"]["on_false"] == ["209", 0]
    assert not any(slot in sent["6"]["inputs"] for slot in REFERENCE_SLOTS + ("voice_sample", "motion_video_audio"))


def test_h3_first_frame_and_a_voice_track():
    sent, ctx = h3_sent({"engine": "first_frame", "sound": "own_voice"}, {"209:image": "scene/first.png", "211:audio": "scene/voice.wav"})
    assert_sound(sent, ctx)
    voice = [(nid, name) for nid, n in sent.items() for name, v in n["inputs"].items()
             if isinstance(v, list) and len(v) == 2 and str(v[0]) == "211"]
    assert voice and all(output_type(sent, sent[nid]["inputs"][name]) == "AUDIO" for nid, name in voice)
    assert sent["211"]["class_type"] == "H3OptionalAudio" and sent["211"]["inputs"]["audio"] == "scene/voice.wav"


def test_h3_references_two_characters_a_prop_and_a_voice():
    sent, ctx = h3_sent({"engine": "reference"}, {"205:image": "scene/room.png", "201:image": "scene/him.png",
                                                  "203:image": "scene/her.png", "206:image": "scene/cup.png",
                                                  "208:audio": "scene/voice.wav"})
    assert_sound(sent, ctx)
    director = sent["6"]["inputs"]
    for slot, node in (("background", "205"), ("character_1", "201"), ("character_3", "203"), ("prop", "206")):
        assert director[slot] == [node, 0] and output_type(sent, director[slot]) == "IMAGE"
    assert director["voice_sample"] == ["208", 0] and output_type(sent, director["voice_sample"]) == "AUDIO"
    for empty in ("character_2", "character_4", "character_5", "outfit", "prop_2", "extra", "motion_video", "motion_video_audio"):
        assert empty not in director   # an empty slot is left out, never linked to a stand-in


def test_h3_portrait_480p():
    sent, ctx = h3_sent({"engine": "first_frame", "shape": "portrait"}, {"209:image": "scene/first.png"}, {"501:value": 480})
    assert_sound(sent, ctx)
    size = [comfyui.number_of(sent, sent["6"]["inputs"][k]) for k in ("width", "height")]
    assert size[0] < size[1] and min(size) == 480


def test_a_graph_with_the_seed_in_its_size_is_not_sent():
    wf = built("h3_all_in_one")
    graph, ctx = workflows.build_prompt(wf, {"values": {"100:value": H3_PROMPT}, "options": {"engine": "first_frame"},
                                             "refs": {"209:image": {"comfy_name": "scene/first.png"}}, "name": "t"})
    graph["501"]["inputs"]["value"] = ctx["seed"] = 3344937515
    graph["106"]["inputs"]["value"] = 3344937515
    with pytest.raises(base.RequestProblem) as said:
        comfyui.prepare(graph, H3_INFO, video=True)
    words = str(said.value)
    assert "nothing was charged" in words and "was given the seed (3344937515)" in words and "outside 32-16384" in words


def test_a_link_of_the_wrong_type_is_not_sent():
    """The first H3 bug: an AUDIO output on an IMAGE reference slot."""
    wf = built("h3_all_in_one")
    graph, _ = workflows.build_prompt(wf, {"values": {"100:value": H3_PROMPT}, "options": {"engine": "reference"},
                                           "refs": {"208:audio": {"comfy_name": "scene/voice.wav"}}, "name": "t"})
    graph["6"]["inputs"]["character_5"] = ["208", 0]
    with pytest.raises(base.RequestProblem) as said:
        comfyui.prepare(graph, H3_INFO, video=True)
    assert "(6).character_5 gets AUDIO, not IMAGE" in str(said.value)


@pytest.mark.skipif(os.environ.get("SCENE_COMFYUI_LIVE") != "1", reason="SCENE_COMFYUI_LIVE=1 asks the real ComfyUI server")
def test_the_real_server_runs_the_workflows():
    adapter = ComfyUI(os.environ.get("SCENE_COMFYUI_URL") or comfyui.DEFAULT_URL)
    said = asyncio.run(adapter.whoami(""))
    models = asyncio.run(adapter.models(""))
    print("\n".join(said["alerts"]))
    assert models, said["alerts"]


def test_old_work_shows_the_models_name_today():
    """Work made as "H3 All In One" shows "MiniMax H3" in the library; its saved settings are not changed."""
    from scene.api.library import _shown, current_titles
    titles = current_titles()
    assert titles["video/@h3_all_in_one"] == "MiniMax H3" and titles["image/@image_sdxl_simple"] == "SDXL"
    row = {"user_id": 1, "made_by": "", "workflow": "video/@h3_all_in_one", "settings": json.dumps({"workflow_title": "H3 All In One"}),
           "context": "{}"}
    assert _shown(row, {"id": 1}, titles)["settings"]["workflow_title"] == "MiniMax H3"
    retired = {"user_id": 1, "made_by": "", "workflow": "video/@video_lipsync", "settings": json.dumps({"workflow_title": "Lip Sync"}),
               "context": "{}"}
    assert _shown(retired, {"id": 1}, titles)["settings"]["workflow_title"] == "Lip Sync"
