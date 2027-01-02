"""Task 63, part 1: no ComfyUI workflow rewrites the prompt. The four picture workflows that ran a language model on
Zoro to rewrite it (FLUX 3 Klein, MiniMax H3 Image, Krea 2 Turbo, Ideogram 4.6) send the prompt straight to the
encoder, and nothing in their presets names a node that is gone. Only video/h3_all_in_one keeps its own words (the
realism trigger and the reference describer, kept by the user's choice of 2 January 2027; its card says both)."""

import json
from pathlib import Path

import pytest

from scene import prompters
from scene.comfy import workflows
from scene.providers import workflows as provider_workflows

FOLDER = Path(__file__).resolve().parents[1] / "comfy_workflows"
# Node classes that write text from text (a language model in the graph): never in a workflow of the studio's.
WRITERS = {"TextGenerate", "TextGenerateV2", "Ideogram46MagicPrompt", "H3ReferenceDirector"}
WRITER_WORDS = ("textgenerate", "magicprompt", "promptenhance", "promptupsampl", "promptexpand", "llm", "ollama", "gemini",
                "florence", "captioner")
# MiniMax H3 keeps its reference describer: the user chose to keep it on 2 January 2027, after the on/off test (the same
# likeness, 99-100%). The agent's card says so ("+ H3 adds reference labels", PlanStep.addsReferenceLabels).
ALLOWED = {"video/h3_all_in_one.json"}
# model id: (the prompt node, the encoder inputs it feeds, the guide)
FOUR = {
    "image_t2i_flux3_klein": ("100", [("503", "text")], "flux3-klein"),
    "image_minimax_h3_image_t2i": ("23:24", [("23:5", "prompt")], "minimax-h3-image"),
    "image_t2i_krea2_turbo": ("100", [("502", "text"), ("223", "prompt")], "krea2-turbo"),
    "image_ideogram_4_6_text_to_image": ("5", [("9", "text")], "ideogram-4-6"),
}


def graphs():
    for path in sorted(FOLDER.glob("*/*.json")):
        if not path.name.endswith(".studio.json"):
            yield path.relative_to(FOLDER).as_posix(), json.loads(path.read_text(encoding="utf-8"))


def test_no_workflow_rewrites_the_prompt():
    found = {}
    for name, graph in graphs():
        for nid, node in graph["nodes"].items():
            cls = str(node.get("class_type") or "")
            if cls in WRITERS or any(w in cls.lower().replace("_", "") for w in WRITER_WORDS):
                found.setdefault(name, []).append("{} {}".format(nid, cls))
    assert set(found) <= ALLOWED, {k: v for k, v in found.items() if k not in ALLOWED}
    assert "video/h3_all_in_one.json" in found   # still there: the guard would see a new one come back


def built(model_id):
    return provider_workflows.build({"model_id": model_id, "capability": "image", "name": "", "limits": {},
                                     "input_schema": {"type": "object", "x-comfy": model_id}})


@pytest.mark.parametrize("model_id", sorted(FOUR))
def test_the_prompt_goes_straight_to_the_encoder(model_id):
    node, encoders, _ = FOUR[model_id]
    wf = built(model_id)
    schema = workflows.describe(wf)
    prompt = next(c for c in schema["controls"] if c["role"] == "prompt")
    assert prompt["node"] == node
    graph, _ = workflows.build_prompt(wf, {"values": {prompt["id"]: 'a red fox under a sign that says "OPEN"'}})
    assert graph[node]["inputs"]["value"] == 'a red fox under a sign that says "OPEN"'
    for nid, name in encoders:
        assert graph[nid]["inputs"][name] == [node, 0]
    assert all(n["class_type"] not in WRITERS and n["class_type"] not in ("PreviewAny", "StringReplace", "JsonExtractString")
               for n in graph.values())
    assert not any("qwen3.5" in str(v) or "magic_prompt" in str(v) for n in graph.values() for v in n["inputs"].values())


@pytest.mark.parametrize("model_id", sorted(FOUR))
def test_the_presets_name_no_node_that_is_gone(model_id):
    graph = json.loads((FOLDER / "image" / (model_id + ".json")).read_text(encoding="utf-8"))
    profile = json.loads((FOLDER / "image" / (model_id + ".studio.json")).read_text(encoding="utf-8"))
    nodes = graph["nodes"]
    named = set(profile.get("labels", {})) | set(profile.get("defaults", {})) | set(profile.get("hide", []))
    named |= {str(c["node"]) for c in profile.get("controls", [])}
    named |= {k.split(".", 1)[0] for rule in profile.get("rules", []) for k in rule.get("set", {})}
    for name in named:
        assert name in nodes or name.rpartition(":")[0] in nodes, (model_id, name)
    words = json.dumps(profile).lower()
    assert "upsampler" not in words and "enhancer" not in words and "rewritten" not in words


@pytest.mark.parametrize("model_id", sorted(FOUR))
def test_each_has_its_own_guide(model_id):
    guide = prompters.for_workflow("image/@" + model_id)
    assert guide["id"] == FOUR[model_id][2] and 0 < guide["limit"] <= 1000
    text = guide["text"].lower()
    assert "json" not in text and "output only" not in text   # a rewriter's mechanics stay out; the caption rules stay


def test_h3_still_labels_its_references_as_its_card_says():
    graph = json.loads((FOLDER / "video" / "h3_all_in_one.json").read_text(encoding="utf-8"))
    [director] = [n for n in graph["nodes"].values() if n["class_type"] == "H3ReferenceDirector"]
    assert director["inputs"]["describe_references"] is True   # the card's "+ H3 adds reference labels" (PlanStep.tsx)
