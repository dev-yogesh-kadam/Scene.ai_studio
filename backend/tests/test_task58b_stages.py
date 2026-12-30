"""Task 58B item 6 (55-token-use-part-2.md): a header skill by its stages.

Studio cuts a header skill (stage: header) at its own numbered step headings: its head and one section per step. The
system prompt holds the head and the steps of the stage the session's epoch began with; a stage reached inside an
epoch sends its steps as a part of the message (the system prompt never changes between two turns of one epoch); a
compaction begins a new epoch with that stage's steps. read_skill gives any step, or the whole skill, at any moment.

The model is always faked: no paid call is made."""

import asyncio
import json

import pytest

from scene import skills
from test_api import register
from test_user_skills import READY

pytestmark = pytest.mark.usefixtures("in_quick")


def header_skills():
    return [s for s in skills.load() if s.get("stage") == "header"]


def test_head_and_sections_are_the_whole_file_word_for_word():
    found = {s["id"]: s for s in header_skills()}
    assert {"ad-film", "reel", "story-to-screen"} <= set(found)
    for skill in found.values():
        if skill["id"] not in skills.STAGE_STEPS:
            assert not skills.by_stages(skill)          # Image set and the others: whole, as before
            assert skill["text"] in skills.guide([skill], stages={skill["id"]: 4})
            continue
        assert skills.by_stages(skill)
        before, steps, after = skills.cut_steps(skill["text"])
        assert before + "".join(chunk for _, _, chunk in steps) + after == skill["text"]
        numbers = [n for n, _, _ in steps]
        assert numbers == sorted(numbers) and len(set(numbers)) == len(numbers)
        for stage in [None] + list(range(0, 12)):
            shown = skills.steps_for(skill["id"], stage)
            assert shown and set(shown) <= set(numbers)
            text = skills.staged_text(skill, stage)
            assert before.rstrip("\n") in text and after in text
            for n, heading, chunk in steps:
                assert "- Step {} (".format(n) in text and heading in text   # every step is named in the head
                assert (chunk in text) == (n in shown), (skill["id"], stage, n)
            # every stage's steps plus the head hold the whole skill: nothing is out of reach
        every = set().union(*(skills.steps_for(skill["id"], st) for st in [None] + list(range(0, 12))))
        assert every == set(numbers), skill["id"]


def test_ad_film_and_reel_stage_maps():
    assert skills.steps_for("ad-film", None) == (1, 2, 3, 4, 5)
    assert skills.steps_for("ad-film", 4) == (5, 6) and skills.steps_for("ad-film", 8) == (6, 7)
    assert skills.steps_for("ad-film", 9) == (7, 8) and skills.steps_for("ad-film", 10) == (8, 9)
    assert skills.steps_for("ad-film", 6) == (5, 6)       # a stage not listed: the nearest lower one
    assert skills.steps_for("ad-film", 2) == (1, 2, 3, 4, 5)
    assert skills.steps_for("reel", 8) == (4, 5) and skills.steps_for("reel", 10) == (6, 7)
    assert skills.steps_for("story-to-screen", 3) == (3, 4) and skills.steps_for("story-to-screen", 10) == (10,)


def test_a_step_reads_by_its_number_and_the_skill_whole():
    ad = skills.find("ad-film")
    _, steps, _ = skills.cut_steps(ad["text"])
    eight = next(chunk for n, _, chunk in steps if n == 8)
    for query in ("8", "step 8", "Step 8."):
        text, problem = skills.read_step(ad, query)
        assert problem is None and text == eight.strip("\n")
    assert skills.read_step(ad, "Never")[0].startswith("## Never")
    assert skills.read_step(ad, "42")[0] is None
    s2v = skills.find("story-to-screen")
    assert skills.read_step(s2v, "step 0")[0].startswith("## 0. Check")


def staged_turns(client, monkeypatch, tmp_path, script):
    """Messages to a Claude Code conversation (faked), as test_task39b.hosted_turns: `script` is a list of (message,
    size after, state writes, read_skill calls). Returns (the system prompts, the messages, what read_skill gave, the
    compactions)."""
    from scene import claude
    brain = client.app.state.agent
    brain.services["claude"] = {"id": "claude", "name": "Claude", "url": "claude-code", "key": "", "models": ["sonnet"], "only": "",
                                "cli": "claude.exe", "timeout": 60, "fast": "", "home": str(tmp_path), "window": 1_000_000}
    monkeypatch.setattr(brain, "preflight", lambda *a, **k: asyncio.sleep(0, READY))
    systems, asked, read, compacted = [], [], [], []

    async def ask_with_tools(system, message, workflow_ids, tools, finishing=None, rounds=0, thread=None, model=None, **kw):
        n = len(asked)
        systems.append(system)
        asked.append(message)
        _, size, writes, reads = script[n]
        for path, value in writes or ():
            await tools["state_write"]({"path": path, "value": json.dumps(value)})
        for call in reads or ():
            read.append(await tools["read_skill"](call))
        thread.update(id="s-1", size=size)
        return {"reply": "Answer {}".format(n + 1), "steps": [], "thought": "", "direction": "", "question": None,
                "tools": [], "tokens": {}, "model": model}

    async def compact(s, thread, account=None, keep=""):
        compacted.append(keep)
        thread["compacted"] = (thread.get("compacted") or 0) + 1
        thread["size"] = 8_000
        return 8_000

    async def rename(s, thread, title, account=None):
        pass
    monkeypatch.setattr(brain, "ask_with_tools", ask_with_tools)
    monkeypatch.setattr(claude, "compact", compact)
    monkeypatch.setattr(claude, "rename", rename)
    film = client.post("/api/projects", json={"name": "Film"}).json()
    history = []
    for text, _, _, _ in script:
        plan = client.post("/api/agent/plan", json={"instruction": text, "project_id": film["id"], "run": "tab1", "tab": "Agent 1",
                                                    "model": "claude/sonnet", "history": list(history)}).json()
        history.append({"instruction": text, "reply": plan["reply"]})
    return systems, asked, read, compacted


def step_text(skill_id, number):
    _, steps, _ = skills.cut_steps(skills.find(skill_id)["text"])
    return next(chunk for n, _, chunk in steps if n == number)


def test_the_system_prompt_stays_while_the_stage_moves_and_the_new_steps_come_as_a_message(client, monkeypatch, tmp_path):
    register(client)
    systems, asked, read, compacted = staged_turns(client, monkeypatch, tmp_path, [
        ("/ad-film a monsoon ad for Monsoon Steel bottles, 3 shots", 30_000, [("/ad/stage", "4 Assets")], None),
        ("go on", 35_000, [("/ad/stage", "8 Generate"), ("/ad/prompter", "minimax-h3-shots")], None),
        ("go on", 40_000, None, None),
        ("go on", 42_000, None, None)])
    assert compacted == []                                   # below the floor: one epoch all along
    assert systems[0] == systems[1] == systems[2] == systems[3]   # byte for byte
    ad = skills.find("ad-film")
    assert step_text("ad-film", 1) in systems[0] and step_text("ad-film", 5) in systems[0]
    assert step_text("ad-film", 6) not in systems[0] and len(systems[0]) < len(ad["text"]) + 60_000
    assert ad["text"] not in systems[0]
    # stage 4 (written in turn 1): step 6 comes with turn 2's message; stage 8: steps 6 and 7 with turn 3's
    assert step_text("ad-film", 6).rstrip("\n") in asked[1] and step_text("ad-film", 5) not in asked[1]
    assert step_text("ad-film", 7).rstrip("\n") in asked[2]
    assert step_text("ad-film", 7).rstrip("\n") not in asked[3]   # sent once: the session has it


def test_after_a_compaction_the_epoch_holds_the_stage_and_no_step_is_lost(client, monkeypatch, tmp_path):
    register(client)
    systems, asked, read, compacted = staged_turns(client, monkeypatch, tmp_path, [
        ("/ad-film a monsoon ad for Monsoon Steel bottles, 3 shots", 30_000, [("/ad/stage", "4 Assets")], None),
        ("go on", 70_000, [("/ad/stage", "8 Generate"), ("/ad/prompter", "minimax-h3-shots")], None),
        ("go on", 20_000, None, [{"op": "ad-film", "query": "step 2"}, {"op": "ad-film", "query": "0"}]),
        ("go on", 22_000, [("/ad/stage", "9 Review")], None),
        ("go on", 24_000, None, None)])
    assert len(compacted) == 1                               # the stage moved above the floor
    ad = skills.find("ad-film")
    assert systems[0] == systems[1] and systems[2] != systems[1]
    assert step_text("ad-film", 6) in systems[2] and step_text("ad-film", 7) in systems[2]
    assert step_text("ad-film", 1) not in systems[2]
    assert asked[2].startswith("This conversation was compacted") and "steps 6, 7" in asked[2]
    _, steps, _ = skills.cut_steps(ad["text"])
    for n, heading, _ in steps:                              # every step is still named, and reachable by read_skill
        assert heading in systems[2]
    assert read[0] == step_text("ad-film", 2).strip("\n")    # an earlier step, read when a step points to it
    assert ad["text"] in read[1]                             # "0": the whole skill
    assert systems[3] == systems[2] == systems[4]            # the new epoch keeps its system prompt
    assert step_text("ad-film", 8).rstrip("\n") in asked[4]  # stage 9 inside the epoch: step 8 as a message


def test_script_to_video_is_given_by_its_stages(client, monkeypatch, tmp_path):
    register(client)
    systems, asked, read, _ = staged_turns(client, monkeypatch, tmp_path, [
        ("/story-to-screen a two-minute film of my script about a lighthouse keeper", 30_000,
         [("/s2v/status/*", {"stage": 3})], [{"op": "story-to-screen", "query": "step 8"}]),
        ("go on", 32_000, None, None)])
    assert systems[0] == systems[1]
    assert step_text("story-to-screen", 0) in systems[0] and step_text("story-to-screen", 3) not in systems[0]
    assert step_text("story-to-screen", 3).rstrip("\n") in asked[1] and step_text("story-to-screen", 4).rstrip("\n") in asked[1]
    assert read[0] == step_text("story-to-screen", 8).strip("\n")


def test_measure_characters_per_round():
    """Ad film's and Script to Video's skill text in the system prompt: whole (before) and by stage (after)."""
    for sid in ("ad-film", "story-to-screen"):
        skill = skills.find(sid)
        whole = len(skills.guide([skill]))
        by = {stage: len(skills.guide([skill], stages={sid: stage})) for stage in [None] + sorted(
            k for k in skills.STAGE_STEPS[sid] if k is not None)}
        print("\n{} whole {:,}; by stage {}".format(sid, whole, ", ".join("{}: {:,}".format(k, v) for k, v in by.items())))
        assert max(by.values()) < whole
