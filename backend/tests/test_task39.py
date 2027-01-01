"""Task 39 (36-models-and-token-use.md), Release 39A: the model question.

- Fix 1: the server checks every question card: an option naming a model not usable in this turn is never shown; the
  answer goes back once with the usable titles of that kind; if it comes back wrong again the server puts the usable ones
  in itself; a question with one option left is not shown (the one model is taken and said in one line).
- Fix 2: on "ComfyUI models only" nothing the model reads in a turn names a locked model (the rules' examples, the
  prompt guide's title, the skills' model tables).
- Fix 3: inside a Studio skill's run no turn is spent on which model; outside one both models are asked on one card.
- Fix 4: Anchor and Asset Designer name no paid picture model.

The model is always faked: no paid call is made."""

import json

import pytest

from scene import agent, agent_tools, model_cards, prompters, skills

pytestmark = pytest.mark.usefixtures("in_quick")

MODELS = [{"id": "video/@h3", "title": "MiniMax H3", "kind": "video"},
          {"id": "video/@fasth3", "title": "FastH3", "kind": "video"},
          {"id": "video/@seedance_2_5", "title": "Seedance 2.5", "kind": "video"},
          {"id": "image/@ideogram_4_6", "title": "Ideogram 4.6", "kind": "image"},
          {"id": "image/@z_image", "title": "Z-Image Turbo", "kind": "image"},
          {"id": "image/@flux3_klein", "title": "FLUX 3 Image Klein", "kind": "image"},
          {"id": "image/@flux_3_image_klein", "title": "FLUX 3 Image Klein Cloud", "kind": "image"},
          {"id": "image/@flux_3_image", "title": "FLUX 3 Image", "kind": "image"}]
LOCKED = {"video/@seedance_2_5", "image/@flux_3_image_klein", "image/@flux_3_image"}
USABLE = {m["id"] for m in MODELS} - LOCKED
OFFERS = [{"id": m["id"], "title": m["title"], "makes": m["kind"]} for m in MODELS if m["id"] in USABLE]


def card(*options, text="Which image model for the key stills?", default=""):
    return {"text": text, "options": list(options), "default": default or options[0]}


# ---------------------------------------------------------------- fix 1: the card check (pure)

def test_an_option_naming_a_locked_model_is_found_and_the_longest_name_wins():
    assert model_cards.locked_options(card("FLUX 3 Image", "Ideogram 4.6"), MODELS, USABLE) == [("FLUX 3 Image", MODELS[7])]
    # the ComfyUI "FLUX 3 Image Klein" is usable; its paid "Cloud" namesake is not
    assert model_cards.locked_options(card("FLUX 3 Image Klein", "Ideogram 4.6"), MODELS, USABLE) == []
    assert model_cards.locked_options(card("FLUX 3 Image Klein Cloud", "Z-Image Turbo"), MODELS, USABLE)[0][1]["id"] == \
        "image/@flux_3_image_klein"
    assert model_cards.locked_options(card("Upbeat", "Calm", text="Music?"), MODELS, USABLE) == []


def test_a_locked_option_is_sent_back_once_with_the_usable_titles_of_its_kind():
    said = model_cards.send_back({"questions": [card("FLUX 3 Image", "Ideogram 4.6")]}, MODELS, USABLE, OFFERS)
    assert "“FLUX 3 Image”" in said and "Ideogram 4.6, Z-Image Turbo, FLUX 3 Image Klein" in said
    assert "Seedance" not in said
    assert model_cards.send_back({"questions": [card("Ideogram 4.6", "Z-Image Turbo")]}, MODELS, USABLE, OFFERS) == ""
    assert model_cards.send_back({"question": card("Seedance 2.5", "MiniMax H3", text="Which video model?")},
                                 MODELS, USABLE, OFFERS).count("MiniMax H3, FastH3") == 1


def test_the_server_puts_the_usable_ones_in_when_it_comes_back_wrong():
    answer = {"reply": "Pick one.", "questions": [card("FLUX 3 Image", "Ideogram 4.6", default="Ideogram 4.6"),
                                                   card("Upbeat", "Calm", text="Music?")]}
    done = model_cards.fix_cards(answer, MODELS, USABLE, OFFERS)
    assert done and done.said == [] and done.taken == []                     # nothing said: the card stays a card
    fixed, music = answer["questions"]
    assert fixed["options"] == ["Ideogram 4.6", "Z-Image Turbo", "FLUX 3 Image Klein"] and fixed["default"] == "Ideogram 4.6"
    assert len(fixed["details"]) == 3
    assert music["options"] == ["Upbeat", "Calm"]
    assert answer["reply"] == "Pick one."


def test_one_usable_model_left_is_taken_said_in_one_line_and_kept_in_direction():
    offers = [o for o in OFFERS if o["id"] != "image/@z_image" and o["id"] != "image/@flux3_klein"]
    usable = {o["id"] for o in offers}
    assert "Only Ideogram 4.6 can make pictures here" in model_cards.send_back(
        {"question": card("FLUX 3 Image", "Ideogram 4.6")}, MODELS, usable, offers)
    answer = {"reply": "Before the shots, two stills.", "question": card("FLUX 3 Image", "Ideogram 4.6"), "direction": "Brief: rain"}
    done = model_cards.fix_cards(answer, MODELS, usable, offers)
    assert done.said == ["I'll use Ideogram 4.6 for the pictures."] and answer["question"] is None
    assert done.taken == [("image", offers[-1] | {"pick_when": ""})] or done.taken[0][1]["id"] == "image/@ideogram_4_6"
    assert "Go on with the work now" in model_cards.go_on(done) and "Image model: image/@ideogram_4_6" in model_cards.go_on(done)
    assert answer["reply"].endswith("I'll use Ideogram 4.6 for the pictures.")
    assert answer["direction"] == "Brief: rain\nImage model: image/@ideogram_4_6"
    none = {"question": card("FLUX 3 Image", "A sketch")}
    assert model_cards.fix_cards(none, MODELS, {"video/@h3"}, OFFERS[:1]).said == [
        "No picture model can be used here, so I left that question out."]


def test_a_locked_name_in_the_cards_words_or_beside_a_usable_one_is_caught():
    beside = card("Ideogram 4.6 or FLUX 3 Image", "Z-Image Turbo")
    assert model_cards.locked_options(beside, MODELS, USABLE)[0][0] == "Ideogram 4.6 or FLUX 3 Image"
    worded = {"text": "FLUX 3 Image or another picture model?", "options": ["Ideogram 4.6", "Z-Image Turbo"],
              "details": ["Sharp type", "Fast"]}
    assert "“FLUX 3 Image”" in model_cards.send_back({"question": worded}, MODELS, USABLE, OFFERS)
    answer = {"reply": "FLUX 3 Image would be best. Pick one below.", "question": dict(worded)}
    done = model_cards.fix_cards(answer, MODELS, USABLE, OFFERS)
    assert done and answer["question"]["text"] == "Which picture model?" and "FLUX 3 Image\"" not in json.dumps(answer)
    assert "FLUX 3 Image or" not in json.dumps(answer)
    assert answer["reply"] == "Pick one below."
    # a locked model the user named may be named in the reply (to say why it can't be used), never on the card
    named = {"reply": "FLUX 3 Image is a paid model. Pick one below.", "question": card("FLUX 3 Image", "Ideogram 4.6")}
    model_cards.fix_cards(named, MODELS, USABLE, OFFERS, named=["image/@flux_3_image"])
    assert named["reply"].startswith("FLUX 3 Image is a paid model.") and "FLUX 3 Image" not in named["question"]["options"]
    # a reply that names a switched-off model beside a fine card is left alone
    fine = {"reply": "Veo is off. FLUX 3 Image too.", "question": card("Ideogram 4.6", "Z-Image Turbo")}
    assert not model_cards.fix_cards(fine, MODELS, USABLE, OFFERS) and fine["reply"] == "Veo is off. FLUX 3 Image too."


# ---------------------------------------------------------------- fix 3: no model question in a skill's run (pure)

def test_in_a_skills_run_the_model_question_is_sent_back_with_the_model_to_use():
    asked = {"questions": [card("Ideogram 4.6", "Z-Image Turbo"), card("Upbeat", "Calm", text="Music?")]}
    said = model_cards.send_back(asked, MODELS, USABLE, OFFERS, skill_run=True)
    assert "do not spend a question on which picture model" in said and "Ideogram 4.6 (image/@ideogram_4_6)" in said
    video = model_cards.send_back({"question": card("FastH3", "MiniMax H3", text="Which video model?")}, MODELS, USABLE, OFFERS,
                                  skill_run=True)
    assert "use MiniMax H3 (video/@h3), the recommended video model" in video
    pinned = model_cards.send_back(asked, MODELS, USABLE, OFFERS, skill_run=True, pins=["image/@z_image"])
    assert "Z-Image Turbo (image/@z_image), the model the user pinned" in pinned
    settled = model_cards.send_back(asked, MODELS, USABLE, OFFERS, skill_run=True, direction="Image model: image/@flux3_klein")
    assert "FLUX 3 Image Klein (image/@flux3_klein), the model this conversation settled" in settled
    # outside a run the same card is a fair question; in a run, one that doesn't ask which model is too
    assert model_cards.send_back(asked, MODELS, USABLE, OFFERS) == ""
    same = {"question": card("Ideogram 4.6", "Z-Image Turbo", text="Which one looks closer to the brief?")}
    assert model_cards.send_back(same, MODELS, USABLE, OFFERS, skill_run=True) == ""


def test_in_a_skills_run_the_server_takes_the_model_itself_the_second_time():
    answer = {"reply": "Two stills first.", "questions": [card("Ideogram 4.6", "Z-Image Turbo"), card("Upbeat", "Calm", text="Music?")]}
    done = model_cards.fix_cards(answer, MODELS, USABLE, OFFERS, skill_run=True)
    assert done.said == ["I'll use Ideogram 4.6 for the pictures."]
    assert [q["text"] for q in answer["questions"]] == ["Music?"]
    assert answer["direction"] == "Image model: image/@ideogram_4_6"


def test_the_skill_run_is_a_studio_header_skills_run_only():
    assert model_cards.in_skill_run([{"id": "ad-film"}], "t1", True)
    assert model_cards.in_skill_run([{"id": "product-ad"}], "t1", True)                 # an old id is its new one
    assert not model_cards.in_skill_run([{"id": "ad-film"}], "", True)
    assert not model_cards.in_skill_run([{"id": "look-book"}], "t1", True)
    assert set(model_cards.RUN_SKILLS) == {"story-to-screen", "ad-film", "reel", "image-set", "motion-graphics"}


def test_the_rules_say_no_model_question_in_a_run_and_both_models_on_one_card():
    # Task 51B: no model question in a run or outside one (the user approved it on 29 December)
    rules = agent.system()
    assert "Never ask which model" in rules and "in a Studio skill's run or outside one" in rules
    assert "approval card's model menu" in rules and "Never a paid model on your own" in rules
    assert "What resolution?" not in rules


# ---------------------------------------------------------------- fix 2: no locked name in what the model reads

PAID_NAMES = ("Seedance", "Kling", "Seedream", "Nano Banana", "Veo", "FLUX 3", "GPT Image", "Gemini", "Grok", "Runway")


def test_the_rules_tools_and_the_general_prompt_guide_name_no_paid_model():
    fixed = agent.system() + agent.TOOL_RULES + json.dumps(agent_tools.TOOLS)
    for name in PAID_NAMES:
        assert name not in fixed, name
    general = next(g for g in prompters.load() if g["id"] == "generation")
    for name in PAID_NAMES:
        assert name not in general["title"] and name not in general["text"], name


def test_a_skills_model_table_loses_the_rows_of_locked_models_only():
    text = skills.find("story-to-screen")["text"]
    locked = ["Seedance 2.5", "Seedance 2.0", "Veo 3.1", "Muse Video 2", "Hailuo 2.3", "Mischief 2", "Mischief 1", "FLUX 3 Video"]
    usable = ["MiniMax H3", "Ideogram 4.6", "FLUX 3 Image Klein"]   # a usable FLUX keeps no locked FLUX row
    prompters_locked = skills.locked_prompters(skills.load(), locked, ["MiniMax H3"])   # the usable video models
    assert {"seedance-2-5-shots", "seedance-2-shots", "veo-shots", "flux-video-shots"} <= prompters_locked
    shown = skills.locked_rows(text, locked, usable, prompters_locked)
    for gone in ("| Seedance 2.5, 2.6 and their Flash |", "Veo 3.1 (all)", "Muse Video 2", "Hailuo", "flux-video-shots",
                 "Mischief"):
        assert gone not in shown, gone
    assert "| MiniMax H3 (H3, Max, 2K, all-in-one, fast, flex) | minimax-h3-shots |" in shown   # its usable part kept
    assert "| Video model | Prompter |" in shown
    assert skills.locked_rows(text, [], ["MiniMax H3"]) == text                             # Both: as written
    plain = "| Step | What |\n|---|---|\n| 1 | A runway walk, playful mischief |"
    assert skills.locked_rows(plain, locked + ["Runway Gen-4.5"], usable, prompters_locked) == plain   # words, no model
    user_own = {"id": "my-reel", "private": True, "text": "| Seedance 2.5 | mine |"}
    assert skills.without_locked([user_own], ["Seedance 2.5"], [])[0]["text"] == "| Seedance 2.5 | mine |"


# ---------------------------------------------------------------- fix 4: the two skills

def test_anchor_and_asset_designer_use_the_runs_picture_model():
    for sid, version in (("blocking", "8"), ("look-book", "7")):
        found = skills.find(sid)
        assert "seedream" not in found["text"].lower(), sid
        assert "on the run's picture model (the conversation's Image model; with none set, the first picture model in " \
               "\"Workflows\"; never a model that is not listed there)" in found["text"], sid
        assert str(found["version"]) == version, sid
    assert "at its highest listed resolution up to 2K," in skills.find("blocking")["text"]


# ---------------------------------------------------------------- through the agent, in an organization on ComfyUI only

from test_org_models import COMFY_IMAGE, PAID_IMAGE, choose, listed, studio  # noqa: E402,F401  (studio: a fixture)
from test_skills_37b import rows, turn  # noqa: E402


def everything(seen):
    return "\n".join(m["content"] for call in seen for m in call)


def locked_titles(client, film):
    return [w["title"] for w in listed(client, project=film)["workflows"] if w.get("locked")
            and w["kind"] in ("video", "image") and w["id"].split("@")[-1] not in ("lip_sync", "upscale_video", "upscale_image")]


def test_a_locked_model_on_the_card_goes_back_once_then_the_server_takes_the_usable_one(client, studio, monkeypatch):
    ref, film = studio
    choose(client, ref, "comfyui")
    wrong = {"tool": "finish", "reply": "Before the shots, one still of the can.",
             "question": {"text": "Which image model for the key stills?", "options": ["Nano Banana Pro", "Flux test"],
                          "default": "Nano Banana Pro"}}
    plan, _, seen = turn(client, monkeypatch, "make a picture of a red car", main=[wrong, wrong], project_id=film)
    assert len(seen) == 3                    # sent back once, never twice; then on with the model taken, not a lost turn
    told = seen[1][-1]["content"]
    # Task 51B: outside a skill's run too, a model question goes back with the model to use
    assert "“Nano Banana Pro”" in told and "do not spend a question on which picture model to use: use Flux test" in told
    assert "Go on with the work now" in seen[2][-1]["content"]
    assert plan["question"] is None and not plan["questions"]               # one usable picture model: no card
    assert plan["reply"].endswith("I'll use Flux test for the pictures.")
    assert "Image model: {}".format(COMFY_IMAGE) in plan["direction"]
    assert "Nano Banana" not in json.dumps({k: plan[k] for k in ("reply", "question", "questions", "direction")})
    assert any("Put the question card right" in r for r in rows(plan))


@pytest.mark.parametrize("instruction,run", [("make a picture of a red car", ""),
                                             ("/ad-film an ad for Monsoon Steel bottles", "t-ad39"),
                                             ("/story-to-screen a fisherman at dawn, two clips", "t-s2v39")])
def test_nothing_the_model_reads_names_a_locked_model_on_comfyui_only(client, studio, monkeypatch, instruction, run):
    ref, film = studio
    choose(client, ref, "comfyui")
    titles = locked_titles(client, film)
    assert {"Seedance 2.5", "Kling 4.0", "Nano Banana Pro", "Seedream 5"} <= set(titles)
    reads = [{"tool": "read_skill", "op": "prompter-base", "query": "0"}, {"tool": "workflow_info", "op": COMFY_IMAGE},
             {"tool": "workflow_info", "op": PAID_IMAGE}, {"tool": "finish", "reply": "One card below."}]
    if run == "t-s2v39":   # Task 58B item 6: the skill comes by its stages; its model table is in step 2 (Setup)
        reads.insert(0, {"tool": "read_skill", "op": "story-to-screen", "query": "step 2"})
    plan, _, seen = turn(client, monkeypatch, instruction, main=reads, project_id=film, **({"run": run} if run else {}))
    read = everything(seen) + json.dumps(agent_tools.TOOLS)
    for title in titles:
        assert title not in read, title
    for family in ("Seedance", "Kling", "Seedream", "Nano Banana"):
        assert family not in read, family
    assert "Result of read_skill" in read and "Result of workflow_info" in read and "Flux test" in read   # the reads were made
    assert ("Craft Prompter" in read) == bool(run)                       # a skill in use reads the shared prompter rules
    if run == "t-s2v39":
        assert "| Video model | Prompter |" in read and "Seedance 2.5, 2.6" not in read   # its table, less the locked rows
    if not run:
        return
    # the same run on Both: the rows are there, as written
    choose(client, ref, "both")
    _, _, seen = turn(client, monkeypatch, instruction, main=reads, project_id=film, **({"run": run + "b"} if run else {}))
    assert "Seedance 2.5, 2.6 and their Flash" in everything(seen)


def test_in_an_ad_film_run_no_turn_is_spent_on_the_image_model(client, studio, monkeypatch):
    ref, film = studio
    choose(client, ref, "comfyui")
    model_card = {"tool": "finish", "reply": "Before the shots, one still of the can and one of the woman.",
                  "questions": [{"text": "Which image model for the key stills?", "options": ["Flux test", "Nano Banana Pro"],
                                 "default": "Flux test"}]}
    plan, _, seen = turn(client, monkeypatch, "/ad-film an ad for Monsoon Steel cans", main=[model_card, model_card],
                         project_id=film, run="t-ad39m")
    assert "Go on with the work now" in seen[2][-1]["content"]   # (then the run is asked to save, as any run)
    told = seen[1][-1]["content"]
    assert "“Nano Banana Pro”" in told and "do not spend a question on which picture model" in told and "Flux test" in told
    assert not plan["questions"] and plan["question"] is None               # no turn is spent on the model
    assert plan["reply"].endswith("I'll use Flux test for the pictures.")
    assert "Image model: {}".format(COMFY_IMAGE) in plan["direction"]


def test_a_locked_option_and_a_stray_question_go_back_in_one_message(client, studio, monkeypatch):
    ref, film = studio
    choose(client, ref, "comfyui")
    both = {"tool": "finish", "reply": "Which brand is this for? Pick the model below.",
            "questions": [{"text": "Which image model?", "options": ["Nano Banana Pro", "Flux test"], "default": "Flux test"},
                          {"text": "Where will it run?", "options": ["Instagram", "YouTube"], "default": "Instagram"}]}
    fine = {"tool": "finish", "reply": "One card below.",
            "questions": [{"text": "Where will it run?", "options": ["Instagram", "YouTube"], "default": "Instagram"}]}
    plan, _, seen = turn(client, monkeypatch, "make a poster of a red car", main=[both, fine], project_id=film)
    assert len(seen) == 2
    told = seen[1][-1]["content"]
    assert "“Nano Banana Pro”" in told and "Ask in one place" in told           # one send-back for both
    assert [q["text"] for q in plan["questions"]] == ["Where will it run?"]


# ---------------------------------------------------------------- fix 5: putting right the agent's own offer is free

def test_a_turn_that_only_puts_right_the_agents_own_offer_is_not_charged(client, studio, monkeypatch):
    ref, film = studio
    choose(client, ref, "comfyui")
    monkeypatch.setattr(client.app.state.credits, "message_cost", lambda model, tokens: 5)
    assert model_cards.picked_unusable("My answers:\n1. Which image model? — Nano Banana Pro", MODELS + [
        {"id": PAID_IMAGE, "title": "Nano Banana Pro", "kind": "image"}], USABLE)
    assert not model_cards.picked_unusable("My answers:\n1. Which image model? — Ideogram 4.6", MODELS, USABLE)
    assert not model_cards.picked_unusable("Use Nano Banana Pro", [{"id": PAID_IMAGE, "title": "Nano Banana Pro", "kind": "image"}], set())
    sorry = {"tool": "finish", "reply": "That one can't be used here. Pick another below.",
             "questions": [{"text": "Where will it run?", "options": ["Instagram", "YouTube"], "default": "Instagram"}]}
    plan, _, _ = turn(client, monkeypatch, "My answers:\n1. Which image model for the key stills? — Nano Banana Pro",
                      main=[sorry], project_id=film)
    assert plan["llm"]["credits"] == 0
    assert "Put right the model I offered, at no charge" in rows(plan)
    paid, _, _ = turn(client, monkeypatch, "My answers:\n1. Which image model for the key stills? — Flux test",
                      main=[sorry], project_id=film)
    assert paid["llm"]["credits"] == 5                                      # any other answer is charged as before


def test_the_comfyui_flux_3_image_klein_stays_offered_beside_its_paid_cloud_namesake():
    row = "| Pictures | FLUX 3 Image Klein | fast |"
    assert skills.locked_rows(row, ["FLUX 3 Image Klein Cloud"], ["FLUX 3 Image Klein"]) == row
    assert skills.locked_rows("| Pictures | FLUX 3 Image Klein Cloud |", ["FLUX 3 Image Klein Cloud"], ["FLUX 3 Image Klein"]) == ""
    assert model_cards.send_back({"question": card("FLUX 3 Image Klein", "Ideogram 4.6")}, MODELS, USABLE, OFFERS) == ""
    assert not model_cards.picked_unusable("My answers:\n1. Which image model? — FLUX 3 Image Klein", MODELS, USABLE)
