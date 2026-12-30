"""The agent's craft tools in the Frameo manner: the preset library, skills loaded from the catalogue, what a shot's
review checks closely, and the close study of a picture (look "deep")."""

import json

from scene import presets, skills
from test_agent_conversation import STEP, item
from test_agent_shots import hosted
from test_api import register



import pytest
from orgs_help import into_quick

# Agent tests from before organizations: their requests that name no project go to Quick creations (conftest.in_quick)
pytestmark = pytest.mark.usefixtures("in_quick")

def test_presets_are_found_by_words_and_category_and_say_what_they_clash_with():
    found = presets.search("golden")
    assert found[0]["id"] == "golden-hour" and "overcast" in found[0]["clashes"]
    assert all(p["category"] == "camera-settings" for p in presets.search("", "camera-settings"))
    assert "No preset fits" in presets.for_tool("zzzz")
    assert presets.for_tool("push", "lighting-and-mood").startswith('{"id": "push-in"')   # not in that category: the whole library
    assert len({p[0] for p in presets.PRESETS}) == len(presets.PRESETS)   # every id once


def test_the_agent_looks_up_presets_and_loads_a_skill_from_the_catalogue(client, monkeypatch):
    register(client)
    seen = hosted(monkeypatch, client, {"tool": "preset_search", "query": "push in"},
                  {"tool": "read_skill", "op": "image-set", "query": "0"},
                  {"tool": "finish", "reply": "ok", "steps": []})
    client.post("/api/agent/plan", json={"instruction": "hello there, with the image set skill"})   # the user names the skill
    told = [m["content"] for m in seen[-1] if m["role"] == "user"]
    asked = "\n".join(m["content"] for m in seen[0])
    assert "- image-set:" in asked and "Presets:" in asked   # the catalogue and the rules went with it
    # Task 37A: no craft skill or note offered as a skill to load; Task 37B: with no skill in use only the finishing
    # craft skills' descriptions are with the agent, never a film stage's (shot-planner) or a scene note
    assert "- shot-planner" not in asked and "- scene-horror" not in asked and "- captions (Craft Captions): Use when" in asked
    assert any('"id": "push-in"' in t for t in told)
    opening = next(line for line in skills.find("image-set")["text"].splitlines() if len(line) > 60)
    assert any(opening in t for t in told)            # the whole skill, loaded


def test_a_steps_check_goes_with_it_and_its_review_reads_it(client, monkeypatch):
    register(client)
    hosted(monkeypatch, client, {"tool": "finish", "reply": "One shot.", "steps": [dict(STEP, check="the dog keeps its red collar")]})
    plan = client.post("/api/agent/plan", json={"instruction": "a dog"}).json()
    assert plan["steps"][0]["settings"]["check"] == "the dog keeps its red collar"


def test_a_deep_look_studies_a_picture_and_keeps_its_facts(client, monkeypatch, tmp_path):
    me = register(client)
    folder = client.app.state.outputs.folder(me["id"])
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "cafe.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 32)
    shot = into_quick(client, item(client, me["id"], "Cafe", filename="cafe.png"))   # where this module's agent works
    studied = {"subject": "a small cafe", "expressions": "", "clothing_pose": "", "background": "shelves", "composition": "centred",
               "aspect": "landscape", "lighting": "warm window light from the left", "scene": "interior cafe, morning", "room": "wooden tables",
               "atmosphere": "calm", "props": "a brass bell", "motion": "still", "story": "opening time",
               "text": [{"words": "OPEN", "where": "on the door"}], "preserve": ["the brass bell"], "avoid": ["people"],
               "photoreal": True, "has_person": False}

    async def fake_analyse(picture, name="", kind="image", model=None):
        return studied
    monkeypatch.setattr(client.app.state.agent, "analyse", fake_analyse)

    async def fake_picture(path):
        return "x"
    from scene import memory
    monkeypatch.setattr(memory, "_picture", fake_picture)
    seen = hosted(monkeypatch, client, {"tool": "look", "item": shot, "op": "deep"}, {"tool": "finish", "reply": "ok", "steps": []})
    client.post("/api/agent/plan", json={"instruction": "study the cafe"})
    assert any('"words": "OPEN"' in m["content"] for m in seen[-1] if m["role"] == "user")
    facts = json.loads(client.app.state.db.one("SELECT facts FROM generations WHERE id = ?", (shot,))["facts"])
    assert facts["preserve"] == ["the brass bell"] and facts["has_person"] is False


def test_craft_skills_are_never_picked_by_their_words_alone():
    # a craft skill is loaded by a skill in use that lists it in "uses" (Task 37A), or by the Studio admin with /<id>;
    # its words alone never pick it, and the director no longer comes on its own (Studio's shot-planner has no "auto")
    assert skills.pick("give me different angles of this cafe") == []
    assert skills.pick("direct this script for me") == []
    assert skills.pick("add background music to it") == []


def test_the_director_comes_only_through_script_to_video_or_by_name():
    # Task 37A: Studio's shot-planner has no "auto: story" (the old director came on its own for multi-shot story
    # work); Script to Video loads it at stage 5 (its "uses"), and only the Studio admin may name it
    for said in ("a short film: two brothers fix their father's boat", "plan the shots of this scene: she enters, argues and leaves",
                 "turn this story into scenes", "write me a three minute drama"):
        assert "shot-planner" not in [s["id"] for s in skills.pick(said)], said
    assert not any(s.get("loads_for") for s in skills.load())
    assert "shot-planner" in skills.find("story-to-screen")["uses"]
    assert [s.get("auto") for s in skills.pick("a short film about rain", force=["shot-planner"])] == [None]
    assert all(s["craft"] for s in skills.load() if s["id"] in ("shot-planner", "director-shots", "callback-frames", "sound-voice"))
