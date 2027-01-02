"""Task 63, part 5: the agent's card shows what is sent. An @name of the module's NeuralCore in a planned prompt is
swapped where the card's prompt is made (plan_steps.named), its picture going into a free reference slot of the step;
the job queued on Approve sends the very words the card showed, and create_job finds nothing left to swap. A change on
the card places the names again for the model it changes to."""

import json
import time

from scene.db import as_everyone
from test_agent_conversation import STEP, model
from test_api import console, register
from test_kit import add, picture


def plan_with_violet(client, monkeypatch, workflow="video/@seedance_2_5"):
    me = register(client)
    project = client.post("/api/projects", json={"name": "Film"}).json()["id"]
    violet = add(client, picture(client, me["id"], "v", project=project, about="A woman with wavy purple hair."),
                 "Violet", "character", False, project)
    model(monkeypatch, client, {"thought": "", "reply": "One shot.",
                                "steps": [dict(STEP, workflow=workflow, prompt="@Violet waves at the camera.")]})
    plan = client.post("/api/agent/plan", json={"instruction": "Violet waves", "project_id": project}).json()
    return project, violet, plan


def test_the_cards_prompt_is_the_prompt_the_job_sends(client, monkeypatch):
    project, violet, plan = plan_with_violet(client, monkeypatch)
    [step] = plan["steps"]
    assert "@Violet" not in step["prompt"] and "waves at the camera" in step["prompt"]
    assert step["named_prompt"].startswith("@Violet waves")
    named = [u for u in step["uses"] if u.get("named")]
    assert [(u["asset"], u["name"]) for u in named] == [(violet["id"], "Violet")]
    console(client).put("/api/admin/queue", json={"paused": True})   # the job stays waiting while it is looked at
    made = client.post("/api/agent/plans", json={"steps": plan["steps"], "tab": "agent", "project_id": project}).json()
    assert client.post("/api/agent/plans/{}/approve".format(made["id"])).status_code == 200
    for _ in range(200):
        with as_everyone():
            row = client.app.state.db.one("SELECT settings FROM jobs WHERE plan_id = ?", (made["id"],))
        if row:
            break
        time.sleep(0.05)
    sent = row["settings"] if isinstance(row["settings"], dict) else json.loads(row["settings"])
    assert sent["prompt"] == step["prompt"]   # the card's words, as they are sent
    assert sent["refs"][named[0]["slot"]]["name"] == "Violet"   # her picture in the slot the card showed
    assert "user_prompt" not in sent and "source" not in sent   # the agent's words: never written again


def test_a_change_on_the_card_places_the_names_again_for_its_model(client, monkeypatch):
    project, violet, plan = plan_with_violet(client, monkeypatch)
    [step] = plan["steps"]
    changed = client.post("/api/agent/step", json={"step": step, "change": {"workflow": "video/@kling_4_0"}})
    assert changed.status_code == 200, changed.text
    shown = changed.json()
    # Kling takes no reference pictures: Violet is said by what she shows, and no slot of Seedance's is carried over
    assert "@Violet" not in shown["prompt"] and "wavy purple hair" in shown["prompt"]
    assert not [u for u in shown["uses"] if u.get("named")]
    back = client.post("/api/agent/step", json={"step": shown, "change": {"workflow": "video/@seedance_2_5"}}).json()
    assert back["prompt"] == step["prompt"] and [u["asset"] for u in back["uses"] if u.get("named")] == [violet["id"]]


def test_after_an_edit_of_the_prompt_a_model_switch_drops_what_the_studio_placed(client, monkeypatch):
    project, violet, plan = plan_with_violet(client, monkeypatch)
    [step] = plan["steps"]
    edited = client.post("/api/agent/step", json={"step": step, "change": {"prompt": step["prompt"] + " Slowly."}}).json()
    assert "named_prompt" not in edited and [u["asset"] for u in edited["uses"] if u.get("named")] == [violet["id"]]
    switched = client.post("/api/agent/step", json={"step": edited, "change": {"workflow": "video/@kling_4_0"}})
    assert switched.status_code == 200, switched.text   # never "can't take Violet": the user did not give her
    assert not [u for u in switched.json()["uses"] if u.get("named")]


def test_an_entry_named_like_a_tag_is_never_placed_for_it(client, monkeypatch):
    me = register(client)
    project = client.post("/api/projects", json={"name": "Film"}).json()["id"]
    add(client, picture(client, me["id"], "i", project=project), "Image1", "character", False, project)
    model(monkeypatch, client, {"thought": "", "reply": "One shot.",
                                "steps": [dict(STEP, prompt="The woman in @Image1 waves.")]})
    [step] = client.post("/api/agent/plan", json={"instruction": "wave", "project_id": project}).json()["steps"]
    assert "@Image1" in step["prompt"] and not [u for u in step["uses"] if u.get("named")]
