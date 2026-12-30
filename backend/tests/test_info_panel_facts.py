"""Task 16: the info panel shows only true facts. A job saves, where every job is made, the options that applied to it
(label and choice label) and its model's plain name; an older job's model is read from its summary; the /v/ and public
pages name the model the same way (watch._model_of)."""

import json
from pathlib import Path

from scene import watch
from scene.comfy import workflows
from orgs_help import into_quick
from scene import aftercare
from test_agent_features_nov import shot
from test_agent_review import FAILED, model_says
from test_api import console, post_job, register

# Item 913 of the live studio (settings, context and summary; its prompt replaced), the web tests' fixture too.
ITEM_913 = json.loads((Path(__file__).resolve().parents[2] / "apps" / "web" / "src" / "common" / "media" /
                       "item913.fixture.json").read_text(encoding="utf-8"))


def several_models():
    """A workflow of two models, each with its own Resolution and Shape switches, and a Quality for both."""
    def choices(*ids, labels=None):
        return [{"id": i, "label": (labels or {}).get(i, i)} for i in ids]
    options = [
        {"id": "model", "label": "Model", "default": "seedance_2_5",
         "choices": choices("seedance_2_5", "kling_3_0", labels={"seedance_2_5": "Seedance 2.5", "kling_3_0": "Kling 3.0"})},
        {"id": "resolution_1", "label": "Resolution", "default": "720p", "when": {"model": ["seedance_2_5"]}, "choices": choices("480p", "720p")},
        {"id": "resolution_2", "label": "Resolution", "default": "1080p", "when": {"model": ["kling_3_0"]}, "choices": choices("720p", "1080p")},
        {"id": "shape_1", "label": "Shape", "default": "r16x9", "when": {"model": ["seedance_2_5"]},
         "choices": choices("r16x9", "r9x16", labels={"r16x9": "16:9", "r9x16": "9:16"})},
        {"id": "shape_2", "label": "Shape", "default": "r16x9", "when": {"model": ["kling_3_0"]},
         "choices": choices("r16x9", "r1x1", labels={"r16x9": "16:9", "r1x1": "1:1"})},
        {"id": "quality", "label": "Quality", "default": "high", "choices": choices("high", "low", labels={"high": "High", "low": "Low"})},
    ]
    return {"id": "video/several", "approximate": False, "info": {},
            "profile": {"title": "Generation video (generation server)", "options": options},
            "nodes": {"1": {"class_type": "PrimitiveStringMultiline", "inputs": {"value": "a fox"}, "_meta": {"title": "PROMPT"}},
                      "3": {"class_type": "KSampler", "inputs": {"seed": 1, "steps": 20}}}}


def test_a_job_of_several_models_saves_only_the_options_that_apply():
    schema = workflows.describe(several_models())
    settings = {"values": {}, "options": {"model": "kling_3_0", "resolution_1": "480p", "resolution_2": "720p",
                                          "shape_1": "r9x16", "shape_2": "r1x1", "quality": "low"}}
    ctx = workflows.context(schema, settings)
    workflows.job_facts(schema, settings, ctx)
    assert settings["chosen"] == [["Model", "Kling 3.0"], ["Resolution", "720p"], ["Shape", "1:1"], ["Quality", "Low"]]
    assert settings["model_name"] == "Kling 3.0"   # the chosen model's label, never the workflow's name
    assert settings["workflow_title"] == "Generation video (generation server)"   # kept as it was, for the console
    assert settings["details"] == [["steps", 20]]   # a named setting as it was used (no role)
    # the summary names the same options
    assert workflows.summary(schema, ctx) == "Kling 3.0 · 720p · 1:1 · low"   # (an ordinary option by its id there)


def test_a_job_queued_from_create_saves_its_options_and_model(client):
    register(client)
    queued = post_job(client, options={"resolution": "720p"})
    assert queued.status_code == 200, queued.text
    row = client.app.state.db.one("SELECT settings FROM jobs WHERE id = ?", (queued.json()["id"],))
    settings = row["settings"] if isinstance(row["settings"], dict) else json.loads(row["settings"])
    assert settings["model_name"] == "Seedance 2.5"
    labels = [label for label, _ in settings["chosen"]]
    assert labels and len(labels) == len(set(labels))
    assert ["Resolution", "720p"] in settings["chosen"]
    assert isinstance(settings["details"], list)


def test_the_model_is_named_plainly_everywhere():
    assert workflows.plain_model_name("Seedance 2.5 (generation server)") == "Seedance 2.5"
    assert workflows.plain_model_name("FLUX.2 Klein 9B (distilled)") == "FLUX.2 Klein 9B (distilled)"
    settings, summary = ITEM_913["settings"], ITEM_913["summary"]
    assert workflows.model_name(settings, summary) == "Seedance 2.5"
    # the /v/ page and the public page: the chosen model, even when the workflow has another name today
    row = {"workflow": ITEM_913["workflow"], "settings": json.dumps(settings), "summary": summary}
    assert watch._model_of(row, {}) == "Seedance 2.5"
    assert watch._model_of(row, {ITEM_913["workflow"]: "Generation video"}) == "Seedance 2.5"
    # no summary to read it from: not known (the workflow's title names the workflow, not the model chosen in it)
    assert watch._model_of(dict(row, summary=""), {}) == ""
    # a model of its own renamed since: today's name
    one = {"workflow": "video/h3", "settings": json.dumps({"workflow_title": "H3 All In One"}), "summary": ""}
    assert watch._model_of(one, {"video/h3": "MiniMax H3"}) == "MiniMax H3"
    # saved with the job since Task 16
    new = {"workflow": "video/several", "summary": "",
           "settings": json.dumps({"options": {"model": "kling_3_0"}, "model_name": "Kling 3.0", "workflow_title": "Generation video"})}
    assert watch._model_of(new, {}) == "Kling 3.0"
    # an older job of several models whose id is unlike its label: the summary's head, never the workflow's title
    hailuo = {"options": {"model": "hailuo_02"}, "workflow_title": "Seedance 2.5 (generation server)"}
    assert workflows.model_name(hailuo, "MiniMax Hailuo 02 · 768p · 6 s") == "MiniMax Hailuo 02"
    assert workflows.model_name(hailuo, "720p · 9:16 · 6 s") == ""   # no model known: no Model row
    assert workflows.model_name(hailuo, "") == ""
    # an upload has no model
    assert watch._model_of({"workflow": "upload/file", "settings": "{}", "summary": ""}, {}) == ""


def test_a_job_that_counts_its_clips_has_no_sources():
    """Item 913's settings say "clips": 1 (a count, as every job saves it): the viewer's Made from must not fail on it."""
    row = {"workflow": ITEM_913["workflow"], "settings": json.dumps(ITEM_913["settings"]), "summary": ITEM_913["summary"]}
    assert watch.sources_of(row) == []
    cut = {"workflow": "edit/assemble", "settings": json.dumps({"clips": [4, {"id": 5}]}), "summary": ""}
    assert watch.sources_of(cut) == [4, 5]


def test_the_viewer_about_answers_for_a_job_that_counts_its_clips(client):
    """GET /api/library/{id}/about (Made by, Made from) for an item whose settings say "clips": 1, as item 913's do."""
    me = register(client)
    item, _ = shot(client, me["id"], "jobclips")
    into_quick(client, item)
    client.app.state.db.run("UPDATE generations SET settings = ? WHERE id = ?", (json.dumps(dict(ITEM_913["settings"], clips=1)), item))
    about = client.get("/api/library/{}/about".format(item))
    assert about.status_code == 200, about.text
    assert about.json().get("made_from", []) == []


def test_the_console_test_run_saves_the_options_that_apply(client):
    me = register(client)
    desk = console(client)
    desk.put("/api/admin/queue", json={"paused": True})
    test = desk.post("/api/admin/workflows/test", json={"workflow": "video/@seedance_2_5"})
    assert test.status_code == 200, test.text
    settings = json.loads(client.app.state.db.one("SELECT settings FROM jobs WHERE id = ?", (test.json()["id"],))["settings"])
    assert settings["model_name"] == "Seedance 2.5" and settings["workflow_title"] == "Seedance 2.5"
    labels = [label for label, _ in settings["chosen"]]
    assert labels and len(labels) == len(set(labels)) and "Resolution" in labels
    assert me["id"]


def test_a_server_side_retake_saves_the_options_that_apply(client, monkeypatch):
    """aftercare.retake_now (no longer called by the automatic check, Task 50) still files a retake as any render."""
    from scene import review
    me = register(client)
    state = client.app.state
    item, job = shot(client, me["id"], "jobretake")
    into_quick(client, item)
    row = dict(state.db.one("SELECT * FROM generations WHERE id = ?", (item,)))
    verdict = client.portal.call(aftercare.retake_now, state, me["id"], row, review.verdict_from(FAILED))
    assert "retake_job" in verdict, verdict
    made = json.loads(state.db.one("SELECT settings FROM jobs WHERE id = ?", (verdict["retake_job"],))["settings"])
    assert made["model_name"] == "Seedance 2.5"
    labels = [label for label, _ in made["chosen"]]
    assert labels and len(labels) == len(set(labels))
