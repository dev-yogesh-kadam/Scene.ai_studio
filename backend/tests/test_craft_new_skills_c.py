"""Part C of the craft-skills brief: two new craft skills, Copyright Guard and Location Plates. Both load and are craft
skills; neither is picked by a message's words; the old names find them; story-to-screen runs the guard after the
story (no question when nothing is flagged, the changed script onwards on Yes with the original kept, nothing changed
on No) and the studio's content check runs whatever the answer; Location Plates is never loaded by another skill."""

import asyncio

import pytest

from scene import content_check, skills
from test_agent_conversation import STEP
from test_agent_shots import hosted
from test_api import register
from test_creative_director import checked_by
from test_user_skills import READY


# Agent tests from before organizations: their requests that name no project go to Quick creations (conftest.in_quick)
pytestmark = pytest.mark.usefixtures("in_quick")

NEW = ("copyright-guard", "location-plates")


@pytest.mark.parametrize("skill_id", NEW)
def test_both_skills_load(skill_id):
    # Task 37A: Studio's own files. The guard is a craft skill (hidden); Scene Craft is a skill users pick
    skill = skills.find(skill_id)
    assert skill and skill["text"].strip() and skill["mark"]
    assert skill["title"] == {"copyright-guard": "Craft Copyright Guard", "location-plates": "Scene Craft"}[skill_id]
    assert skill["craft"] is (skill_id == "copyright-guard") and skills.hidden(skill) is (skill_id == "copyright-guard")
    assert skill["words"].pattern == "(?!)"


def test_location_plates_says_what_it_makes_and_is_only_the_users_to_pick():
    plates = skills.find("location-plates")
    assert plates["desc"] == "Photoreal stills of a place, matching angles of it, people placed in it, and edits to such a still"
    assert plates["only"] == "user"


@pytest.mark.parametrize("message", ["check this script for copyright before we make it",
                                     "make me a location plate of an empty parking garage at night",
                                     "a realistic still of a rooftop at dusk, then matching angles of it"])
def test_neither_is_picked_by_a_messages_words(message):
    assert not {s["id"] for s in skills.pick(message)} & set(NEW)


def test_the_old_names_find_the_new_skills():
    assert skills.find("mvd-scene-craft")["id"] == "location-plates" and skills.RENAMED["mvd-scene-craft"] == "location-plates"
    assert skills.find("craft-copyright-guard")["id"] == "copyright-guard"
    assert skills.find("MVD-Scene-Craft")["id"] == "location-plates"


def test_location_plates_is_wired_to_nothing_else():
    for other in ("story-to-screen", "look-book"):
        text = skills.find(other)["text"]
        assert "location-plates" not in text and "Location Plates" not in text
        assert "location-plates" not in skills.find(other)["next"]


def test_story_to_screen_uses_the_guard_at_the_story_stage():
    # Task 37A: Studio's own Script to Video lists the guard in its "uses"; the guard is a stage 3 craft skill
    assert "copyright-guard" in skills.find("story-to-screen")["uses"]
    guard = skills.find("copyright-guard")
    assert guard["stage"] == "3 Story" and guard["description"].startswith("Use when")


@pytest.mark.parametrize("answer", ["Yes", "No"])
def test_the_content_check_runs_on_a_plan_whatever_the_copyright_answer(client, monkeypatch, answer):
    content_check.SEEN.clear()
    register(client)
    calls = checked_by(monkeypatch, client, {"flag": "none", "categories": [], "note": ""})
    hosted(monkeypatch, client, {"tool": "finish", "reply": "One shot.", "steps": [dict(STEP, prompt="A boy wizard on a broom.")]})
    monkeypatch.setattr(client.app.state.agent, "preflight", lambda *a, **k: asyncio.sleep(0, READY))   # the skill can start
    plan = client.post("/api/agent/plan", json={"instruction": answer, "skills": ["copyright-guard"]}).json()
    assert len(plan["steps"]) == 1, plan.get("reply")
    assert len(calls) == 1 and "A boy wizard on a broom." in calls[0]


def test_a_running_skill_cannot_load_location_plates_but_the_user_can(client, monkeypatch):
    from test_user_skills import agent_turn, everything
    register(client)
    first = next(line for line in skills.find("location-plates")["text"].splitlines() if len(line) > 60)   # a line of its own
    asked = [{"tool": "read_skill", "op": "location-plates", "query": "0"}]
    _, seen = agent_turn(client, monkeypatch, "plan the film", answers=asked, skills=["story-to-screen"])
    assert first not in everything(seen[1:]) and "Do not load another skill" in everything(seen[1:])
    _, seen = agent_turn(client, monkeypatch, "/location-plates an empty rooftop at dusk")
    assert first in everything(seen)
