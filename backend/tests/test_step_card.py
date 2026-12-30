"""The settings on an approval card (Task 12 Part 1, api/step_card.py): every step's model, exact ratio, sound,
resolution and length, each changed on a model with a sound switch, one that always makes sound, one that never does,
and MiniMax H3; what is saved, the price, and what is sent to the model. A model change never drops a reference in
silence, and approval is never charged more than the card showed."""

from orgs_help import org_balance  # Task 5: credits are an organization's
from orgs_help import set_credits  # Task 5: credits are an organization's
import pytest

import studio_models
from scene.comfy import workflows
from scene.providers import workflows as provider_workflows
from scene.providers.openrouter import MODELS as OPENROUTER, OpenRouter
from test_api import register

SEEDANCE, KLING = "video/@seedance_2_5", "video/@kling_4_0"
ALWAYS, NEVER, SEEDANCE_20 = "video/@always_sound", "video/@never_sound", "video/@seedance_2_0"
H3 = "video/@h3_all_in_one"

# Agent tests written before organizations: their requests that name no project go to Quick creations (conftest.in_quick)
pytestmark = pytest.mark.usefixtures("in_quick")

SAID = 'She turns and says "We are late again, come on."'


def _always(model_id, name, sound):
    """A video model with no sound switch: it always makes sound (limits.sound "yes"), or never ("none"), as
    OpenRouter's models without a switch are offered (providers/openrouter.py _clip_model)."""
    model = studio_models._video(model_id, name, (4, 12), ("480p", "720p"), ("16:9", "9:16", "1:1", "4:3", "3:4"), refs=4)
    del model["input_schema"]["properties"]["sound"]
    model["limits"]["sound"] = sound
    model["limits"]["seconds"]["allowed"] = [4, 6, 8, 10, 12] if sound == "yes" else None
    if sound != "yes":
        del model["limits"]["seconds"]["allowed"]
    return model


# MiniMax H3 as a ComfyUI provider offers it (its own graph, providers/workflows._comfy): run by the fake provider here,
# which is sent the graph, so its sound nodes can be read as they go out.
H3_MODEL = {"id": "h3_all_in_one", "name": "MiniMax H3", "capability": "text_to_video", "best_for": "Video with sound.",
            "input_schema": {"type": "object", "x-comfy": "h3_all_in_one"}, "limits": {},
            "pricing": {"unit": "second", "by": None, "credits": 3}, "typical_seconds": 120, "can_cancel": False}
EXTRA = [_always("always_sound", "Always Sound", "yes"), _always("never_sound", "Never Sound", "none"),
         studio_models._video("seedance_2_0", "Seedance 2.0", (4, 15), ("480p", "720p"), ("16:9", "9:16"), refs=2), H3_MODEL]


@pytest.fixture
def studio(client):
    """The test studio with its models and three more: one always with sound, one never, a second Seedance with room
    for 2 reference pictures."""
    client.fake = studio_models.install(client.app.state, models=studio_models.MODELS + EXTRA)
    register(client)
    set_credits(client.app.state.db, 100000)
    return client


def planned(client, monkeypatch, *proposals):
    async def fake_ask(system, message, workflow_ids, history=()):
        return {"reply": "Here.", "steps": [dict({"tool": "generate", "name": "Shot {}".format(n + 1)}, **p) for n, p in enumerate(proposals)]}
    monkeypatch.setattr(client.app.state.agent, "ask", fake_ask)
    return client.post("/api/agent/plan", json={"instruction": "Make the shots"}).json()["steps"]


def shot(workflow=SEEDANCE, **more):
    return dict({"workflow": workflow, "prompt": "She walks down a wet street.", "duration": 6, "resolution": 480,
                 "orientation": "landscape"}, **more)


def change(client, step, **what):
    return client.post("/api/agent/step", json={"step": step, "change": what})


def sent(client, step):
    """The model's input as a job of this step sends it (providers/workflows.provider_input, as jobs.py does)."""
    wf = provider_workflows.build(next(dict(m, model_id=m["id"]) for m in studio_models.MODELS + EXTRA[:3]
                                       if m["id"] == provider_workflows.model_id_of(step["settings"]["workflow"])))
    graph, _ = workflows.build_prompt(wf, dict(step["settings"], clips=1))
    return provider_workflows.provider_input(wf, graph)


@pytest.mark.no_models
def test_every_setting_is_on_the_card_with_what_the_model_really_has(studio, monkeypatch):
    step = planned(studio, monkeypatch, shot())[0]
    menu, current = step["menu"], step["current"]
    assert current == {"orientation": "landscape", "ratio": "16:9", "resolution": 480, "duration": 6, "sound": "off"}
    assert menu["ratios"] == ["16:9", "9:16", "1:1"] and menu["durations"] == list(range(4, 31))
    assert menu["resolutions"] == [480, 720, 1080]
    assert menu["sound"] == {"mode": "switch", "choices": [{"id": "on", "label": "With sound"}, {"id": "off", "label": "Silent"}]}
    # planned: those that can't make the step greyed with why, and no prices (they come when the menu is opened)
    models = {w["id"]: w for w in menu["workflows"]}
    assert models["video/@lip_sync"]["why"] and not any("credits" in w for w in menu["workflows"])
    assert "why" not in models[KLING] and "why" not in models[ALWAYS]
    # opened: each priced for this step as approving it would charge it, or why it can't
    opened = studio.post("/api/agent/step/menu", json={"step": step}).json()["models"]
    assert opened[SEEDANCE]["credits"] == step["credits"] and opened[KLING]["credits"] > 0
    assert "credits" not in opened["video/@lip_sync"] and opened["video/@lip_sync"]["why"]
    assert opened[ALWAYS]["credits"] > 0 and opened[NEVER]["credits"] > 0
    # each price is what the card shows once that model is chosen
    assert change(studio, step, workflow=KLING).json()["credits"] == opened[KLING]["credits"]
    assert studio.post("/api/agent/step/menu", json={"step": {"settings": {}}}).status_code == 400


@pytest.mark.no_models
def test_a_switch_model_each_setting_is_saved_priced_and_sent(studio, monkeypatch):
    step = planned(studio, monkeypatch, shot())[0]
    loud = change(studio, step, sound="on").json()
    assert loud["current"]["sound"] == "on" and loud["settings"]["options"]["sound"] == "on"
    assert sent(studio, loud)["sound"] is True
    quiet = change(studio, loud, sound="off").json()
    assert quiet["current"]["sound"] == "off" and sent(studio, quiet)["sound"] is False
    assert quiet["credits"] == loud["credits"]   # this model costs the same silent: the server's price, never a guess
    tall = change(studio, quiet, ratio="1:1").json()
    assert tall["current"]["ratio"] == "1:1" and sent(studio, tall)["aspect_ratio"] == "1:1"
    bigger = change(studio, tall, resolution=1080).json()
    assert bigger["current"]["resolution"] == 1080 and sent(studio, bigger)["resolution"] == "1080p" and bigger["credits"] > tall["credits"]
    longer = change(studio, bigger, duration=20).json()
    assert longer["current"]["duration"] == 20 and sent(studio, longer)["duration"] == 20 and longer["credits"] > bigger["credits"]
    assert longer["current"]["sound"] == "off" and longer["current"]["ratio"] == "1:1"   # each change keeps the others


@pytest.mark.no_models
def test_the_switch_reaches_openrouter_as_generate_audio():
    """OpenRouter's body for a switch model: generate_audio as the Sound option says; a model with no switch sends none."""
    switch = next(k for k, m in OPENROUTER.items() if m.get("sound") == "switch" and "16:9" in m["shapes"] and not m.get("needs"))
    entry = OPENROUTER[switch]
    base = {"prompt": "A lighthouse.", "duration": entry["lengths"][0], "resolution": entry["resolutions"][0], "aspect_ratio": "16:9"}
    assert OpenRouter().body(switch, dict(base, sound=False))["generate_audio"] is False
    assert OpenRouter().body(switch, dict(base, sound=True))["generate_audio"] is True
    for kind in ("always", "none"):
        other = next(k for k, m in OPENROUTER.items() if m.get("sound") == kind and not m.get("needs") and not m.get("off"))
        entry = OPENROUTER[other]
        body = OpenRouter().body(other, {"prompt": "A lighthouse.", "duration": entry["lengths"][0],
                                         "resolution": entry["resolutions"][0], "aspect_ratio": entry["shapes"][0]})
        assert "generate_audio" not in body


@pytest.mark.no_models
def test_a_model_that_always_or_never_makes_sound_has_no_switch_and_says_so(studio, monkeypatch):
    loud, mute = planned(studio, monkeypatch, shot(ALWAYS, prompt=SAID), shot(NEVER, prompt=SAID))
    assert loud["menu"]["sound"] == {"mode": "always", "label": "Always with sound"} and loud["current"]["sound"] == "always"
    assert mute["menu"]["sound"] == {"mode": "never", "label": "No sound"} and mute["current"]["sound"] == "never"
    assert mute["silent_words"] is True and loud["silent_words"] is False   # the words said in a shot with no sound
    assert "sound" not in sent(studio, loud) and "sound" not in sent(studio, mute)
    refused = change(studio, loud, sound="off")
    assert refused.status_code == 400 and "always makes sound" in refused.json()["detail"]
    # 4:3 and 3:4 where the model has them, sent as they are
    wide = change(studio, loud, ratio="4:3").json()
    assert loud["menu"]["ratios"] == ["16:9", "9:16", "1:1", "4:3", "3:4"] and wide["current"]["ratio"] == "4:3"
    assert sent(studio, wide)["aspect_ratio"] == "4:3"
    # a model of a few lengths only: each of them on the menu, and a length it does not take is the nearest
    assert loud["menu"]["durations"] == [4, 6, 8, 10, 12]
    tall = change(studio, mute, ratio="3:4", resolution=720, duration=11).json()
    assert tall["current"] == dict(tall["current"], ratio="3:4", resolution=720, duration=11)
    assert sent(studio, tall)["aspect_ratio"] == "3:4" and sent(studio, tall)["resolution"] == "720p"
    assert tall["credits"] > mute["credits"]


@pytest.mark.no_models
def test_silent_with_words_to_say_is_said_on_the_card(studio, monkeypatch):
    step = planned(studio, monkeypatch, shot(prompt=SAID))[0]
    assert step["current"]["sound"] == "off" and step["silent_words"] is True
    assert change(studio, step, sound="on").json()["silent_words"] is False


@pytest.mark.no_models
def test_a_new_model_keeps_what_it_can_and_says_the_nearest(studio, monkeypatch):
    step = planned(studio, monkeypatch, shot())[0]
    step = change(studio, step, sound="on", ratio="1:1", duration=20, resolution=1080).json()
    kling = change(studio, step, workflow=KLING).json()
    assert kling["settings"]["workflow"] == KLING and kling["settings"]["options"]["sound"] == "on"   # the sound kept
    assert kling["current"]["duration"] == 15 and kling["current"]["ratio"] in ("16:9", "9:16")
    assert kling["current"]["resolution"] == 1080
    said = " ".join(kling["adjusted"])
    assert "20 s isn't possible on Kling 4.0, so it is 15 s." in said and "Kling 4.0 has no 1:1" in said
    never = change(studio, step, workflow=NEVER).json()
    assert never["current"]["sound"] == "never" and "Never Sound makes no sound." in never["adjusted"]
    assert never["current"]["resolution"] == 720 and "Never Sound has no 1080p, so it is made at 720p." in never["adjusted"]
    always = change(studio, change(studio, step, sound="off").json(), workflow=ALWAYS).json()
    assert "Always Sound always makes sound." in always["adjusted"]
    assert always["current"]["duration"] == 12   # 20 s: the longest of 4, 6, 8, 10, 12
    # the planned step's own fields stay: its shot, proposal and camera
    assert kling["shot_id"] == step["shot_id"] and kling["settings"]["shot"] == step["settings"]["shot"]
    assert kling["proposal"] == step["proposal"] and kling["settings"]["placement_group"] == step["settings"]["placement_group"]


@pytest.mark.no_models
def test_a_model_change_keeps_two_references_in_order_or_is_refused_by_name(studio, monkeypatch):
    step = planned(studio, monkeypatch, shot(prompt="@Image1 walks into @Image2."))[0]
    uses = [{"id": 11, "name": "Hero", "kind": "image", "label": "Reference 1", "slot": "ref_1"},
            {"id": 12, "name": "Room", "kind": "image", "label": "Reference 2", "slot": "ref_2"}]
    step = dict(step, uses=uses)
    other = change(studio, step, workflow=SEEDANCE_20).json()
    assert [(u["name"], u["slot"]) for u in other["uses"] if not u.get("cast")] == [("Hero", "ref_1"), ("Room", "ref_2")]
    assert other["prompt"] == "@Image1 walks into @Image2."
    refused = change(studio, step, workflow=KLING)
    assert refused.status_code == 400
    assert refused.json()["detail"].startswith("Kling 4.0 can't take these 2 pictures: “Hero”, “Room”.")
    partly = dict(step, uses=[dict(uses[0], slot="4:image"), uses[1]])   # Kling has a picture slot 4, no reference list
    refused = change(studio, partly, workflow=KLING)
    assert refused.status_code == 400
    assert refused.json()["detail"].startswith("Kling 4.0 can take 1 of these 2 pictures, so “Room” would be left out.")
    menu = {w["id"]: w for w in other["menu"]["workflows"]}
    assert "Kling 4.0 can't take these 2 pictures" in menu[KLING]["why"] and "credits" not in menu[KLING]   # greyed, why
    opened = studio.post("/api/agent/step/menu", json={"step": other}).json()["models"]
    assert "Kling 4.0 can't take these 2 pictures" in opened[KLING]["why"] and opened[SEEDANCE_20]["credits"] > 0


@pytest.mark.no_models
def test_a_shot_that_starts_on_a_picture_keeps_its_shape(studio, monkeypatch):
    step = planned(studio, monkeypatch, shot())[0]
    started = dict(step, start={"id": 5, "name": "First"}, shape=[720, 1280])
    refused = change(studio, started, ratio="16:9")
    assert refused.status_code == 400 and "keeps that picture's shape" in refused.json()["detail"]
    assert change(studio, started, orientation="landscape").status_code == 400
    kept = change(studio, started, duration=8).json()
    assert kept["current"]["ratio"] == "9:16" and kept["current"]["duration"] == 8
    chained = dict(step, after={"step": 0}, shape=[1280, 720])
    assert change(studio, chained, ratio="9:16").status_code == 400
    follows = change(studio, chained, ratio="9:16", chained=True).json()   # the shot it starts on changed shape
    assert follows["current"]["ratio"] == "9:16"


@pytest.mark.no_models
def test_a_switched_off_resolution_is_not_offered(studio, monkeypatch):
    studio.app.state.credits.set_resolutions_off(SEEDANCE, ["1080"])
    step = planned(studio, monkeypatch, shot())[0]
    assert step["menu"]["resolutions"] == [480, 720]
    made = change(studio, step, resolution=1080).json()   # asked anyway: the next one allowed, said
    assert made["current"]["resolution"] == 720 and any("switched off" in n for n in made["adjusted"])


def h3(client, monkeypatch):
    from test_comfyui_provider import built
    real = client.app.state.catalog.load

    async def load(workflow_id):
        return built("h3_all_in_one") if workflow_id == H3 else await real(workflow_id)
    monkeypatch.setattr(client.app.state.catalog, "load", load)


def h3_nodes(step):
    """H3's sound nodes as the graph is sent: 506 (sound made), 408 (the voice track kept). The step's voice track is
    put in its slot, as Approve does (checks.ts)."""
    from test_comfyui_provider import built
    refs = {u["slot"]: {"comfy_name": "scene/{}.wav".format(u["id"])} for u in step.get("uses") or [] if u.get("slot") == "211:audio"}
    graph, _ = workflows.build_prompt(built("h3_all_in_one"), dict(step["settings"], clips=1, refs=refs))
    from scene.providers import comfyui
    return comfyui.number_of(graph, graph["506"]["inputs"]["value"]), comfyui.number_of(graph, graph["408"]["inputs"]["value"])


def test_h3_sound_on_off_and_its_own_voice_track(client, monkeypatch):
    register(client)
    h3(client, monkeypatch)
    from test_comfyui_provider import built
    schema = workflows.describe(built("h3_all_in_one"))
    proposal = {"tool": "generate", "workflow": H3, "name": "Talk", "prompt": SAID, "duration": 5, "orientation": "landscape",
                "resolution": 720}
    from scene import agent as agent_module
    settings, _ = agent_module.settings_for(schema, proposal, set(), None)
    # in the person's Quick creations: since 0039 a step is changed (and priced) only in a project of an organization
    from orgs_help import quick_id
    step = {"name": "Talk", "settings": dict(settings, project_id=quick_id(client)), "uses": [], "start": None, "after": None}
    on = change(client, step, sound="on").json()
    assert on["menu"]["sound"]["mode"] == "switch" and [c["id"] for c in on["menu"]["sound"]["choices"]] == ["on", "off"]
    assert on["menu"]["ratios"] == ["16:9", "9:16"] and on["current"]["ratio"] == "16:9"   # H3 has no 1:1
    assert h3_nodes(on) == (True, False)
    off = change(client, on, sound="off").json()
    assert off["current"]["sound"] == "off" and h3_nodes(off) == (False, False) and off["silent_words"] is True
    # its own voice track: offered only when the step has one
    refused = change(client, off, sound="own_voice")
    assert refused.status_code == 400 and "needs a voice track" in refused.json()["detail"]
    voiced = dict(off, uses=[{"id": 9, "name": "Line", "kind": "audio", "label": "Voice track", "slot": "211:audio"}])
    own = change(client, voiced, sound="own_voice").json()
    assert "own_voice" in [c["id"] for c in own["menu"]["sound"]["choices"]] and h3_nodes(own) == (True, True)
    portrait = change(client, own, ratio="9:16").json()
    assert portrait["settings"]["options"]["shape"] == "portrait" and portrait["current"]["sound"] == "own_voice"


@pytest.mark.no_models
def test_approval_right_after_a_change_is_charged_the_price_shown(studio, monkeypatch):
    studio.app.state.jobs.pause(True)
    step = planned(studio, monkeypatch, shot())[0]
    step = change(studio, step, resolution=1080, duration=10).json()
    before = org_balance(studio)
    plan = studio.post("/api/agent/plans", json={"steps": [step], "tab": "agent"}).json()
    assert plan["total"] == step["credits"]
    # a card that showed less than the real price is refused, nothing charged
    low = studio.post("/api/agent/plans/{}/approve".format(plan["id"]), json={"shown": step["credits"] - 1})
    assert low.status_code == 409 and "price increased" in low.json()["detail"]
    assert org_balance(studio) == before
    done = studio.post("/api/agent/plans/{}/approve".format(plan["id"]), json={"shown": step["credits"]})
    assert done.status_code == 200, done.text
    assert org_balance(studio) == before - step["credits"]


@pytest.mark.no_models
def test_an_old_saved_step_without_the_new_fields_still_changes_and_is_approved(studio, monkeypatch):
    studio.app.state.jobs.pause(True)
    step = planned(studio, monkeypatch, shot())[0]
    old = {k: v for k, v in step.items() if k not in ("adjusted", "silent_words")}
    old["menu"] = {k: v for k, v in step["menu"].items() if k in ("workflows", "shapes", "resolutions", "durations")}
    old["menu"]["workflows"] = [{k: w[k] for k in ("id", "title", "kind")} for w in old["menu"]["workflows"]]
    old["current"] = {k: step["current"][k] for k in ("orientation", "resolution", "duration")}
    made = change(studio, old, orientation="portrait").json()   # an older page sends the orientation
    assert made["current"]["ratio"] == "9:16" and made["current"]["orientation"] == "portrait"
    plan = studio.post("/api/agent/plans", json={"steps": [old], "tab": "agent"}).json()
    assert studio.post("/api/agent/plans/{}/approve".format(plan["id"])).status_code == 200   # no "shown": as before


@pytest.mark.no_models
def test_a_step_of_someone_elses_project_stays_a_404(studio, monkeypatch):
    from test_api import ADMIN
    step = planned(studio, monkeypatch, shot())[0]
    register(studio, name="Eve", email="eve@example.com", password="correct horse eve")   # with an organization of hers
    theirs = studio.post("/api/projects", json={"name": "Theirs"}).json()["id"]
    studio.post("/api/auth/login", json={"email": ADMIN["email"], "password": ADMIN["password"]})
    from scene.db import as_everyone
    with as_everyone():   # an ordinary account: a Studio admin is the Owner in every organization (Task 32)
        studio.app.state.db.run("UPDATE users SET role = 'user' WHERE email = ?", (ADMIN["email"],))
    other = dict(step, settings=dict(step["settings"], project_id=theirs))
    assert change(studio, other, duration=8).status_code == 404


# ---------------------------------------------------------------- approved, run, and sent to the model

def approved(client, step):
    """The step approved as the card shows it (its price as "shown"); returns (what the model was sent, what was
    charged), the job run by the fake provider."""
    import time
    before = org_balance(client)
    earlier = len([c for c in client.fake.calls if c["op"] == "start"])
    made = client.post("/api/agent/plans", json={"steps": [step], "tab": "agent"}).json()
    assert made["total"] == step["credits"], (made["total"], step["credits"])
    started = client.post("/api/agent/plans/{}/approve".format(made["id"]), json={"shown": step["credits"]})
    assert started.status_code == 200, started.text
    charged = before - org_balance(client)
    model = provider_workflows.model_id_of(step["settings"]["workflow"])
    until = time.time() + 20
    while time.time() < until:
        found = [c for c in [c for c in client.fake.calls if c["op"] == "start"][earlier:] if c["model"] == model]
        if found:
            return found[-1]["input"], charged
        time.sleep(0.05)
    raise AssertionError("{} was never started: {}".format(model, client.get("/api/jobs").json()))


@pytest.mark.no_models
def test_a_switch_model_approved_sends_what_the_card_says(studio, monkeypatch):
    step = planned(studio, monkeypatch, shot())[0]
    step = change(studio, change(studio, step, sound="on", ratio="1:1").json(), resolution=720, duration=9).json()
    sent, charged = approved(studio, step)
    assert (sent["sound"], sent["aspect_ratio"], sent["resolution"], sent["duration"]) == (True, "1:1", "720p", 9)
    assert charged == step["credits"]
    quiet = change(studio, planned(studio, monkeypatch, shot())[0], sound="off").json()
    assert approved(studio, quiet)[0]["sound"] is False


@pytest.mark.no_models
def test_an_always_model_approved_sends_no_switch_and_follows_its_settings(studio, monkeypatch):
    step = planned(studio, monkeypatch, shot(ALWAYS))[0]
    higher = change(studio, step, resolution=720).json()
    assert higher["credits"] > step["credits"]
    longer = change(studio, higher, duration=10, ratio="3:4").json()
    assert longer["credits"] > higher["credits"] and longer["current"]["duration"] == 10
    sent, charged = approved(studio, longer)
    assert "sound" not in sent and "generate_audio" not in sent
    assert (sent["aspect_ratio"], sent["resolution"], sent["duration"]) == ("3:4", "720p", 10) and charged == longer["credits"]


@pytest.mark.no_models
def test_a_never_model_approved_sends_no_sound(studio, monkeypatch):
    step = change(studio, planned(studio, monkeypatch, shot(NEVER))[0], ratio="4:3", duration=7).json()
    sent, charged = approved(studio, step)
    assert "sound" not in sent and (sent["aspect_ratio"], sent["resolution"], sent["duration"]) == ("4:3", "480p", 7)
    assert charged == step["credits"]


@pytest.mark.no_models
def test_h3_approved_sends_its_sound_nodes_and_is_charged_its_price(studio, monkeypatch):
    from scene.providers import comfyui
    step = planned(studio, monkeypatch, shot(H3, resolution=720))[0]
    assert step["menu"]["sound"]["mode"] == "switch" and step["current"]["sound"] == "on" and step["credits"] > 0
    longer = change(studio, step, duration=10).json()
    assert longer["credits"] > step["credits"]   # priced by its length
    quiet = change(studio, longer, sound="off", ratio="9:16").json()
    assert quiet["credits"] == longer["credits"] and quiet["current"]["ratio"] == "9:16"
    sent, charged = approved(studio, quiet)
    graph = sent["graph"]
    number = lambda node: comfyui.number_of(graph, graph[node]["inputs"]["value"])
    assert (number("506"), number("408")) == (False, False) and charged == quiet["credits"]
    loud = change(studio, planned(studio, monkeypatch, shot(H3))[0], sound="on").json()
    graph = approved(studio, loud)[0]["graph"]
    assert (comfyui.number_of(graph, graph["506"]["inputs"]["value"]), comfyui.number_of(graph, graph["408"]["inputs"]["value"])) == (True, False)


@pytest.mark.no_models
def test_a_card_change_keeps_its_notes_that_still_hold(studio, monkeypatch):
    step = change(studio, planned(studio, monkeypatch, shot())[0], ratio="1:1").json()
    kling = change(studio, step, workflow=KLING).json()
    assert "ratio" in kling["adjusted_by"]
    later = change(studio, kling, duration=9).json()   # the ratio left alone: its note still holds
    assert later["adjusted_by"]["ratio"] == kling["adjusted_by"]["ratio"] and later["adjusted"] == list(later["adjusted_by"].values())
    assert "ratio" not in change(studio, later, ratio="9:16").json()["adjusted_by"]   # changed again: gone
    noted = dict(step, resolution_note="1080p is switched off for this workflow, so it is made at 720p.")
    assert change(studio, noted, duration=8).json()["resolution_note"] == noted["resolution_note"]
