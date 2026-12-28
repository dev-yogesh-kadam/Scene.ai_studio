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
def test_both_skills_load_as_craft_skills(skill_id):
    skill = skills.find(skill_id)
    assert skill and skill["craft"] and skill["version"] == "1" and skill["text"].strip()
    assert skill["title"] == {"copyright-guard": "Craft Copyright Guard", "location-plates": "MVD-Scene-Craft"}[skill_id]   # Task 29
    assert skill["words"].pattern == "(?!)"


def test_location_plates_says_what_it_makes_and_is_only_the_users_to_pick():
    plates = skills.find("location-plates")
    assert plates["desc"] == "Realistic stills of a place, matching angles of it, and people placed in it"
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


def test_story_to_screen_runs_the_guard_after_the_story_and_follows_the_answer():
    screen = skills.find("story-to-screen")["text"]
    story, assets = screen.index("## 3 — Story"), screen.index("## 4 — Assets")
    guard = screen.index("load **copyright-guard** with `script`: `/script/story`")
    assert story < guard < assets
    part = screen[guard:assets]
    assert "Nothing flagged: go on to step 4 without a question." in part                       # no question
    assert "`/copyright/script` is the story for every later step" in part                     # Yes: onwards…
    assert "`/script/story` stays as written" in part                                           # …the original kept
    assert "**No:** the script stays as written." in part                                       # No: nothing changes
    assert "the studio's own content check still runs on every plan" in part
    assert "the recording still has the original names" in part                               # audio: lines kept
    assert "(`/copyright/script` when copyright-guard changed it)" in screen[assets:]          # look-book, shot-planner
    assert "| `copyright_map` | `/copyright/never_say`" in screen                               # the prompters
    assert "its sheet check (§4)" in screen and "follow its §5, one fix as that shot's retake" in screen


def test_the_guard_keeps_the_studios_checks_and_the_users_own_things():
    guard = skills.find("copyright-guard")["text"]
    for section in ("## 1. Find and verify", "## 2. Ask", "## 3. Changes", "## 4. Sheets", "## 5. After a block", "## State"):
        assert section in guard
    assert "never switches off or gets round the studio's own checks" in guard
    assert "the user supplied themselves" in guard and "Clear, never flagged" in guard
    assert "never used to disguise a famous character" in guard
    assert "never a try beside it" in guard and "Pulled from Langfuse" not in guard and "INTERNAL WORKFLOW" not in guard
    assert "Nothing flagged: save status `clear` and stop." in guard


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
    first = skills.find("location-plates")["text"].splitlines()[2]   # a line of its own, past the title
    asked = [{"tool": "read_skill", "op": "location-plates", "query": "0"}]
    _, seen = agent_turn(client, monkeypatch, "plan the film", answers=asked, skills=["story-to-screen"])
    assert first not in everything(seen[1:]) and "Do not load another skill" in everything(seen[1:])
    _, seen = agent_turn(client, monkeypatch, "/location-plates an empty rooftop at dusk")
    assert first in everything(seen)
