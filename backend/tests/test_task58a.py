"""Task 58A (55-token-use-part-2.md): see every round, then cut the ones that need no model.

1. Every round of a call is recorded (what it was for, its tokens, its time), kept with the call, shown in the console's
   run drawer and as the "Details" of Studio's "Read ... tokens" line; never words.
2. Tool search is chosen on purpose (console Guardrails: default, off, auto); with it on, the motion tools stay offered
   (deferred), so the tool list never changes between messages.
3. With a header skill picked, workflows in full only for the message's kinds and the stage's; Ad film and Reel list no
   model prompters (prompter-base names the sheet).
4. The answer saves ("save"): no separate state_write round, and no SAVE_FIRST when the answer saved.
5. Repeats: a read asked again, a skill loaded again, a value written again are answered without doing them again.

The model is always faked: no paid call is made."""

import json

import pytest

from scene import agent, claude, guardrails, sessions, skills
from test_api import console, register
from test_skills_37b import rows, turn

pytestmark = pytest.mark.usefixtures("in_quick")


# ---------------------------------------------------------------- 1: every round

class ToolUseBlock:
    def __init__(self, name):
        self.name = name


class Said:
    def __init__(self, usage, *tools):
        self.usage, self.content = usage, [ToolUseBlock(t) for t in tools]


def test_the_rounds_of_one_message_say_what_each_was_for():
    log = claude.Rounds("message")
    log.assistant(Said({"input_tokens": 100, "cache_read_input_tokens": 30_000, "cache_creation_input_tokens": 500,
                        "output_tokens": 80}, "mcp__studio__state_read", "mcp__studio__read_skill"))
    log.results()
    log.assistant(Said({"input_tokens": 50, "cache_read_input_tokens": 31_000, "output_tokens": 40}, "ToolSearch"))
    log.results()
    log.assistant(Said({"input_tokens": 20, "cache_read_input_tokens": 31_500, "output_tokens": 600}))
    found = log.done()
    assert [r["for"] for r in found] == ["message", "results of state_read, read_skill", "results of tool search"]
    assert found[0]["tools"] == ["state_read", "read_skill"] and found[1]["tools"] == ["tool search"]
    assert found[0]["cache_read"] == 30_000 and found[0]["cache_write"] == 500 and found[2]["output"] == 600
    assert all("seconds" in r for r in found)
    details = agent.round_details([{"for": "message", "rounds": found[:2]}, {"for": "Saving the work so far", "rounds": found[2:]}])
    assert details["rounds"] == 3 and details["tool_calls"] == 3 and details["sent_back"] == ["Saving the work so far"]
    assert details["cache_read"] == 92_500 and details["output"] == 720 and [r["n"] for r in details["rows"]] == [1, 2, 3]


def test_a_send_back_is_named_in_plain_words():
    assert agent.send_back_kind(agent.SAVE_FIRST) == "Saving the work so far"
    assert agent.send_back_kind(agent.SAVE_FIRST + "\n\n" + agent.SAID_NOT_DONE.format("x")) == \
        "Saving the work so far; Carrying on with the work"
    assert agent.send_back_kind("Something new") == "A note from the studio"


def test_a_calls_rounds_are_kept_with_it_and_shown_in_the_run(client, monkeypatch):
    register(client)
    plan, _, _ = turn(client, monkeypatch, "hello, what can the studio do?", main=[{"tool": "finish", "reply": "Pictures."}])
    desk = console(client)
    runs_list = desk.get("/api/admin/agent").json()["runs"]
    found = desk.get("/api/admin/agent/runs/" + runs_list[0]["run"]).json()
    plan_calls = [c for c in found["calls"] if c["purpose"] == "plan"]
    assert plan_calls and plan_calls[0]["rounds"]["for"] == "message" and isinstance(plan_calls[0]["rounds"]["rounds"], list)


def test_the_details_go_to_whoever_reads_the_tally():
    from scene import internals
    assert "details" in internals.ROW_KEYS


# ---------------------------------------------------------------- 2: tool search on purpose

def test_tool_search_is_a_console_choice_and_reaches_claude_code():
    assert guardrails.CHOICES["agent_tool_search"] == ("default", "off", "auto")
    assert guardrails.CHOICE_DEFAULTS["agent_tool_search"] == "default"
    assert "ENABLE_TOOL_SEARCH" not in claude.session_env("default")
    assert claude.session_env("off")["ENABLE_TOOL_SEARCH"] == "false"
    assert claude.session_env("auto")["ENABLE_TOOL_SEARCH"] == "auto"
    assert claude.session_env("off")["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] == "1"


def offered_tools(client, monkeypatch, instruction):
    seen = {}

    async def ask_with_tools(system, message, workflow_ids, tools, finishing=None, **kw):
        seen["tools"] = set(tools)
        return {"reply": "ok", "steps": [], "thought": "", "direction": "", "question": None, "tools": [], "tokens": {}}
    monkeypatch.setattr(client.app.state.agent, "ask_with_tools", ask_with_tools)
    assert client.post("/api/agent/plan", json={"instruction": instruction}).status_code == 200
    return seen["tools"]


def test_with_tool_search_on_the_tool_list_never_changes_between_messages(client, monkeypatch):
    register(client)
    on = offered_tools(client, monkeypatch, "make a picture of a red car")
    assert "brand" in on and "motion_template" in on                         # deferred, never taken away
    client.app.state.db.set_setting("agent_tool_search", "off")
    off = offered_tools(client, monkeypatch, "make a picture of a red car")
    assert "brand" not in off and "motion_template" not in off               # off: as before, motion work only


# ---------------------------------------------------------------- 3: workflows by need, no prompter list

def test_ad_films_first_turn_holds_no_prompt_guide_and_its_stage_8_does(client, monkeypatch):
    register(client)
    first, _, seen = turn(client, monkeypatch, "/ad-film an ad for Monsoon Steel bottles", run="t-need",
                          main=[{"tool": "state_write", "path": "/ad/stage", "value": "8 Generate"},
                                {"tool": "finish", "reply": "One card below."}])
    told = seen[0][-1]["content"]
    assert agent.PROMPT_GUIDES[:40] not in told
    assert "prompter-base" in told and "seedance-2-5-shots" not in told and "minimax-h3-shots" not in told
    _, _, later = turn(client, monkeypatch, "go on", run="t-need", history=[{"instruction": "/ad-film an ad", "reply": "One card below."}],
                       main=[{"tool": "finish", "reply": "Shots next."}])
    assert agent.PROMPT_GUIDES[:40] in later[0][-1]["content"]
    assert skills.stage_kinds(8) == {"image", "video"} and skills.stage_kinds(10) == {"audio"} and skills.stage_kinds(2) == set()


# ---------------------------------------------------------------- 4: the answer saves

def test_answering_the_ad_film_card_saves_in_the_answer_in_one_round(client, monkeypatch):
    register(client)
    answer = {"tool": "finish", "reply": "Got it. Writing the concept next.", "steps": [],
              "save": [{"path": "/ad/brief", "value": {"product": "Monsoon Steel", "platform": "Reels"}},
                       {"path": "/ad/stage", "value": "2 Concept"}]}
    plan, _, seen = turn(client, monkeypatch, "My answers:\n1. Where will it run? — Instagram Reels", run="t-save",
                         main=[answer])
    assert len(seen) == 1                                                     # no save-first round
    assert "save first" not in plan["turn_stats"]["sent_back"]
    _, _, check = turn(client, monkeypatch, "/ad-film go on", run="t-save",
                       main=[{"tool": "state_read", "paths": ["/ad/brief", "/ad/stage"]}, {"tool": "finish", "reply": "ok"}])
    told = "\n".join(m["content"] for m in check[-1] if m["role"] == "user")
    assert "Monsoon Steel" in told and "2 Concept" in told
    assert "save" in agent.reply_format(["image/x"])["properties"]
    assert "save" not in agent.reply_format(["image/x"])["required"]


# ---------------------------------------------------------------- 5: repeats

def test_a_read_asked_again_a_skill_loaded_again_and_a_value_written_again_cost_nothing(client, monkeypatch):
    register(client)
    calls = [{"tool": "state_write", "path": "/notes/a", "value": "one"},
             {"tool": "state_read", "path": "/notes/a"},
             {"tool": "state_read", "path": "/notes/a"},
             {"tool": "state_write", "path": "/notes/a", "value": "one"},
             {"tool": "finish", "reply": "Done."}]
    plan, _, seen = turn(client, monkeypatch, "/ad-film an ad for Monsoon Steel bottles", main=calls, run="t-rep")
    told = "\n".join(m["content"] for m in seen[-1] if m["role"] == "user")
    assert "Same as your call 2 in this turn; its result is above." in told
    assert "Unchanged: /notes/a already holds that value." in told
    assert plan["turn_stats"]["repeats"] == 2
    days = console(client).get("/api/admin/agent").json()["repeats"]
    assert len(days) == 7 and days[-1]["repeats"] >= 2
    sessions.count_repeats(client.app.state.db, 3)
    assert sessions.repeats_by_day(client.app.state.db, 1)[0]["repeats"] == days[-1]["repeats"] + 3


def test_a_save_of_the_value_already_there_is_no_failure_and_a_skills_text_is_never_saved(client, monkeypatch):
    from test_skills_37b import own_line
    register(client)
    first = {"tool": "finish", "reply": "Noted.", "steps": [], "save": [{"path": "/ad/stage", "value": "2 Concept"}]}
    turn(client, monkeypatch, "/ad-film an ad for Monsoon Steel bottles", main=[first], run="t-save2")
    again = {"tool": "finish", "reply": "Noted again.", "steps": [],
             "save": [{"path": "/ad/stage", "value": "2 Concept"},
                      {"path": "/ad/copy", "value": own_line("ad-film")}]}
    plan, _, seen = turn(client, monkeypatch, "/ad-film go on", main=[again, {"tool": "finish", "reply": "ok"}], run="t-save2")
    told = seen[-1][-1]["content"] if len(seen) > 1 else ""
    assert "/ad/stage:" not in told                                      # unchanged is saved, not a failure
    assert "/ad/copy" in told and "save failed" in plan["turn_stats"]["sent_back"]   # the copy check of Task 37B holds


def test_with_a_stage_known_you_choose_adds_no_kind():
    assert agent.named_kinds(["you choose"]) == set() and agent.named_kinds(["make the video"]) == {"video"}
    assert agent.named_kinds(["वीडियो बनाओ"]) == set()


def test_a_read_that_failed_may_be_asked_again(client, monkeypatch):
    register(client)
    calls = [{"tool": "workflow_info", "op": "video/nope"},
             {"tool": "workflow_info", "op": "video/nope"},
             {"tool": "finish", "reply": "Done."}]
    plan, _, seen = turn(client, monkeypatch, "/ad-film an ad for Monsoon Steel bottles", main=calls, run="t-rep2")
    told = "\n".join(m["content"] for m in seen[-1] if m["role"] == "user")
    assert "Same as your call" not in told and plan["turn_stats"]["repeats"] == 0
