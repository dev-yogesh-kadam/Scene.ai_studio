"""Task 51B: Draft, Standard or Final (scene/making.py): the message wins for that message, then the brief; the server
fills in the resolution, quality and variations a step leaves open and never what was set by hand or named; the
automatic check follows the choice; no model question; an organization on ComfyUI models only is never given a paid
model."""

import json

from scene import aftercare, agent, making
from scene.db import as_everyone
from conftest import a_job
from orgs_help import into_quick
from test_agent_conversation import STEP
from test_agent_review import PASSED, made
from test_agent_shots import hosted
from test_api import register
from test_brief import save
from test_core import module_of
from test_sharing import setup
from test_task50_checks import counting, entry, planned, row
from test_org_models import PAID_IMAGE, choose, studio  # noqa: F401 (studio: a fixture)

SCHEMA = {"resolutions": [480, 720, 1080], "options": [
    {"id": "quality", "label": "Quality", "default": "medium",
     "choices": [{"id": "low"}, {"id": "medium"}, {"id": "high"}]}], "controls": []}


def test_the_message_wins_then_the_brief_then_standard():
    assert making.choice({}, "make a reel") == "standard"
    assert making.choice({"make": "final"}, "make a reel") == "final"
    assert making.choice({"make": "final"}, "just a quick test of the dog") == "draft"
    assert making.choice({"make": "draft"}, "this is the final, make it shine") == "final"
    assert making.choice({}, "now put together the final cut") == "standard"   # the cut of the film is no choice
    assert making.choice({"make": "nonsense"}, "") == "standard"
    assert agent.is_draft({"make": "draft"}) and not agent.is_draft({"make": "final"})


def test_each_choice_fills_only_what_the_step_leaves_open():
    step = {"tool": "generate", "workflow": "video/x", "prompt": "a dog"}
    draft = making.fill(SCHEMA, step, "draft")
    assert draft["resolution"] == 480 and draft["choices"] == [{"setting": "quality", "value": "low"}] and draft["variations"] == 1
    final = making.fill(SCHEMA, step, "final")
    assert final["resolution"] == 1080 and final["choices"] == [{"setting": "quality", "value": "high"}] and "variations" not in final
    assert making.fill(SCHEMA, step, "standard") is step
    # what the user named (or set by hand on the card) is kept
    named = dict(step, resolution=720, choices=[{"setting": "quality", "value": "medium"}], variations=3)
    assert making.fill(SCHEMA, named, "final") == named
    assert making.fill(SCHEMA, named, "draft")["resolution"] == 720 and making.fill(SCHEMA, named, "draft")["variations"] == 1
    # a model with no quality setting and no resolutions: nothing to fill but the variations
    assert making.fill({"resolutions": [], "options": [], "controls": []}, step, "final") == step


def plan_in(client, monkeypatch, module, instruction, step, run):
    hosted(monkeypatch, client, {"tool": "finish", "reply": "One shot.", "steps": [step]})
    found = client.post("/api/agent/plan", json={"instruction": instruction, "run": run, "project_id": module})
    assert found.status_code == 200, found.text
    return found.json()


def test_the_plan_is_made_as_the_brief_or_the_message_says_and_a_hand_set_resolution_is_kept(client, monkeypatch):
    ada, film = setup(client)
    one = module_of(client, film)
    open_step = {k: v for k, v in STEP.items() if k != "resolution"}
    standard = plan_in(client, monkeypatch, one, "a dog in the park", open_step, "tab1")
    [shot] = standard["steps"]
    choices = shot["menu"]["resolutions"]
    lowest, highest = min(r["value"] if isinstance(r, dict) else r for r in choices), \
        max(r["value"] if isinstance(r, dict) else r for r in choices)
    assert standard["making"] == "standard" and shot["settings"]["making"] == "standard"
    assert save(client, film, "project", {"make": "draft"}, 0).status_code == 200
    draft = plan_in(client, monkeypatch, one, "a dog in the park", open_step, "tab2")
    assert draft["making"] == "draft" and draft["steps"][0]["current"]["resolution"] == lowest
    assert draft["steps"][0]["settings"]["making"] == "draft"
    final = plan_in(client, monkeypatch, one, "this is the final version", open_step, "tab3")   # the message wins
    assert final["making"] == "final" and final["steps"][0]["current"]["resolution"] == highest
    assert final["total"] >= draft["total"]   # Final's higher price is on the card before Approve
    kept = plan_in(client, monkeypatch, one, "this is the final version, at {}p".format(lowest), dict(open_step, resolution=lowest), "tab4")
    assert kept["steps"][0]["current"]["resolution"] == lowest   # named in the message: never changed


def _job_for(client, me, item, job_id):
    settings = json.loads(row(client, item)["settings"])
    a_job(client.app.state.db, job_id, me["id"], "video/@seedance_2_5")
    with as_everyone():
        client.app.state.db.run("UPDATE generations SET job_id = ? WHERE id = ?", (job_id, item))
    return {"id": job_id, "user_id": me["id"], "settings": settings, "project_id": row(client, item)["project_id"],
            "seconds_requested": None, "org_id": None}


def test_the_automatic_check_follows_the_choice(client, monkeypatch):
    me = register(client)
    seen = counting(monkeypatch, client, PASSED)
    # Draft: a picture that could be compared is not checked
    still = into_quick(client, made(client, me["id"], "Meera at the door", kind="image"))
    entry(client, me["id"], row(client, still)["project_id"], "Meera", "character")
    planned(client, still, making="draft")
    assert client.portal.call(aftercare.after, client.app.state, _job_for(client, me, still, "j51a"), 0) is None
    assert seen["calls"] == 0
    # Final: a clip with nothing to compare it with is checked all the same
    clip = into_quick(client, made(client, me["id"], "Walk home"))
    planned(client, clip, making="final")
    assert client.portal.call(aftercare.after, client.app.state, _job_for(client, me, clip, "j51b"), 0)["by"] == "auto"
    assert seen["calls"] == 1
    # Standard (and a job from before the choice): a clip is not checked, as before
    other = into_quick(client, made(client, me["id"], "Walk back"))
    planned(client, other)
    assert client.portal.call(aftercare.after, client.app.state, _job_for(client, me, other, "j51c"), 0) is None


def test_on_comfyui_models_only_no_paid_model_is_offered_and_no_card_asks_the_model(client, studio, monkeypatch):
    from test_skills_37b import turn
    ref, film = studio
    choose(client, ref, "comfyui")
    card = {"tool": "finish", "reply": "Which model?", "questions": [
        {"text": "Which image model?", "options": ["Flux test", "Nano Banana Pro"], "default": "Flux test"}]}
    plan, _, seen = turn(client, monkeypatch, "make a picture of a red car", main=[card, card], project_id=film)
    told = "\n".join(m["content"] for call in seen for m in call)
    assert "do not spend a question on which picture model to use: use Flux test" in told
    assert plan["question"] is None and not plan["questions"]
    assert "Nano Banana Pro" not in json.dumps(plan.get("steps") or [])
    paid = {"tool": "finish", "reply": "One picture.", "steps": [{"tool": "generate", "workflow": PAID_IMAGE, "name": "Car",
                                                                   "prompt": "A red car."}]}
    plan, _, _ = turn(client, monkeypatch, "make a picture of a red car", main=[paid, paid, paid], project_id=film)
    assert all(s.get("settings", {}).get("workflow") != PAID_IMAGE for s in plan["steps"] if s.get("settings"))



def test_a_paid_model_the_agent_named_itself_is_never_offered(client, studio, monkeypatch):
    """Review finding 2: only the user's own words and pins open a paid model. The agent said "only Kling 4.0 can, 120
    credits", the user said no: Kling stays held back. The user naming it opens it."""
    from test_org_models import agent_turn
    ref, film = studio
    choose(client, ref, "both")
    catalog = client.app.state.catalog
    real = catalog.load

    async def load(workflow_id, *a, **k):
        found = await real(workflow_id, *a, **k)
        if workflow_id == "video/@kling_4_0":   # a paid model here
            found = json.loads(json.dumps(found))
            found.setdefault("profile", {}).setdefault("provider", {}).setdefault("limits", {})["paid"] = True
        return found
    monkeypatch.setattr(catalog, "load", load)
    offered = lambda seen: '"video/@kling_4_0"' in seen["message"]   # in "Workflows", the models it plans on
    seen, _ = agent_turn(client, monkeypatch, {"instruction": "make a kite video", "project_id": film})
    assert not offered(seen)
    history = [{"instruction": "a video of a red kite", "reply": "Only Kling 4.0 can make this, for 120 credits."}]
    seen, _ = agent_turn(client, monkeypatch, {"instruction": "no", "project_id": film, "history": history})
    assert not offered(seen)
    seen, _ = agent_turn(client, monkeypatch, {"instruction": "yes, make it with Kling 4.0", "project_id": film,
                                               "history": history})
    assert offered(seen)


def test_draft_as_a_verb_and_a_negated_wish_are_no_choice():
    """Review finding 5."""
    assert making.choice({}, "draft a script and make the video") == "standard"
    assert making.choice({}, "no need for best quality") == "standard"
    assert making.choice({}, "make it as a draft") == "draft"
    assert making.choice({}, "do not make a draft, this is the final version") == "final"


def test_a_part_that_is_gone_is_said_once_in_the_session():
    """Review finding 6: a Draft (or a brief) that no longer applies is told, not left to hold in the session."""
    seen = agent.fingerprints([("making", "Draft ..."), ("brief", "The brief ..."), ("message", "a")])
    said = agent.follow_up([("message", "now a normal one")], seen)
    assert "Standard again" in said and "The brief no longer applies" in said
    assert "Standard again" not in agent.follow_up([("message", "b")], agent.fingerprints([("message", "a")]))


def test_a_resolution_named_as_words_is_kept():
    """Review finding 7: "1080p" is a resolution the step names."""
    assert making.fill(SCHEMA, {"resolution": "720p"}, "final")["resolution"] == 720
    assert making.fill(SCHEMA, {"resolution": "1080"}, "draft")["resolution"] == 1080


def test_second_look_words_and_sizes():
    """Master 3's second look: "a draft of ..." is Draft, its negation is not, a rough cut is no Draft; "4k" and
    "1920x1080" are resolutions the step names."""
    assert making.choice({}, "make a draft of the video") == "draft"
    assert making.choice({}, "no need for a draft") == "standard"
    assert making.choice({}, "make a rough cut of the film") == "standard"
    assert making.fill(SCHEMA, {"resolution": "4k"}, "draft")["resolution"] == "4k"
    assert making.fill(SCHEMA, {"resolution": "1920x1080"}, "draft")["resolution"] == 1080


def test_a_paid_model_the_user_named_long_ago_stays_open(client, studio, monkeypatch):
    """Master 3's second look: the user's own naming counts however long the conversation is (not only the last 40)."""
    from test_org_models import agent_turn
    ref, film = studio
    choose(client, ref, "both")
    catalog = client.app.state.catalog
    real = catalog.load

    async def load(workflow_id, *a, **k):
        found = await real(workflow_id, *a, **k)
        if workflow_id == "video/@kling_4_0":
            found = json.loads(json.dumps(found))
            found.setdefault("profile", {}).setdefault("provider", {}).setdefault("limits", {})["paid"] = True
        return found
    monkeypatch.setattr(catalog, "load", load)
    history = [{"instruction": "make it with Kling 4.0", "reply": "Sure."}] + \
        [{"instruction": "next shot {}".format(n), "reply": "Done."} for n in range(agent.MAX_HISTORY + 5)]
    seen, _ = agent_turn(client, monkeypatch, {"instruction": "one more", "project_id": film, "history": history})
    assert '"video/@kling_4_0"' in seen["message"]
