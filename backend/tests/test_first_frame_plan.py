"""A shot the agent plans to start on a picture keeps that picture and its first-frame mode all the way to the graph
sent to ComfyUI ("Walk and talk", 2026-12-19: the plan said "H3 first-frame mode keeps your picture", and the job went
out with refs {} in reference mode, because the picture had been attached two messages before and only this message's
attachments counted). A step that can't keep them is refused, and a job without them is never sent or charged."""

import asyncio

import pytest

from scene import agent, core
from scene.api import workspace
from scene.comfy import workflows
from scene.providers import comfyui
from test_api import register
from test_comfyui_provider import H3_INFO, H3_PROMPT, built, output_type

H3 = "video/@h3_all_in_one"


def module_with_picture(client, name="Walnut room start"):
    me = register(client)
    project = client.post("/api/projects", json={"name": "Walk and talk"}).json()["id"]
    item = client.app.state.db.run(
        "INSERT INTO generations (user_id, workflow, kind, name, filename, summary, settings, context, seconds, size, created, about, project_id) "
        "VALUES (?, 'upload', 'image', ?, 'missing', '', '{}', '{\"width\": 1536, \"height\": 2720}', 0, 1, 1, '', ?)",
        (me["id"], name, project))
    return me, project, item


def plan(client, me, project, proposal, names=None, kinds=None):
    """One step of a plan through the studio's own planning (_plan_step), as the agent's turn runs it. The tests' studio
    has no ComfyUI server: its catalog is given H3 as the provider would offer it."""
    state = client.app.state
    real = state.catalog.load

    async def load(workflow_id):
        return built("h3_all_in_one") if workflow_id == H3 else await real(workflow_id)
    state.catalog.load = load
    schemas = {H3: workflows.describe(built("h3_all_in_one"))}
    steps = []
    reason = asyncio.run(workspace._plan_step(state, proposal, "", steps, {}, schemas, names or {}, kinds or {}, [], [], project, {},
                                              [], [], core.Core(state.db, me["id"], "", project)))
    return steps, reason


def walk_and_talk(**more):
    """The agent's proposal from "Walk and talk" (plans 23-25), the picture named by its library id."""
    return dict({"tool": "generate", "workflow": H3, "name": "Walk and talk", "prompt": H3_PROMPT, "duration": 5,
                 "orientation": "portrait", "resolution": 480,
                 "choices": [{"setting": "engine", "value": "first_frame"}, {"setting": "shape", "value": "portrait"},
                             {"setting": "quality", "value": "medium"}, {"setting": "sound", "value": "on"}]}, **more)


def guide_loader(graph):
    """The node H3's guide (61, H3OptionalGuides) takes its first frame from, the switches on the way followed by the
    values they are given (first frame "uploaded / built", "as is / sharpened")."""
    link = graph["61"]["inputs"]["first_frame"]
    while graph[str(link[0])]["class_type"] == "ComfySwitchNode":
        node = graph[str(link[0])]["inputs"]
        link = node["on_true" if comfyui.number_of(graph, node["switch"]) else "on_false"]
    return str(link[0]), link


@pytest.mark.parametrize("named", ["start_from", "first_frame_slot"])
def test_a_planned_first_frame_reaches_the_h3_guide_as_the_picture_given(client, named):
    me, project, item = module_with_picture(client)
    proposal = walk_and_talk(start_from=item) if named == "start_from" else walk_and_talk(uses=[{"item": item, "slot": "209:image"}])
    steps, reason = plan(client, me, project, proposal)   # the picture is not attached to this message: it is the module's
    assert reason is None and len(steps) == 1
    step = steps[0]
    assert step["start"] == {"id": item, "name": "Walnut room start", "slot": "209:image"}
    settings = step["settings"]
    assert settings["options"]["engine"] == "first_frame" and settings["starts_on"] == item

    # On Approve the browser puts the start picture in its slot (checks.ts); the job is built and checked as it is sent.
    settings = dict(settings, refs={"209:image": {"comfy_name": "scene/walnut_room_start.png", "name": "Walnut room start"}})
    graph, _ = workflows.build_prompt(built("h3_all_in_one"), dict(settings, clips=1))
    sent, _ = comfyui.prepare(graph, H3_INFO, video=True)
    loader, link = guide_loader(sent)
    assert loader == "209" and sent[loader]["inputs"]["image"] == "scene/walnut_room_start.png"
    assert output_type(sent, link) == "IMAGE" and comfyui.LOADERS.search(sent[loader]["class_type"])
    assert comfyui.number_of(sent, sent["107"]["inputs"]["value"]) is False   # first-frame mode: not the reference engine


def test_a_first_frame_step_whose_picture_it_cannot_use_is_refused(client):
    me, project, _ = module_with_picture(client)
    other = client.post("/api/projects", json={"name": "Another film"}).json()["id"]
    elsewhere = client.app.state.db.run(
        "INSERT INTO generations (user_id, workflow, kind, name, filename, summary, settings, context, seconds, size, created, about, project_id) "
        "VALUES (?, 'upload', 'image', 'Not here', 'missing', '', '{}', '{}', 0, 1, 1, '', ?)", (me["id"], other))
    steps, reason = plan(client, me, project, walk_and_talk(start_from=elsewhere))
    assert steps == [] and "planned to start on a picture (first-frame mode)" in reason and "item {}".format(elsewhere) in reason
    steps, reason = plan(client, me, project, walk_and_talk())   # first-frame mode, and no picture at all
    assert steps == [] and "no picture was given" in reason


def test_a_job_planned_on_a_picture_is_not_sent_without_it_or_in_another_mode():
    wf = built("h3_all_in_one")
    planned = {"values": {"100:value": H3_PROMPT}, "options": {"engine": "first_frame"}, "starts_on": 983, "name": "t",
               "refs": {"209:image": {"comfy_name": "scene/first.png"}}}
    workflows.build_prompt(wf, planned)
    with pytest.raises(workflows.WorkflowError, match="has no first frame: it was not sent and nothing was charged"):
        workflows.build_prompt(wf, dict(planned, refs={}))
    with pytest.raises(workflows.WorkflowError, match="planned in first-frame mode, but the job is set to “reference”"):
        workflows.build_prompt(wf, dict(planned, options={"engine": "reference"}))
    workflows.build_prompt(wf, dict(planned, starts_on=None, refs={}, options={"engine": "reference"}))   # not planned on one


def test_asking_to_start_on_a_picture_is_read_from_the_proposal():
    schema = workflows.describe(built("h3_all_in_one"))
    assert agent.asks_to_start_on_picture(schema, {"start_from": 5})
    assert agent.asks_to_start_on_picture(schema, {"uses": [{"item": 5, "slot": "209:image"}]})
    assert agent.asks_to_start_on_picture(schema, {"choices": [{"setting": "engine", "value": "first_frame"}]})
    assert not agent.asks_to_start_on_picture(schema, {"uses": [{"item": 5, "slot": "201:image"}], "start_from": 0})
