"""Task 38: skill fixes after the first test runs, and how the agent asks.

Part 2: Ad film and Reel resume at the stage they wrote (/ad/stage, /reel/stage) and get back only the shared prompter
rules and the prompter they named (/ad/prompter, /reel/prompter); the film tool's description says what the server
checks; no old skill name is left in the text the agent reads.

The model is always faked: no paid call is made."""

import asyncio
import json

import pytest

from scene import agent, agent_tools, skills
from test_api import register
from test_skills_37b import own_line
from test_user_skills import READY

pytestmark = pytest.mark.usefixtures("in_quick")


# ---------------------------------------------------------------- Part 2.1: Ad film and Reel resume at their stage

@pytest.mark.parametrize("header_id,stage", [("ad-film", "8 Generate"), ("reel", "8 Generate")])
def test_ad_film_and_reel_at_stage_8_get_back_only_the_prompter_they_named(header_id, stage):
    header, found = skills.find(header_id), skills.load()
    assert skills.where_run_stands(stage) == (8, None)
    assert skills.where_run_stands("10 Cut and sound") == (10, None)
    every = [s["id"] for s in skills.stage_crafts(header, 8, None, found) if s["id"].endswith("-shots")]
    assert every == []                                                      # nothing named: no model prompter
    got = [s["id"] for s in skills.stage_crafts(header, 8, {"prompter": "minimax-h3-shots"}, found)]
    assert got == ["prompter-base", "minimax-h3-shots"]
    old_name = [s["id"] for s in skills.stage_crafts(header, 8, {"prompter": "prompter-minimax-h3"}, found)]
    assert old_name == ["prompter-base", "minimax-h3-shots"]               # an old id is read as its new one
    assert [s["id"] for s in skills.stage_crafts(header, 4, None, found)] == ["look-book"]
    assert skills.STAGE_PATHS[header_id] == "/{}/stage".format("ad" if header_id == "ad-film" else "reel")


@pytest.mark.parametrize("header_id,root", [("ad-film", "ad"), ("reel", "reel")])
def test_a_compaction_in_ad_film_or_reel_resumes_at_its_stage(client, monkeypatch, tmp_path, header_id, root):
    from scene import claude
    register(client)
    brain = client.app.state.agent
    brain.services["claude"] = {"id": "claude", "name": "Claude", "url": "claude-code", "key": "", "models": ["sonnet"], "only": "",
                                "cli": "claude.exe", "timeout": 60, "fast": "", "home": str(tmp_path), "window": 1_000_000}
    monkeypatch.setattr(brain, "preflight", lambda *a, **k: asyncio.sleep(0, READY))
    asked = []

    async def ask_with_tools(system, message, workflow_ids, tools, finishing=None, rounds=0, thread=None, model=None, **kw):
        asked.append(message)
        if len(asked) == 1:   # stage 8 under way, as the skill writes it
            await tools["state_write"]({"path": "/{}/prompter".format(root), "value": json.dumps("minimax-h3-shots")})
            await tools["state_write"]({"path": "/{}/stage".format(root), "value": json.dumps("8 Generate")})
            await tools["state_write"]({"path": "/{}/shots/1/picture".format(root), "value": json.dumps("item 4")})
            thread["compacted"] = (thread.get("compacted") or 0) + 1
        thread.update(id="s-1", size=10_000)
        return {"reply": "Answer {}".format(len(asked)), "steps": [], "thought": "", "direction": "", "question": None,
                "tools": [], "tokens": {}, "model": model}

    async def rename(s, thread, title, account=None):
        pass
    monkeypatch.setattr(brain, "ask_with_tools", ask_with_tools)
    monkeypatch.setattr(claude, "rename", rename)
    film = client.post("/api/projects", json={"name": "Film"}).json()
    history = []
    for text in ("/{} a monsoon ad for Monsoon Steel bottles, 3 shots".format(header_id), "go on"):
        plan = client.post("/api/agent/plan", json={"instruction": text, "project_id": film["id"], "run": "tab1", "tab": "Agent 1",
                                                    "model": "claude/sonnet", "history": list(history)}).json()
        history.append({"instruction": text, "reply": plan["reply"]})
    after = asked[1]
    assert after.startswith("This conversation was compacted") and "(stage 8)" in after
    for needed in ("prompter-base", "minimax-h3-shots"):
        assert own_line(needed) in after, needed
    for other in ("veo-shots", "seedance-2-5-shots", "look-book", "review-retake", "sound-voice"):
        assert own_line(other) not in after, other


# ---------------------------------------------------------------- Part 2.2: the film tool says what the server checks

def test_the_film_tools_description_names_the_frames_range_and_the_size_shape():
    text = agent_tools.TOOLS["film"][0]
    assert "1 to 1440" in text and "24 a second" in text
    assert "[width, height]" in text


# ---------------------------------------------------------------- Part 2.3: no old skill name in what the agent reads

def test_no_old_skill_name_is_left_in_the_agents_rules_tools_or_craft_notes():
    from pathlib import Path
    from scene import craft_library
    texts = {"agent.py": Path(agent.__file__).read_text(encoding="utf-8"),
             "agent_tools.py": Path(agent_tools.__file__).read_text(encoding="utf-8")}
    texts.update({p.name: p.read_text(encoding="utf-8") for p in (Path(craft_library.__file__).parent / "craft").glob("*.md")})
    for name, text in texts.items():
        for old in ("brand-motion", "product-ad", "social-video", "sound-pass"):
            assert old not in text, (name, old)
    assert skills.RENAMED["brand-motion"] == "motion-graphics"   # an old id typed by a user still works


# ---------------------------------------------------------------- Part 3: how the agent asks

from test_skill_text_hidden import people  # noqa: E402,F401  (the fixture)
from test_skills_37b import rows, turn  # noqa: E402

FOUR = [{"text": "Where will it run?", "options": ["Instagram Reels", "YouTube"], "default": "Instagram Reels"},
        {"text": "What should people do after watching?", "options": ["Visit the site", "Buy now"], "default": "Visit the site"},
        {"text": "Voiceover?", "options": ["Hindi", "None"], "default": "None"},
        {"text": "Music?", "options": ["Upbeat", "Calm"], "default": "Upbeat"}]


def card(*answers):
    return "My answers:\n" + "\n".join("{}. {} — {}".format(n, q["text"], a) for n, (q, a) in enumerate(zip(FOUR, answers), start=1))


@pytest.mark.parametrize("said", ["stop", "Stop.", "please stop", "cancel", "never mind", "forget it", "ruko", "band karo",
                                  "rehne do", "thamba", "रुको", "रहने दो", "थांबा", agent.CARD_SKIPPED])
def test_the_stop_words_are_known_in_four_languages(said):
    assert agent.stop_asked(said)
    if said != agent.CARD_SKIPPED:
        assert agent.stop_asked(card(said, said, said, said))


@pytest.mark.parametrize("said", ["stop the music in shot 2", "skip the voiceover", "no", "make it stop at the beach",
                                  "hi want to create an ad", "", "No thanks", "Skip", "not now", "leave it", "bas", "nako"])
def test_a_message_that_only_holds_a_stop_word_is_not_a_stop(said):
    assert not agent.stop_asked(said)
    assert not agent.stop_asked(card("stop", "Visit the site", "stop", "stop"))   # one real answer: the model reads it


@pytest.mark.parametrize("said", ["stop", card("stop", "stop", "stop", "stop"), card("rehne do", "band karo", "cancel", "ruko"),
                                  agent.CARD_SKIPPED])
def test_a_stop_is_answered_in_one_line_with_no_model_call_and_nothing_made(people, monkeypatch, said):  # noqa: F811
    plan, picked, seen = turn(people["bob"], monkeypatch, said, run="t-stop")
    assert plan["reply"] == agent.STOPPED_REPLY
    assert seen == [] and picked == []                     # no model was asked: not the agent, not the skill picker
    assert plan["steps"] == [] and not plan.get("question") and plan.get("questions") == []
    assert not plan.get("continues") and (plan.get("llm") or {}).get("credits", 0) == 0


def test_a_stop_the_model_reads_makes_nothing_and_is_not_pushed_on(people, monkeypatch):  # noqa: F811
    # "arrête" is no word of the list: the model reads it and says "stopped". Its steps and card are dropped, and the
    # run's hints (nothing saved yet: save first) are not sent: one model call
    plan, _, seen = turn(people["bob"], monkeypatch, "/ad-film arrête", run="t-stop2", main=[
        {"tool": "finish", "reply": agent.STOPPED_REPLY, "stopped": True, "questions": FOUR,
         "steps": [{"tool": "generate", "workflow": "image/flux", "name": "x", "prompt": "a bottle"}]}])
    assert len(seen) == 1
    assert plan["reply"] == agent.STOPPED_REPLY and plan["steps"] == [] and plan.get("questions") == []
    assert not plan.get("question") and not plan.get("continues")


def test_the_rules_say_how_to_ask_in_every_skill_and_with_none():
    rules = " ".join(agent.system().split())
    for said in ("Stop means stop", "ruko, band karo, rehne do", "Okay, I have stopped. Tell me when you want to go on.",
                 "No card comes again until the user asks", "This holds in every skill and with no skill",
                 "Never say they did not arrive", "An answer that fits no option is the user's own words",
                 "Ask again only about the one question whose answer you cannot use",
                 "One place to ask", "never a question in \"reply\" beside a card",
                 "never bring up an item the user did not mention", "Using the product photo from NeuralCore",
                 "A new request in a new tab starts from its message", '"stopped": true'):
        assert said in rules, said
    shape = agent.reply_format(["image/flux"])   # optional: an answer recorded before Task 38 has none (not stopped)
    assert "stopped" in agent.SAYS and "stopped" in shape["properties"] and "stopped" not in shape["required"]


def test_a_skill_with_its_own_card_gets_no_fold_hint(people, monkeypatch):  # noqa: F811
    # the bug of 29 December: Ad film's card sent back once to fold the brief into it, doubling the first turn
    plan, _, seen = turn(people["bob"], monkeypatch, "/ad-film an ad for Monsoon Steel bottles", run="t-ad",
                         main=[{"tool": "finish", "reply": "One card below.", "questions": FOUR}])
    assert len(seen) == 1 and "Fold the brief" not in given_all(seen)
    assert [q["text"] for q in plan["questions"]] == [q["text"] for q in FOUR]


def test_script_to_video_still_folds_the_brief_and_users_read_plain_words(people, monkeypatch):  # noqa: F811
    setup = [{"text": "What resolution?", "options": ["480p", "720p"], "default": "480p"},
             {"text": "Continuity between clips?", "options": ["Board", "Recall"], "default": "Board"}]
    for who in ("bob", "ada"):   # a user, and the Studio admin: both read the plain words in Studio
        plan, _, seen = turn(people[who], monkeypatch, "/story-to-screen a fisherman at dawn, three clips", run="t-s2v-" + who,
                             main=[{"tool": "finish", "reply": "One card below.", "questions": setup},
                                   {"tool": "finish", "reply": "One card below.", "questions": setup}])
        assert len(seen) == 2 and "Fold the brief" in given_all(seen)
        assert "Preparing the questions" in rows(plan), who
        assert not any("fold its fields" in r for r in rows(plan)), who


def test_a_question_beside_the_card_is_sent_back_once(people, monkeypatch):  # noqa: F811
    stray = "I see you have a beautiful aircraft image. First, what brand or product is this ad for? Then the card."
    plan, _, seen = turn(people["bob"], monkeypatch, "/ad-film an ad for Monsoon Steel bottles", run="t-one",
                         main=[{"tool": "finish", "reply": stray, "questions": FOUR},
                               {"tool": "finish", "reply": "What do you think?", "questions": FOUR}])
    assert len(seen) == 2                                     # sent back once, never twice
    told = seen[1][-1]["content"]
    assert "Ask in one place" in told and "what brand or product is this ad for?" in told
    assert "Preparing the questions" in rows(plan)
    assert not agent.stray_questions("One card below: where will it run? Pick below.", FOUR)   # the card's own words
    assert not agent.stray_questions("See https://example.com/?q=1 for the spec.", FOUR)       # a link is no question
    assert not agent.stray_questions('The hook: "Tired of slow mornings?" then the bottle.', FOUR)  # a quoted line
    assert not agent.stray_questions("Opening line: *Ready for the rain?* on a wet street.", FOUR)


def test_a_stop_with_an_empty_reply_is_not_sent_back():
    from scene import agent as module
    assert 'answer.get("stopped") is not True' in open(module.__file__, encoding="utf-8").read()


def test_an_admin_reads_a_quiet_row_in_plain_words():
    from scene import internals, steps
    log = []
    tracker = steps.Steps(log, 0)
    row = tracker.row("question", "question", "The run has no brief yet, so the model was asked to fold its fields",
                      safe=steps.Quiet("Preparing the questions"), send=False)
    for reader in (internals.Reader({"id": 1, "role": "admin"}), internals.Reader({"id": 2, "role": "user"})):
        shown = reader.row(row)
        assert shown["text"] == "Preparing the questions" and "fold" not in json.dumps(shown)
    assert "fold its fields" in log[0]["text"]   # the server's own copy (the console's session view) keeps it


def given_all(seen):
    return "\n".join(m["content"] for call in seen for m in call)


def test_a_cards_answers_reach_the_model_whole_when_the_session_goes_on(client, monkeypatch, tmp_path):
    """Every answer of the card, free text too, is in what the continued Claude session is sent ("sent only what is
    new"): the message part always goes."""
    from scene import claude
    register(client)
    brain = client.app.state.agent
    brain.services["claude"] = {"id": "claude", "name": "Claude", "url": "claude-code", "key": "", "models": ["sonnet"], "only": "",
                                "cli": "claude.exe", "timeout": 60, "fast": "", "home": str(tmp_path), "window": 1_000_000}
    monkeypatch.setattr(brain, "preflight", lambda *a, **k: asyncio.sleep(0, READY))
    asked = []

    async def ask_with_tools(system, message, workflow_ids, tools, finishing=None, rounds=0, thread=None, model=None, **kw):
        asked.append(message)
        thread.update(id="s-1", size=10_000)
        first = len(asked) == 1
        return {"reply": "One card below." if first else "Thanks.", "steps": [], "thought": "", "direction": "",
                "question": None, "questions": FOUR if first else [], "tools": [], "tokens": {}, "model": model}

    async def rename(s, thread, title, account=None):
        pass
    monkeypatch.setattr(brain, "ask_with_tools", ask_with_tools)
    monkeypatch.setattr(claude, "rename", rename)
    film = client.post("/api/projects", json={"name": "Film"}).json()
    free = ["On our own website, as the hero banner of the home page", "Call the shop on 98200 12345 before Sunday",
            "My own voice — I will record it tonight", "No music, only the sound of rain"]
    history = []
    for text in ("/ad-film an ad for Monsoon Steel bottles", card(*free)):
        plan = client.post("/api/agent/plan", json={"instruction": text, "project_id": film["id"], "run": "tab1", "tab": "Agent 1",
                                                    "model": "claude/sonnet", "history": list(history)}).json()
        history.append({"instruction": text, "reply": plan["reply"]})
    assert len(asked) == 2 and asked[1].startswith("The conversation goes on")   # the session went on: only what is new
    for n, (q, a) in enumerate(zip(FOUR, free), start=1):
        assert "{}. {} — {}".format(n, q["text"], a) in asked[1]
    # a stop is answered by the studio with no call; the session hears of it with the next message
    for text in (card("stop", "stop", "stop", "stop"), "ok, make it after all"):
        plan = client.post("/api/agent/plan", json={"instruction": text, "project_id": film["id"], "run": "tab1", "tab": "Agent 1",
                                                    "model": "claude/sonnet", "history": list(history)}).json()
        history.append({"instruction": text, "reply": plan["reply"]})
    assert len(asked) == 3 and history[2]["reply"] == agent.STOPPED_REPLY
    assert "While you were away" in asked[2] and agent.STOPPED_REPLY in asked[2] and "— stop" in asked[2]


def test_the_first_plain_question_costs_one_round(people, monkeypatch):  # noqa: F811
    # "hi want to create an ad": Ad film asks what the ad is for in one plain line; nothing saved yet is no reason to
    # send it back (the reminder to save cost a round before the first question)
    plan, _, seen = turn(people["bob"], monkeypatch, "/ad-film hi want to create an ad", run="t-q", main=[
        {"tool": "finish", "reply": "What is the ad for? A name is enough, and a photo or a link helps.", "steps": []}])
    assert len(seen) == 1 and not plan.get("questions") and not plan.get("question")
