"""Craft skills v2 in the studio (4 November 2026): the ported skills keep every v2 word (only the models the studio
does not have are swapped), the script writer's scene recipes are presets read whole, a craft skill's name for another
finds it here, a long skill is read in parts that each fit in one tool result, a story is kept in NeuralCore as a
script, a table's asset handles are shown as their entries, and a long run's reply keeps a story whole."""

import json
import re
from collections import Counter
from pathlib import Path

import pytest

from scene import agent, presets, skills
from test_agent_features_nov import told
from test_agent_memory import film
from test_agent_shots import hosted
from test_api import register

V2 = Path(__file__).resolve().parents[2] / "content" / "craft-skills" / "v2" / "craft skills"

# Agent tests from before organizations: their requests that name no project go to Quick creations (conftest.in_quick)
pytestmark = pytest.mark.usefixtures("in_quick")

# Task 37A (28 December): the ported v2 texts, and the studio lines added to them, were replaced by Studio's own skills
# (C:\\Scene\\Sceneai skills, written for Studio's tools). Their word-for-word comparison with v2 went with them;
# test_skills_37a.py checks the new files (owner, mark, uses, hidden, trace_check).


def test_the_script_writers_scene_recipes_are_read_whole_by_their_names():
    assert len(presets.RECIPES) == 23 and {"scene-awakening", "scene-status", "scene-trial"} <= set(presets.RECIPES)
    whole = presets.for_tool("scene-chase", "scene-recipes")
    assert whole.startswith("Scene recipe scene-chase (Chase).") and "## Pick the engine" in whole and "## Traps" in whole
    assert "Camera and cutting" not in whole                                          # the writing recipe, no camera
    assert presets.for_tool("chase", "scene-recipes").startswith("Scene recipe scene-chase")   # in its own category the kind is enough
    assert presets.for_tool("chase").startswith("Scene preset chase") and "Camera and cutting" in presets.for_tool("chase")   # v1 stays
    assert "Also named: scene-grief" in presets.for_tool("scene-fight scene-grief")
    assert "tension-slow" in presets.for_tool("tension", "scene-recipes")            # the category's short tips are still found
    assert "scene-recipes" in presets.CATEGORIES and "scene-humiliation" in presets.RULES
    assert presets.RECIPES["scene-awakening"]["mixes"][:2] == ["scene-humiliation", "scene-trial"]


def test_an_old_name_of_a_skill_finds_it_here():
    assert skills.find("craft-director")["id"] == "shot-planner" and skills.find("craft-prompter-minimax-h3")["id"] == "minimax-h3-shots"
    assert skills.find("director")["id"] == "shot-planner" and skills.find("script-to-video")["id"] == "story-to-screen"
    assert [s["id"] for s in skills.pick("x", force=["craft-anchor", "blocking"])] == ["blocking"]
    assert skills.canonical("Craft-Script-Writer") == "narrative" and skills.find("craft-nothing") is None


def ready(monkeypatch, brain):
    async def checked(*args, **kwargs):
        return {"ready": True, "missing": [], "unsupported": [], "adaptation": "", "message": ""}
    monkeypatch.setattr(brain, "preflight", checked)


def test_a_craft_skill_comes_whole_in_one_read_and_is_not_sent_twice(client, monkeypatch):
    register(client)
    ready(monkeypatch, client.app.state.agent)
    # Task 37A: the shot rules (director-shots, 13 KB) are the craft skill longer than any other tool's result; Script
    # to Video reaches them through shot-planner's "uses"
    seen = hosted(monkeypatch, client, {"tool": "read_skill", "op": "director-shots", "query": "0"},
                  {"tool": "read_skill", "op": "director-shots", "query": "4"},
                  {"tool": "read_skill", "op": "script-to-video", "query": "3"},
                  {"tool": "finish", "reply": "ok"})
    plan = client.post("/api/agent/plan", json={"instruction": "/script-to-video a story about a lighthouse", "run": "s2v-2"}).json()
    whole, again, given = [t.split(":\n", 1)[1] for t in told(seen) if t.startswith("Result of read_skill")]
    rules = skills.find("director-shots")["text"]
    assert len(rules) > agent.TOOL_RESULT and len(whole) <= agent.SKILL_RESULT    # more than any other tool's result, in one
    assert whole.startswith("Craft Director · Shot rules (skill director-shots") and rules in whole and "Parts:" not in whole
    assert "is loaded already" in again and rules[-200:] not in again                # asked again: where it is, not a copy
    # Task 58B item 6: the skill in use comes by its stages: a step is read by its number at any moment
    assert given == skills.read_step(skills.find("story-to-screen"), "3")[0] and given.startswith("## 3. Story")
    assert any(e["text"].startswith("“Craft Director · Shot rules” is loaded already") for e in plan["activity"])


def test_a_skill_is_sent_once_to_a_claude_session_and_again_after_a_compaction(client, monkeypatch, tmp_path):
    from scene import claude
    register(client)
    brain = client.app.state.agent
    brain.services["claude"] = {"id": "claude", "name": "Claude", "url": "claude-code", "key": "", "models": ["sonnet"], "only": "",
                                "cli": "claude.exe", "timeout": 60, "fast": "", "home": str(tmp_path), "window": 1_000_000}
    ready(monkeypatch, brain)
    got, asked = [], []

    async def ask_with_tools(system, message, workflow_ids, tools, finishing=None, rounds=0, thread=None, model=None, **kw):
        asked.append(message)
        got.append(await tools["read_skill"]({"op": "craft-director", "query": "0"}))
        if len(got) == 2:
            thread["compacted"] = (thread.get("compacted") or 0) + 1   # Claude Code compacted the session in this turn
        thread.update(id="s-1", size=10_000)
        return {"reply": "Answer {}".format(len(got)), "steps": [], "thought": "", "direction": "", "question": None,
                "tools": [], "tokens": {}, "model": model}

    async def rename(s, thread, title, account=None):
        pass
    monkeypatch.setattr(brain, "ask_with_tools", ask_with_tools)
    monkeypatch.setattr(claude, "rename", rename)
    film = client.post("/api/projects", json={"name": "Film"}).json()
    history = []
    for text in ("/script-to-video a story about a lighthouse", "go on", "go on"):
        reply = client.post("/api/agent/plan", json={"instruction": text, "project_id": film["id"], "run": "tab1", "tab": "Agent 1",
                                                     "model": "claude/sonnet", "history": list(history)}).json()["reply"]
        history.append({"instruction": text, "reply": reply})
    director = skills.find("shot-planner")["text"]
    assert director in got[0]                                                 # whole, the first time
    assert "is loaded already" in got[1] and director not in got[1]          # the session has it: not sent again
    assert director in got[2]                                                 # compacted since: sent again, whole
    assert "is as it was" in asked[1] and "is as it was" not in asked[2]     # after a compaction every part goes again


def test_a_story_is_kept_in_neuralcore_as_a_script(client, monkeypatch):
    register(client)
    project = film(client)
    story = "Ep 1 - The Lantern\n\nRain fell on the harbour, and Maya held the lantern under her coat."
    seen = hosted(monkeypatch, client,
                  {"tool": "state_write", "path": "/script/story", "value": json.dumps(story)},
                  {"tool": "book_save", "text": "Ep 1 - The Lantern", "op": "script", "value": "$state:/script/story"},
                  {"tool": "book_save", "text": "Notes", "op": "script", "value": "Plain words of a script."},
                  {"tool": "book_save", "text": "Ghost", "op": "script", "value": "$state:/script/nothing"},
                  {"tool": "finish", "reply": "ok"})
    client.post("/api/agent/plan", json={"instruction": "keep the story", "project_id": project})
    results = [t for t in told(seen) if t.startswith("Result of book_save")]
    assert json.loads(results[0].split(":\n", 1)[1])["characters"] == len(story) and "nothing is written" in results[2]
    entries = {e["name"]: e for e in client.get("/api/kit", params={"project": project}).json()["entries"]}
    assert entries["Ep 1 - The Lantern"]["kind"] == "text" and entries["Ep 1 - The Lantern"]["tag"] == "script" and "Notes" in entries
    assert client.get("/api/kit/{}/file".format(entries["Ep 1 - The Lantern"]["id"])).text == story


def test_a_tables_asset_handle_is_shown_as_that_entry():
    chips, said = agent.chips_in("```csv\nName,Description,CDN link\nMaya,Sc 1 harbour,asset_id:7\n```", {}, {7: {"name": "Maya", "kind": "image"}})
    assert chips == {"asset:7": {"name": "Maya", "kind": "image"}} and "Maya,Sc 1 harbour,[[asset:7]]" in said


def test_a_long_run_keeps_a_story_whole_in_its_reply():
    story = "word " * 5000
    assert len(agent.shaped({"reply": story})["reply"]) == agent.REPLY_CHARS
    assert agent.shaped({"reply": story}, agent.RUN_REPLY_CHARS)["reply"] == story.strip()
