"""Task 39C: a smaller fixed prompt, with the user's safeguards (nothing may get missed).

1. Tools never leave: the same tools, each with every op and field; only five descriptions are shorter, and each one's
   full text is a rule ("tool-<name>").
2. An index of every moved rule stays in the fixed prompt, and the agent reads any rule itself with read_skill.
3. Generous triggers: motion words, Hindi in Latin letters and Hinglish, any mention of a model or a prompt; a rule
   given once comes again after a compaction.
4. The system prompt and the tool list are the same, byte for byte, across the turns of one conversation.

The model is always faked: no paid call is made."""

import asyncio
import json

import pytest

from scene import agent, agent_tools, phonetic, presets, rules_on_demand, rules_texts
from test_api import register
from test_skills_37b import turn
from test_user_skills import READY

pytestmark = pytest.mark.usefixtures("in_quick")


def test_every_moved_text_is_kept_word_for_word_and_left_the_fixed_prompt():
    system = agent.system()
    for rule, text in rules_texts.TEXTS.items():
        assert text.strip(), rule
        if rule not in ("research", "presets", "hindi-speech"):
            assert text not in system, rule                    # moved out of SYSTEM
    assert rules_texts.TEXTS["research"] == agent.RESEARCH_RULES and rules_texts.TEXTS["presets"] == presets.RULES
    assert rules_texts.TEXTS["hindi-speech"].startswith(phonetic.RULES)
    assert "Many pictures, one video" in rules_texts.TEXTS["many-pictures"]
    assert "Premiere" in rules_texts.TEXTS["premiere"] and "clean_voice" in rules_texts.TEXTS["clean-voice"]
    assert "HyperFrames" in rules_texts.TEXTS["motion-rules"]


def test_the_index_names_every_rule_and_how_to_read_it():
    system = agent.system()
    index = system[system.index("<rules_that_come_with_the_work>"):system.index("</rules_that_come_with_the_work>")]
    assert "read_skill (op: its id, query 0)" in index
    for rule in rules_on_demand.IDS:
        name = rule if not rule.startswith("tool-") else rule
        assert name in index, rule
        assert rules_on_demand.text(rule), rule


def test_tools_never_leave_and_keep_every_field():
    for name, (about, schema) in agent_tools.TOOLS.items():
        assert about and schema, name
    for name, full in agent_tools.FULL_DESCRIPTIONS.items():
        short = agent_tools.TOOLS[name][0]
        assert len(short) < len(full) and 'read_skill op "tool-{}"'.format(name) in short, name
        assert rules_on_demand.text("tool-" + name) == full
    film = agent_tools.TOOLS["film"][0]
    for op in agent_tools.FILM_OPS:
        assert op in film, op                                  # every op still named in the short text
    for field in agent_tools.TOOLS["film"][1]["properties"]:
        assert field in json.dumps(agent_tools.TOOLS["film"][1]), field


@pytest.mark.parametrize("said,rule", [
    ("make a logo animation for my cafe", "motion-rules"),
    ("put the title on screen at the start", "motion-rules"),
    ("ek ad banao, voiceover hindi mein", "hindi-speech"),
    ("mera bhai ka video bana do yaar", "hindi-speech"),
    ("पानी की बोतल का विज्ञापन", "hindi-speech"),
    ("make a picture of a red car", "presets"),
    ("which model is best for a portrait?", "presets"),
    ("give me a Premiere timeline of the film", "premiere"),
    ("one video from all my photos", "many-pictures"),
    ("trim the last two seconds", "tool-film"),
    ("keep this character for later", "tool-book_save"),
])
def test_each_trigger_fires(said, rule):
    assert rule in rules_on_demand.triggered(said)


def test_small_talk_gets_none_of_the_work_rules():
    assert rules_on_demand.triggered("hi") == []
    assert "research" in rules_on_demand.triggered("find out the latest phone prices", web=True)
    assert "research" not in rules_on_demand.triggered("find out the latest phone prices", web=False)
    assert "many-pictures" in rules_on_demand.triggered("make it", selection=[{"kind": "image"}, {"kind": "image"}])
    assert "clean-voice" in rules_on_demand.triggered("lip sync her to this song", selection=[{"kind": "video"}])


def test_a_rule_comes_with_the_message_once_and_the_agent_can_read_any_rule_itself(client, monkeypatch):
    register(client)
    plan, _, seen = turn(client, monkeypatch, "make a logo animation for Monsoon Steel",
                         main=[{"tool": "read_skill", "op": "premiere", "query": "0"}, {"tool": "finish", "reply": "ok"}])
    told = "\n".join(m["content"] for m in seen[-1])
    assert "Rule: motion-rules" in seen[0][-1]["content"]        # came with the message (its trigger fired)
    assert "Rule: premiere" not in seen[0][-1]["content"]        # ... this one did not:
    assert "Rule: premiere" in told and rules_texts.TEXTS["premiere"].strip()[:80] in told   # the agent read it itself


def test_the_system_prompt_and_tool_list_stay_the_same_and_rules_come_back_after_a_compaction(client, monkeypatch, tmp_path):
    from scene import claude
    register(client)
    brain = client.app.state.agent
    brain.services["claude"] = {"id": "claude", "name": "Claude", "url": "claude-code", "key": "", "models": ["sonnet"], "only": "",
                                "cli": "claude.exe", "timeout": 60, "fast": "", "home": str(tmp_path), "window": 1_000_000}
    monkeypatch.setattr(brain, "preflight", lambda *a, **k: asyncio.sleep(0, READY))
    systems, tools_seen, asked = [], [], []

    async def ask_with_tools(system, message, workflow_ids, tools, finishing=None, rounds=0, thread=None, model=None, **kw):
        systems.append(system)
        tools_seen.append(sorted(tools))
        asked.append(message)
        if len(asked) == 2:
            thread["compacted"] = (thread.get("compacted") or 0) + 1   # Claude Code compacted it in this turn
        thread.update(id="s-1", size=10_000)
        return {"reply": "Answer {}".format(len(asked)), "steps": [], "thought": "", "direction": "", "question": None,
                "tools": [], "tokens": {}, "model": model}

    async def rename(s, thread, title, account=None):
        pass
    monkeypatch.setattr(brain, "ask_with_tools", ask_with_tools)
    monkeypatch.setattr(claude, "rename", rename)
    film = client.post("/api/projects", json={"name": "Film"}).json()
    history = []
    for text in ("make a logo animation for Monsoon Steel", "and a picture of the bottle", "thanks"):
        plan = client.post("/api/agent/plan", json={"instruction": text, "project_id": film["id"], "run": "tab1", "tab": "Agent 1",
                                                    "model": "claude/sonnet", "history": list(history)}).json()
        history.append({"instruction": text, "reply": plan["reply"]})
    assert systems[0] == systems[1] == systems[2] and tools_seen[0] == tools_seen[1] == tools_seen[2]
    assert "Rule: motion-rules" in asked[0]
    assert "Rule: motion-rules" not in asked[1]                     # sent once a session ...
    assert "Rule: motion-rules" in asked[2]                         # ... and again after the compaction ("thanks" has no trigger)


@pytest.mark.parametrize("said,kw,rule", [
    ("ek video banao, ladki bolegi: main aa rahi hoon", {}, "hindi-speech"),
    ("go on", {"selection": [{"kind": "text", "name": "script", "begins": "राम घर आया"}]}, "hindi-speech"),
    ("go on", {"book": [{"kind": "text", "name": "Script", "shows": "Mera naam Raj hai"}]}, "hindi-speech"),
    ("go on", {"picked": [{"id": "story-to-screen"}]}, "hindi-speech"),
    ("one 30 second video, use all of them", {}, "many-pictures"),
    ("sab photos se ek video", {}, "many-pictures"),
    ("make a reel", {"book": [{"kind": "image"}, {"kind": "image"}]}, "many-pictures"),
])
def test_the_triggers_the_review_found_missing_now_fire(said, kw, rule):
    assert rule in rules_on_demand.triggered(said, **kw)


def test_a_conversation_from_before_39c_gets_every_rule_once():
    assert rules_on_demand.first_after_39c({"id": "s-1"})
    assert not rules_on_demand.first_after_39c({"id": "s-1", "rules_given": []})
    assert not rules_on_demand.first_after_39c({"id": None})


def test_a_rule_asked_for_twice_in_a_turn_comes_whole_both_times(client, monkeypatch):
    register(client)
    calls = [{"tool": "read_skill", "op": "premiere", "query": "0"}, {"tool": "read_skill", "op": "premiere", "query": "0"},
             {"tool": "finish", "reply": "ok"}]
    _, _, seen = turn(client, monkeypatch, "hello there", main=calls)
    told = "\n".join(m["content"] for m in seen[-1] if m["role"] == "user")
    assert told.count("Rule: premiere") == 2 and "Same as your call" not in told


def test_nothing_in_the_fixed_prompt_points_to_a_moved_section():
    system = agent.system()
    assert 'see "Many pictures, one' not in system and 'the rule\n  "many-pictures"' in system
    assert "never make up a figure" in system                     # research's safety line stays fixed
    assert "(see Presets)" not in json.dumps(agent_tools.TOOLS)



def test_many_pictures_needs_the_pictures_not_just_one_video():
    # the 39C proof run's Hindi turn: "ek ... video" alone is any video, not one made from many pictures
    hindi = ("Ek 8 second ka video banao: ek ladki baarish mein chai peete hue kehti hai 'Monsoon aa gaya!' Hindi text on "
             "screen ke saath aur music ke saath, Reels ke liye.")
    assert "many-pictures" not in rules_on_demand.triggered(hindi)
    assert "hindi-speech" in rules_on_demand.triggered(hindi) and "motion-rules" in rules_on_demand.triggered(hindi)
    for still in ("make one video from these photos", "one 30 second video, use all of them", "sab photos se ek video",
                  "photos dekar ek video bana do", "a single short video out of my pictures"):
        assert "many-pictures" in rules_on_demand.triggered(still), still
    assert "many-pictures" in rules_on_demand.triggered("make a video", selection=[{"kind": "image"}, {"kind": "image"}])


def test_research_comes_whenever_the_web_can_be_read():
    for said in ("study acme's ads", "compare our bottle with Milton's", "unke ads dekho aur batao", "make a poster for Nike"):
        assert "research" in rules_on_demand.triggered(said, web=True), said
    assert "research" not in rules_on_demand.triggered("hi", web=True)


def test_a_page_read_without_the_research_rules_brings_them_once(client, monkeypatch):
    from scene import web
    register(client)

    async def page(url, client=None):
        return {"url": url, "title": "Acme ads", "date": "", "text": "Hook: a cold can."}
    monkeypatch.setattr(web, "page", page)
    calls = [{"tool": "web_fetch", "text": "https://acme.example/ads"}, {"tool": "web_fetch", "text": "https://acme.example/b"},
             {"tool": "finish", "reply": "ok"}]
    _, _, seen = turn(client, monkeypatch, "hi", main=calls)     # small talk: the research rule did not come
    assert "Rule: research" not in seen[0][-1]["content"]
    results = [m["content"] for m in seen[-1] if m["role"] == "user" and m["content"].startswith("Result of web_fetch")]
    assert len(results) == 2 and "Rule: research" in results[0] and "never make one up" in results[0]
    assert "Rule: research" not in results[1]                     # once
